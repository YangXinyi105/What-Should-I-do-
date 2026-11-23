"""Locate the files belonging to a single published evaluation."""
from contextlib import contextmanager
import errno
import json
import os
import re
import tempfile
from pathlib import Path


def artifact_directory(root, report):
    """Resolve an immutable run directory, or the original flat package layout."""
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
    """Keep one local writer. The OS releases the advisory lock if a process dies."""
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
        # Closing this handle releases the lock, even on a failed publication.
        yield


def atomic_json(path, value):
    """Expose either the previous JSON document or its complete replacement."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        scratch = Path(stream.name)
    try:
        scratch.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        scratch.replace(path)
    finally:
        scratch.unlink(missing_ok=True)
