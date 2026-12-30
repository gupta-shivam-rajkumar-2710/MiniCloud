from dataclasses import dataclass
from pathlib import Path
import os
import secrets


@dataclass(frozen=True)
class Settings:
    state_dir: Path
    database_url: str
    token: str
    build_timeout: int = 600
    health_timeout: int = 45
    poll_interval: float = 1.5
    memory: str = '256m'
    cpus: str = '0.5'


def load_settings() -> Settings:
    state = Path(os.environ.get('MINICLOUD_STATE_DIR', '.minicloud')).resolve()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    token = os.environ.get('MINICLOUD_TOKEN')
    if not token:
        path = state / 'token'
        # Atomic publication: both API and worker can start at once.
        if not path.exists():
            tmp = state / ('.token-' + secrets.token_hex(8))
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(secrets.token_urlsafe(32))
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
            finally:
                tmp.unlink(missing_ok=True)
        token = path.read_text().strip()
    if len(token) < 24:
        raise ValueError('MINICLOUD_TOKEN must have at least 24 characters')
    return Settings(state, os.environ.get('DATABASE_URL', f'sqlite:///{state / "minicloud.db"}'), token)
