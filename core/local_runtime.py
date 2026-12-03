"""Local storage preflight and exclusive process ownership."""

import os
from contextlib import contextmanager
from pathlib import Path

from core.database import database_health


def paths(root: str | None = None, db: str | None = None) -> tuple[Path, Path]:
    folder = root or os.environ.get("TRENDFORGE_DATA_DIR", "")
    database = db or os.environ.get("DATABASE_PATH", "")
    if not folder or not database:
        raise ValueError("Both TRENDFORGE_DATA_DIR and DATABASE_PATH are required")
    location = Path(folder).expanduser().resolve()
    target = Path(database).expanduser().resolve()
    if target != location / "database" / "trendforge.db":
        raise ValueError(
            "Database must be C:\\TrendForgeData\\database\\trendforge.db "
            "relative to configured data root"
        )
    return location, target


def preflight(root: str | None = None, db: str | None = None) -> dict:
    try:
        location, target = paths(root, db)
    except ValueError as exc:
        return {"status": "blocked", "reason": str(exc)}
    if not location.is_dir():
        return {"status": "blocked", "reason": "data_root_missing"}
    health = database_health(str(target))
    return {
        "status": "ready" if health.get("status") == "ready" else "blocked",
        "database": str(target),
        "data_root": str(location),
        "schema": health.get("status"),
        "tables": health.get("tables"),
        "integrity": health.get("integrity_check"),
        "mode": "observe_only",
        "live_orders_enabled": False,
        "paper_orders_enabled": False,
        "automatic_scanning_enabled": False,
    }


@contextmanager
def exclusive_lock(path: Path):
    """Interprocess lock, released when the process exits (including crashes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    locked = False
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Local engine already running") from exc
        else:
            import fcntl

            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("Local engine already running") from exc
        locked = True
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode("ascii"))
        yield
    finally:
        if locked:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
