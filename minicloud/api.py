import hmac
import re
from pathlib import Path
from typing import Annotated, Literal
from datetime import timezone
from urllib.parse import urlsplit
from fastapi import FastAPI, Depends, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from .config import Settings, load_settings
from .db import connect, Project, Deployment

STATIC = Path(__file__).parent / 'static'


def iso(dt):
    if not dt:
        return None
    return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).isoformat()


class ProjectInput(BaseModel):
    name: str = Field(min_length=2, max_length=80, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9 _-]*$')
    source: Literal['github', 'demo'] = 'github'
    repo_url: str | None = Field(default=None, max_length=300)
    branch: str = Field(default='main', min_length=1, max_length=100)
    app_port: int = Field(default=8080, ge=1, le=65535)
    health_path: str = Field(default='/', min_length=1, max_length=150)

    @field_validator('repo_url')
    @classmethod
    def safe_repo(cls, value):
        if value is None:
            return value
        value = value.strip()
        if not re.fullmatch(r'https://github\.com/[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*', value):
            raise ValueError('Use a public HTTPS github.com/owner/repository URL')
        return value

    @field_validator('branch')
    @classmethod
    def safe_branch(cls, value):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]*', value) or '..' in value or '//' in value or value.endswith(('/', '.', '.lock')) or any(p.startswith('.') or p.endswith('.lock') for p in value.split('/')):
            raise ValueError('Invalid Git branch name')
        return value

    @field_validator('health_path')
    @classmethod
    def safe_health(cls, value):
        if not re.fullmatch(r'/[A-Za-z0-9._~/-]*', value) or value.startswith('//'):
            raise ValueError('Use a local path, such as /health')
        return value

    @model_validator(mode='after')
    def validate_source(self):
        if self.source == 'github' and not self.repo_url:
            raise ValueError('A GitHub URL is required')
        if self.source == 'demo':
            self.repo_url = None
            self.branch = 'main'
            self.app_port = 8080
            self.health_path = '/health'
        return self


def release_json(d, active_id=None, logs=False):
    result = dict(id=d.id, project_id=d.project_id, kind=d.kind, rollback_from=d.rollback_from,
                  status=d.status, revision=d.revision, image=d.image, host_port=d.host_port,
                  active=d.id == active_id, runtime_state=d.runtime_state, error=d.error,
                  url=f'http://127.0.0.1:{d.host_port}' if d.id == active_id and d.host_port and d.runtime_state == 'running' else None,
                  created_at=iso(d.created_at), started_at=iso(d.started_at), finished_at=iso(d.finished_at))
    if logs:
        result.update(log=d.log, runtime_log=d.runtime_log)
    return result


def project_json(p, d=None):
    return dict(id=p.id, name=p.name, slug=p.slug, source='github' if p.repo_url else 'demo', repo_url=p.repo_url,
                branch=p.branch, app_port=p.app_port, health_path=p.health_path, created_at=iso(p.created_at),
                active_deployment=release_json(d, p.active_deployment_id) if d else None)


def create_app(settings: Settings | None = None):
    cfg = settings or load_settings()
    engine, sessions = connect(cfg)
    app = FastAPI(title='MiniCloud API', version='0.1.0')
    app.state.sessions = sessions
    app.state.engine = engine
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1', 'testserver'])

    def authorize(x_minicloud_token: Annotated[str | None, Header()] = None):
        if not x_minicloud_token or not hmac.compare_digest(x_minicloud_token.encode('utf-8'), cfg.token.encode('utf-8')):
            raise HTTPException(401, 'Invalid or missing operator token')

    auth = [Depends(authorize)]

    def get_project(s, pid):
        p = s.get(Project, pid)
        if p is None:
            raise HTTPException(404, 'Project not found')
        return p

    def enqueue(s, p, kind='build', original=None):
        d = Deployment(project_id=p.id, kind=kind, rollback_from=original.id if original else None,
                       image=original.image if original else None, revision=original.revision if original else None)
        s.add(d)
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
            raise HTTPException(409, 'A deployment is already in progress for this project')
        return release_json(d, p.active_deployment_id)

    @app.get('/api/health')
    def health():
        with sessions() as s:
            s.execute(select(1)).scalar_one()
        return {'status': 'ok', 'mode': 'local single-operator'}

    @app.get('/api/projects', dependencies=auth)
    def projects():
        with sessions() as s:
            items = s.scalars(select(Project).order_by(Project.id.desc())).all()
            return [project_json(p, s.get(Deployment, p.active_deployment_id) if p.active_deployment_id else None) for p in items]

    @app.post('/api/projects', status_code=201, dependencies=auth)
    def create_project(body: ProjectInput):
        slug = re.sub(r'[^a-z0-9]+', '-', body.name.lower()).strip('-')
        with sessions() as s:
            p = Project(name=body.name, slug=slug, repo_url=body.repo_url, branch=body.branch,
                        app_port=body.app_port, health_path=body.health_path)
            s.add(p)
            try:
                s.commit()
            except IntegrityError:
                s.rollback()
                raise HTTPException(409, 'A project with this name already exists')
            return project_json(p)

    @app.get('/api/projects/{pid}', dependencies=auth)
    def detail(pid: int):
        with sessions() as s:
            p = get_project(s, pid)
            d = s.get(Deployment, p.active_deployment_id) if p.active_deployment_id else None
            releases = s.scalars(select(Deployment).where(Deployment.project_id == pid).order_by(Deployment.id.desc()).limit(100)).all()
            return {**project_json(p, d), 'deployments': [release_json(r, p.active_deployment_id) for r in releases]}

    @app.post('/api/projects/{pid}/deploy', status_code=202, dependencies=auth)
    def deploy(pid: int):
        with sessions() as s:
            return enqueue(s, get_project(s, pid))

    @app.post('/api/projects/{pid}/rollback/{did}', status_code=202, dependencies=auth)
    def rollback(pid: int, did: int):
        with sessions() as s:
            p = get_project(s, pid)
            d = s.get(Deployment, did)
            if not d or d.project_id != pid or d.status != 'succeeded' or not d.image:
                raise HTTPException(400, 'Rollback requires a successful release in this project')
            if d.id == p.active_deployment_id:
                raise HTTPException(409, 'This release is already active')
            return enqueue(s, p, 'rollback', d)

    @app.get('/api/deployments/{did}', dependencies=auth)
    def deployment(did: int):
        with sessions() as s:
            d = s.get(Deployment, did)
            if not d:
                raise HTTPException(404, 'Deployment not found')
            p = get_project(s, d.project_id)
            return release_json(d, p.active_deployment_id, logs=True)

    @app.get('/api/overview', dependencies=auth)
    def overview():
        with sessions() as s:
            count = lambda *conditions: s.scalar(select(func.count()).select_from(Deployment).where(*conditions))
            return {'projects': s.scalar(select(func.count()).select_from(Project)), 'deployments': count(),
                    'running': count(Deployment.runtime_state == 'running', Deployment.id.in_(select(Project.active_deployment_id))),
                    'in_progress': count(Deployment.status.in_(['queued', 'building', 'starting'])),
                    'failed': count(Deployment.status == 'failed')}

    app.mount('/', StaticFiles(directory=STATIC, html=True), name='dashboard')
    return app
