"""Volume headroom checks for local research writes."""

import errno
import io
import os
from pathlib import Path
import shutil
from stat import S_ISDIR
import tempfile


RESERVE_ENV = "JUNCTIONRL_LOCAL_RESERVE_BYTES"
DEFAULT_RESERVE_BYTES = 512 * 1024 * 1024


def reserve_bytes():
    """Return the process policy, independently of the reviewed configuration."""
    raw = os.environ.get(RESERVE_ENV)
    if raw is None:
        return DEFAULT_RESERVE_BYTES
    try:
        reserve = int(raw)
    except ValueError as error:
        raise ValueError(f"{RESERVE_ENV} must be a nonnegative integer.") from error
    if reserve < 0:
        raise ValueError(f"{RESERVE_ENV} must be a nonnegative integer.")
    return reserve


def _existing_path(path):
    path = Path(path).resolve()
    while True:
        try:
            mode = path.stat().st_mode
            return path if S_ISDIR(mode) else path.parent
        except FileNotFoundError:
            if path.parent == path:
                raise
            path = path.parent


def check_headroom(path, *, write_bytes=0):
    """Check available space at the actual volume, including growth for this write."""
    if type(write_bytes) is not int or write_bytes < 0:
        raise ValueError("write_bytes must be a nonnegative integer.")
    target = _existing_path(path)
    reserve = reserve_bytes()
    available = shutil.disk_usage(target).free
    if available < reserve + write_bytes:
        raise OSError(errno.ENOSPC,
                      f"Free space {available} B cannot preserve the configured {reserve} B reserve "
                      f"with a {write_bytes} B write", str(target))


def check_run_headroom(run):
    """Preflight the run and the process's simulator temporary directory."""
    check_headroom(run)
    check_headroom(tempfile.gettempdir())


class ReservedWriter(io.FileIO):
    """Check growth before each buffered write reaches the staging file."""

    def write(self, data):
        growth = max(0, self.tell() + memoryview(data).nbytes - os.fstat(self.fileno()).st_size)
        check_headroom(self.name, write_bytes=growth)
        return super().write(data)
