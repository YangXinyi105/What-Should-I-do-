"""Safe directory resolution, cross-platform writer locks, and atomic JSON publication."""
from contextlib import contextmanager
import errno
import json
import os
import re
import tempfile
from pathlib import Path


def artifact_directory(root, report):
    """Resolve `report['artifact_directory']` inside `root` (or `root` itself for legacy flat runs).

    Validates the strict `run-<32 hex>` naming pattern and rejects symlinks or missing
    directories so untrusted or malformed report metadata cannot traverse outside `root`.
    """
    root = Path(root)
    if "artifact_directory" not in report:
        return root
    name = report["artifact_directory"]
    if not isinstance(name, str) or not re.fullmatch(r"run-[0-9a-f]{32}", name):
        raise ValueError("Invalid evaluation artifact directory")
    directory = root / name
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Published evaluation directory is unavailable")
    return directory

@contextmanager
def publication_lock(path):
    """Acquire a non-blocking exclusive file lock on `path` (`msvcrt` on Windows, `flock` on POSIX).

    Ensures at most one local evaluation or benchmark process publishes into the results
    folder at a time; the OS kernel automatically releases the lock if the writer crashes.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise RuntimeError(f"Another writer holds {path.name}. Retry after it finishes.") from exc
            raise
        # Leaving the `with handle` block closes the descriptor and releases the OS lock.
        yield


def atomic_json(path, value):
    """Serialise `value` (strictly finite JSON) to a sibling temp file and atomically replace `path`."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        scratch = Path(stream.name)
    try:
        scratch.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        scratch.replace(path)
    finally:
        scratch.unlink(missing_ok=True)
