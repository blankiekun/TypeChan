"""Safe writes to the user's files."""

import os
import secrets
from pathlib import Path

from typechan import TypeChanError, paths


def atomic_write(path: Path, data: str | bytes, mode: int | None = None) -> None:
    """Replace path with data, so a crash leaves either the old or the new file.

    Creates missing folders, writes through symlinks, and keeps the permissions
    of an existing file. mode overrides the permissions. Text is saved as UTF-8.
    """
    if isinstance(data, str):
        data = data.encode()
    try:
        _replace(_real(path), data, mode)
    except OSError as e:
        raise TypeChanError(f"cannot write {path}: {e.strerror or e}") from e


def write_config(path: Path, data: str | bytes) -> None:
    """atomic_write for a file the user or another program owns: backs it up first."""
    backup_once(path)
    atomic_write(path, data)


def backup_once(path: Path) -> Path | None:
    """Keep a copy of path as it was before TypeChan first touched it.

    Returns the copy, or None if path did not exist at that time. Later calls
    change nothing.
    """
    try:
        real = _real(path)
        copy = _backup_path(real)
        # Remembers that there was no original. Without it, the second change
        # would save TypeChan's own file as if it were the user's.
        absent = copy.with_name(copy.name.removesuffix(".orig") + ".absent")
        if copy.exists():
            return copy
        if absent.exists():
            return None
        # Copies of files from private folders must stay private.
        paths.typechan_state_dir().mkdir(parents=True, exist_ok=True)
        (paths.typechan_state_dir() / "backups").mkdir(mode=0o700, exist_ok=True)
        try:
            data, mode = real.read_bytes(), real.stat().st_mode & 0o777
        except FileNotFoundError:
            _replace(absent, b"", None)
            return None
        _replace(copy, data, mode)
        return copy
    except OSError as e:
        raise TypeChanError(f"cannot back up {path}: {e.strerror or e}") from e


def _real(path: Path) -> Path:
    return Path(path).resolve()


def _backup_path(real: Path) -> Path:
    # Not beside the original: karukan and Fcitx 5 read whole folders.
    root = paths.typechan_state_dir() / "backups"
    return root / f"{real.relative_to('/')}.orig"


def _replace(real: Path, data: bytes, mode: int | None) -> None:
    try:
        old_mode = real.stat().st_mode & 0o777
        # A rename would ignore that the user made the file read-only.
        if not os.access(real, os.W_OK):
            raise PermissionError(None, "the file is read-only")
        if mode is None:
            mode = old_mode
    except FileNotFoundError:
        pass
    real.parent.mkdir(parents=True, exist_ok=True)
    tmp = real.with_name(f".typechan-{secrets.token_hex(8)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666 if mode is None else 0o600)
    try:
        with open(fd, "wb") as f:
            if mode is not None:
                os.fchmod(fd, mode)
            f.write(data)
            f.flush()
            os.fsync(fd)
        os.replace(tmp, real)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
