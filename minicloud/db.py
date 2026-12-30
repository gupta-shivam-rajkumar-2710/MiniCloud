from datetime import datetime, timezone
from sqlalchemy import create_engine, event, ForeignKey, Index, String, Text, Integer, DateTime, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .config import Settings


def utcnow():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = 'projects'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    repo_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    branch: Mapped[str] = mapped_column(String(100), default='main')
    app_port: Mapped[int] = mapped_column(Integer)
    health_path: Mapped[str] = mapped_column(String(150), default='/')
    active_deployment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Deployment(Base):
    __tablename__ = 'deployments'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    kind: Mapped[str] = mapped_column(String(20), default='build')
    rollback_from: Mapped[int | None] = mapped_column(ForeignKey('deployments.id'), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default='queued')
    revision: Mapped[str | None] = mapped_column(String(80), nullable=True)
    image: Mapped[str | None] = mapped_column(String(180), nullable=True)
    container: Mapped[str | None] = mapped_column(String(120), nullable=True)
    host_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    log: Mapped[str] = mapped_column(Text, default='')
    runtime_log: Mapped[str] = mapped_column(Text, default='')
    runtime_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


busy = text("status IN ('queued','building','starting')")
Index('one_pending_per_project', Deployment.project_id, unique=True,
      sqlite_where=busy, postgresql_where=busy)


def connect(settings: Settings):
    kwargs = {'connect_args': {'check_same_thread': False, 'timeout': 15}} if settings.database_url.startswith('sqlite:') else {}
    engine = create_engine(settings.database_url, pool_pre_ping=True, **kwargs)
    if settings.database_url.startswith('sqlite:'):
        @event.listens_for(engine, 'connect')
        def configure(dbapi, _):
            cursor = dbapi.cursor()
            cursor.execute('PRAGMA foreign_keys=ON')
            cursor.execute('PRAGMA journal_mode=WAL')
            cursor.close()
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False)
