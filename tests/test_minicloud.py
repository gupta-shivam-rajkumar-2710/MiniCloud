from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from minicloud.api import create_app
from minicloud.config import Settings
from minicloud.db import Deployment, Project
from minicloud.worker import Worker
from minicloud.runner import command, CommandError, DockerRunner

TOKEN = 'local-test-operator-token-123456789'
HEADERS = {'X-MiniCloud-Token': TOKEN}


class FakeRunner:
    def __init__(self):
        self.containers = {}
        self.images = set()
        self.fail = False
        self.builds = 0
        self.stopped = []

    def names(self, did):
        return f'image:{did}', f'container-{did}'

    def build(self, project, image, log):
        self.builds += 1
        self.images.add(image)
        log('build output\n')
        return f'commit-{self.builds}'

    def start(self, project, image, container, log):
        if image not in self.images:
            raise RuntimeError('Image missing')
        self.containers[container] = image
        return 20000 + int(container.split('-')[-1])

    def wait_healthy(self, port, path, log):
        if self.fail:
            raise RuntimeError('Health check failed')
        log('Healthy\n')

    def stop(self, container):
        self.stopped.append(container)
        self.containers.pop(container, None)

    def snapshot(self, container):
        return ('running', 'app output') if container in self.containers else ('exited', '')


@pytest.fixture
def stack(tmp_path):
    settings = Settings(tmp_path, f'sqlite:///{tmp_path / "test.db"}', TOKEN)
    app = create_app(settings)
    with TestClient(app, headers=HEADERS) as client:
        runner = FakeRunner()
        worker = Worker(app.state.sessions, runner)
        yield client, worker, runner, app.state.sessions
    app.state.engine.dispose()


def create(client, name='Demo'):
    response = client.post('/api/projects', json={'name': name, 'source': 'demo'})
    assert response.status_code == 201, response.text
    return response.json()['id']


def queue(client, pid):
    response = client.post(f'/api/projects/{pid}/deploy')
    assert response.status_code == 202, response.text
    return response.json()['id']


def active(client, pid):
    return client.get(f'/api/projects/{pid}').json()['active_deployment']


def test_auth_and_static(stack):
    client, *_ = stack
    assert client.get('/api/health').json()['status'] == 'ok'
    assert client.get('/api/projects', headers={'X-MiniCloud-Token': 'bad'}).status_code == 401
    assert client.get('/api/projects', headers={'Host': 'evil.example'}).status_code == 400
    assert 'MiniCloud' in client.get('/').text
    assert client.get('/app.js').status_code == 200


def test_project_validation(stack):
    client, *_ = stack
    pid = create(client)
    p = client.get(f'/api/projects/{pid}').json()
    assert p['app_port'] == 8080 and p['health_path'] == '/health'
    assert client.post('/api/projects', json={'name':'Demo','source':'demo'}).status_code == 409
    for url in ['file:///etc/passwd', 'https://github.com.evil.test/a/b', 'https://user@github.com/a/b', 'https://github.com/a/b?x=1']:
        assert client.post('/api/projects', json={'name':'Unsafe','repo_url':url}).status_code == 422
    for branch in ['--upload-pack=evil','a..b','a/.bad','a//b']:
        assert client.post('/api/projects', json={'name':'Unsafe','repo_url':'https://github.com/a/b','branch':branch}).status_code == 422
    assert client.post('/api/projects', json={'name':'Unsafe','repo_url':'https://github.com/a/b','health_path':'//other'}).status_code == 422
    assert client.post('/api/projects', json={'name':'Good','repo_url':'https://github.com/a/b.git','branch':'feature/test','app_port':3000,'health_path':'/health'}).status_code == 201


def test_queue_and_deploy(stack):
    client, worker, runner, _ = stack
    pid = create(client)
    did = queue(client, pid)
    assert client.post(f'/api/projects/{pid}/deploy').status_code == 409
    assert worker.execute_next()
    assert not worker.execute_next()
    assert active(client, pid)['id'] == did
    assert active(client, pid)['url'] == f'http://127.0.0.1:{20000+did}'
    worker.refresh()
    release = client.get(f'/api/deployments/{did}').json()
    assert release['status'] == 'succeeded' and 'build output' in release['log']
    assert release['runtime_log'] == 'app output'
    assert client.get('/api/overview').json() == {'projects':1,'deployments':1,'running':1,'in_progress':0,'failed':0}


def test_failed_deploy_preserves_active(stack):
    client, worker, runner, _ = stack
    pid = create(client)
    first = queue(client, pid)
    worker.execute_next()
    runner.fail = True
    second = queue(client, pid)
    worker.execute_next()
    assert active(client, pid)['id'] == first
    assert f'container-{first}' in runner.containers
    assert f'container-{second}' not in runner.containers
    d = client.get(f'/api/deployments/{second}').json()
    assert d['status'] == 'failed' and 'Health check failed' in d['error']


def test_rollback_reuses_image(stack):
    client, worker, runner, _ = stack
    pid = create(client)
    first = queue(client, pid)
    worker.execute_next()
    second = queue(client, pid)
    worker.execute_next()
    assert f'container-{first}' not in runner.containers
    assert active(client, pid)['id'] == second
    response = client.post(f'/api/projects/{pid}/rollback/{first}')
    assert response.status_code == 202
    rid = response.json()['id']
    worker.execute_next()
    a = active(client, pid)
    assert a['id'] == rid and a['image'] == f'image:{first}' and a['revision'] == 'commit-1'
    assert runner.builds == 2
    assert f'container-{second}' not in runner.containers
    assert client.post(f'/api/projects/{pid}/rollback/{rid}').status_code == 409
    other = create(client,'Other')
    assert client.post(f'/api/projects/{other}/rollback/{first}').status_code == 400


def test_interrupted_jobs_recovered(stack):
    client, worker, runner, sessions = stack
    pid = create(client)
    first = queue(client, pid)
    worker.execute_next()
    interrupted = queue(client, pid)
    assert worker.claim() == interrupted
    with sessions.begin() as s:
        d = s.get(Deployment, interrupted)
        d.container = f'container-{interrupted}'
        d.status = 'starting'
    runner.containers[f'container-{interrupted}'] = 'candidate'
    worker.recover()
    assert active(client, pid)['id'] == first
    assert f'container-{first}' in runner.containers
    assert f'container-{interrupted}' not in runner.containers
    assert client.get(f'/api/deployments/{interrupted}').json()['status'] == 'failed'
    assert queue(client, pid)


def test_runtime_exit_and_empty_url(stack):
    client, worker, runner, _ = stack
    pid = create(client)
    did = queue(client, pid)
    worker.execute_next()
    runner.containers.clear()
    worker.refresh()
    assert active(client,pid)['runtime_state'] == 'exited'
    assert active(client,pid)['url'] is None
    assert client.get('/api/overview').json()['running'] == 0


def test_command_stream_and_failure():
    import sys
    output = []
    result = command([sys.executable, '-c', 'print("hello")'], log=output.append)
    assert result == 'hello' and ''.join(output) == 'hello\n'
    with pytest.raises(CommandError):
        command([sys.executable, '-c', 'raise SystemExit(2)'])
    with pytest.raises(TimeoutError):
        command([sys.executable, '-c', 'import time; time.sleep(10)'], timeout=.1)


def test_docker_commands_are_bounded(monkeypatch, tmp_path):
    calls = []
    def fake_command(args, **kwargs):
        calls.append(args)
        return '127.0.0.1:32123' if args[:2] == ['docker','port'] else ''
    monkeypatch.setattr('minicloud.runner.command',fake_command)
    runner = DockerRunner(Settings(tmp_path, 'sqlite://', TOKEN))
    image, name = runner.names(1)
    project = Project(name='Demo', slug='demo', app_port=8080, health_path='/health')
    runner.build(project, image, lambda _:None)
    assert runner.start(project, image, name, lambda _:None) == 32123
    run = next(c for c in calls if c[:2] == ['docker','run'])
    for option in ['--memory','--cpus','--pids-limit','--cap-drop','--security-opt','127.0.0.1::8080']:
        assert option in run
    assert '--privileged' not in run and '-v' not in run
    runner.stop('unrelated-container')
    assert not any(c[:3] == ['docker','rm','-f'] for c in calls)
