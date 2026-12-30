"""Single worker: durable queue, health-gated activation and rollback."""
import fcntl
import time
from sqlalchemy import select, update
from .config import load_settings
from .db import connect, Project, Deployment, utcnow
from .runner import DockerRunner


class Worker:
    def __init__(self, sessions, runner):
        self.sessions = sessions
        self.runner = runner

    def append(self, did, message):
        with self.sessions.begin() as s:
            d = s.get(Deployment, did)
            d.log = (d.log + message)[-160000:]

    def claim(self):
        with self.sessions.begin() as s:
            did = s.scalar(select(Deployment.id).where(Deployment.status == 'queued').order_by(Deployment.id).limit(1))
            if did is None:
                return None
            changed = s.execute(update(Deployment).where(Deployment.id == did, Deployment.status == 'queued')
                                .values(status='building', started_at=utcnow())).rowcount
            return did if changed else None

    def execute_next(self):
        did = self.claim()
        if did is None:
            return False
        image, container = self.runner.names(did)
        log = lambda message: self.append(did, message)
        old_container = None
        try:
            with self.sessions() as s:
                d = s.get(Deployment, did)
                p = s.get(Project, d.project_id)
                if d.kind == 'rollback':
                    image = d.image
                revision = d.revision
                kind = d.kind
            with self.sessions.begin() as s:
                d = s.get(Deployment, did)
                d.image = image
                d.container = container
            if kind == 'build':
                revision = self.runner.build(p, image, log)
            else:
                log(f'Reusing retained image {image}\n')
            with self.sessions.begin() as s:
                d = s.get(Deployment, did)
                d.revision = revision
                d.status = 'starting'
            port = self.runner.start(p, image, container, log)
            self.runner.wait_healthy(port, p.health_path, log)
            # Promote the candidate and update the active pointer in one transaction.
            with self.sessions.begin() as s:
                d = s.get(Deployment, did)
                p = s.get(Project, d.project_id)
                if p.active_deployment_id:
                    old = s.get(Deployment, p.active_deployment_id)
                    old_container = old.container
                    old.runtime_state = 'retired'
                d.host_port = port
                d.status = 'succeeded'
                d.runtime_state = 'running'
                d.finished_at = utcnow()
                d.log = (d.log + 'Release activated successfully.\n')[-160000:]
                p.active_deployment_id = did
        except Exception as exc:
            # A failed candidate must not change the last good active release.
            try:
                runtime_state, runtime_log = self.runner.snapshot(container)
            except Exception:
                runtime_log = ''
            try:
                self.runner.stop(container)
            except Exception as cleanup:
                log(f'Cleanup warning: {cleanup}\n')
            with self.sessions.begin() as s:
                d = s.get(Deployment, did)
                d.status = 'failed'
                d.error = str(exc)[-2000:]
                d.runtime_log = runtime_log
                d.runtime_state = 'failed'
                d.finished_at = utcnow()
                d.log = (d.log + f'FAILED: {exc}\n')[-160000:]
            return True
        # Cleanup is deliberately separate: an old-container cleanup failure cannot undo promotion.
        if old_container:
            try:
                self.runner.stop(old_container)
            except Exception as exc:
                log(f'Old container cleanup warning: {exc}\n')
        return True

    def recover(self):
        """Under the single-worker lock, fail interrupted jobs and clean stale containers."""
        with self.sessions.begin() as s:
            interrupted = s.scalars(select(Deployment).where(Deployment.status.in_(['building', 'starting']))).all()
            for d in interrupted:
                d.status = 'failed'
                d.error = 'Worker interrupted; queue a new deployment to retry.'
                d.runtime_state = 'failed'
                d.finished_at = utcnow()
                d.log = (d.log + '\n' + d.error + '\n')[-160000:]
        self.cleanup_inactive()

    def cleanup_inactive(self):
        with self.sessions() as s:
            active_ids = set(s.scalars(select(Project.active_deployment_id).where(Project.active_deployment_id.is_not(None))).all())
            stale = [(d.id, d.container) for d in s.scalars(select(Deployment).where(Deployment.status.in_(['succeeded', 'failed']), Deployment.container.is_not(None))) if d.id not in active_ids]
        for did, name in stale:
            try:
                self.runner.stop(name)
            except Exception as exc:
                print(f'Cleanup pending for release {did}: {exc}', flush=True)
                continue
            with self.sessions.begin() as s:
                s.get(Deployment, did).container = None

    def refresh(self):
        with self.sessions() as s:
            releases = [(d.id, d.container) for d in s.scalars(select(Deployment).where(Deployment.id.in_(select(Project.active_deployment_id)))) if d.container]
        for did, name in releases:
            try:
                state, log = self.runner.snapshot(name)
            except Exception:
                state, log = 'unknown', ''
            with self.sessions.begin() as s:
                d = s.get(Deployment, did)
                d.runtime_state = state
                if log:
                    d.runtime_log = log


def main():
    settings = load_settings()
    # Supported on macOS and Linux. All processes must use the same state directory.
    with open(settings.state_dir / 'worker.lock', 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('A MiniCloud worker is already running in this state directory.')
        _, sessions = connect(settings)
        runner = DockerRunner(settings)
        try:
            runner.preflight()
        except Exception as exc:
            raise SystemExit(f'Docker/Git preflight failed: {exc}. Start Docker Desktop and try again.')
        worker = Worker(sessions, runner)
        worker.recover()
        print('MiniCloud worker ready. Press Ctrl+C to stop.', flush=True)
        last_refresh = 0
        last_cleanup = 0
        try:
            while True:
                processed = worker.execute_next()
                now = time.monotonic()
                if now - last_refresh >= 5:
                    worker.refresh()
                    last_refresh = now
                if now - last_cleanup >= 30:
                    worker.cleanup_inactive()
                    last_cleanup = now
                if not processed:
                    time.sleep(settings.poll_interval)
        except KeyboardInterrupt:
            print('\nWorker stopped. Interrupted releases will be recovered on next start.', flush=True)


if __name__ == '__main__':
    main()
