"""Process ownership for a local SQLite database on Linux."""

import errno
import sys
from contextlib import contextmanager
from pathlib import Path


def _lock_path(database: Path) -> Path:
    database = database.resolve()
    return database.with_name(database.name + ".executor.lock")


def executor_lock_held(database: Path) -> bool:
    """Sample the lock without creating or writing its file."""
    import fcntl

    try:
        handle = _lock_path(database).open("rb")
    except FileNotFoundError:
        return False
    with handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


@contextmanager
def execution_guard(database: Path):
    if sys.platform != "linux":
        raise RuntimeError("Database execution lock is supported only on Linux local storage.")
    import fcntl

    database = database.resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    lock_path = _lock_path(database)
    with lock_path.open("a+b") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EAGAIN}:
                raise RuntimeError("Another PSE executor owns this database.") from exc
            raise
        if database.exists() and database.stat().st_nlink != 1:
            raise RuntimeError("Hard-linked SQLite databases are not supported for execution.")
        yield database
