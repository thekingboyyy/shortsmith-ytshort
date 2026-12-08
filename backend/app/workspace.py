"""Temporary directories with OS leases so cleanup cannot remove live work."""
from contextlib import contextmanager
from pathlib import Path
import os
import shutil
import tempfile

from .config import settings


def lock(handle):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def workspace(prefix):
    directory = Path(tempfile.mkdtemp(prefix=prefix, dir=settings().data_dir))
    try:
        with (directory / ".lease").open("w+b") as handle:
            handle.write(b"1")
            handle.flush()
            lock(handle)
            yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def remove_stale(directory: Path, dry_run: bool):
    # Closing the lease before unlinking is required on Windows. An existing
    # abandoned directory is never reused by a new worker.
    try:
        with (directory / ".lease").open("r+b") as handle:
            lock(handle)
    except (OSError, FileNotFoundError):
        return False
    if not dry_run:
        shutil.rmtree(directory)
    return True
