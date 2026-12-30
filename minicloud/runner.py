"""Docker and Git adapter. Only the local worker calls this module."""
import hashlib
import http.client
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import tempfile
import time
from .config import Settings


class CommandError(RuntimeError):
    pass


def command(args, *, log=None, timeout=30, cwd=None):
    """Run without a shell, stream output and bound the captured tail."""
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null'}
    # Keep the operator credential out of child process environments.
    env.pop('MINICLOUD_TOKEN', None)
    env.pop('DATABASE_URL', None)
    proc = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    tail = b''
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ)
            while sel.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f'{args[0]} timed out after {timeout}s')
                for key, _ in sel.select(min(remaining, 1)):
                    chunk = os.read(key.fd, 8192)
                    if not chunk:
                        sel.unregister(key.fileobj)
                        continue
                    tail = (tail + chunk)[-64000:]
                    if log:
                        log(chunk.decode('utf-8', 'replace'))
        if proc.wait(timeout=max(0.1, deadline - time.monotonic())) != 0:
            raise CommandError(f'{args[0]} command failed: {tail.decode("utf-8", "replace")[-1800:]}')
        return tail.decode('utf-8', 'replace').strip()
    except BaseException:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        raise
    finally:
        proc.stdout.close()


class DockerRunner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.namespace = 'mc-' + hashlib.sha256(str(settings.state_dir).encode()).hexdigest()[:8]

    def names(self, deployment_id):
        return f'{self.namespace}/release:{deployment_id}', f'{self.namespace}-release-{deployment_id}'

    def preflight(self):
        command(['git', '--version'])
        command(['docker', 'info', '--format', '{{.ServerVersion}}'])

    def build(self, project, image, log):
        def build_at(path):
            dockerfile = path / 'Dockerfile'
            if not dockerfile.is_file() or dockerfile.is_symlink():
                raise RuntimeError('A regular Dockerfile is required at the repository root')
            command(['docker', 'build', '--tag', image, '--label', f'minicloud.instance={self.namespace}', str(path)],
                    log=log, timeout=self.settings.build_timeout)
        if not project.repo_url:
            path = Path(__file__).parent / 'demo'
            revision = 'demo-' + hashlib.sha256(b''.join((path / name).read_bytes() for name in ['Dockerfile', 'server.py'])).hexdigest()[:12]
            log(f'Building bundled sample ({revision})\n')
            build_at(path)
            return revision
        with tempfile.TemporaryDirectory(prefix='source-', dir=self.settings.state_dir) as directory:
            path = Path(directory) / 'repo'
            log(f'Cloning {project.repo_url} ({project.branch})\n')
            command(['git', '-c', 'protocol.file.allow=never', '-c', 'http.followRedirects=false',
                     'clone', '--depth', '1', '--single-branch', '--branch', project.branch, '--', project.repo_url, str(path)],
                    log=log, timeout=120)
            revision = command(['git', 'rev-parse', 'HEAD'], cwd=path)
            log(f'Commit: {revision}\n')
            build_at(path)
            return revision

    def start(self, project, image, container, log):
        log(f'Starting {container} with resource limits\n')
        command(['docker', 'run', '--detach', '--name', container,
                 '--label', f'minicloud.instance={self.namespace}', '--memory', self.settings.memory,
                 '--cpus', self.settings.cpus, '--pids-limit', '128', '--cap-drop', 'ALL',
                 '--security-opt', 'no-new-privileges', '--log-driver', 'json-file',
                 '--log-opt', 'max-size=5m', '--log-opt', 'max-file=2',
                 '--publish', f'127.0.0.1::{project.app_port}', image], log=log, timeout=60)
        mapping = command(['docker', 'port', container, f'{project.app_port}/tcp'])
        match = re.search(r'^127\.0\.0\.1:(\d+)$', mapping, re.MULTILINE)
        if not match:
            raise RuntimeError('Docker did not provide a loopback port')
        return int(match.group(1))

    def wait_healthy(self, port, path, log):
        log(f'Waiting for HTTP 2xx at {path} (port {port})\n')
        deadline = time.monotonic() + self.settings.health_timeout
        while time.monotonic() < deadline:
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
            try:
                connection.request('GET', path)
                response = connection.getresponse()
                if 200 <= response.status < 300:
                    log(f'Health check passed: HTTP {response.status}\n')
                    return
            except (OSError, http.client.HTTPException):
                pass
            finally:
                connection.close()
            time.sleep(1)
        raise RuntimeError('Health check failed: no HTTP 2xx response before timeout')

    def stop(self, container):
        # Only names from this instance can be removed.
        if not container or not container.startswith(self.namespace + '-release-'):
            return
        try:
            command(['docker', 'rm', '-f', container], timeout=30)
        except CommandError as exc:
            if 'No such container' not in str(exc):
                raise

    def snapshot(self, container):
        try:
            state = command(['docker', 'inspect', '--format', '{{.State.Status}}', container], timeout=8)
        except CommandError as exc:
            if 'No such' in str(exc):
                return 'exited', ''
            return 'unknown', ''
        except (OSError, TimeoutError, subprocess.TimeoutExpired):
            return 'unknown', ''
        try:
            log = command(['docker', 'logs', '--tail', '100', container], timeout=8)
        except (CommandError, OSError, TimeoutError, subprocess.TimeoutExpired):
            log = ''
        return ('running' if state == 'running' else 'exited'), log[-32000:]
