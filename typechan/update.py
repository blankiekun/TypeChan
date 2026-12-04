"""Replace the AppImage with a newer one from GitHub. A package manager updates the other copies."""

import argparse
import hashlib
import http.client
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from typechan import TypeChanError, __version__

REPO = "blankiekun/TypeChan"
ASSET = "TypeChan-x86_64.AppImage"
_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
_TIMEOUT = 20


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    sha256: str


def appimage() -> Path | None:
    """The file this copy runs from. The AppImage runtime sets the variable."""
    file = os.environ.get("APPIMAGE")
    return Path(file) if file and Path(file).is_file() else None


def check() -> Release | None:
    """The latest release, if it is newer than this copy."""
    try:
        with _open(_LATEST) as response:
            release = _parse(response.read(1024 * 1024))
    except (OSError, http.client.HTTPException) as e:
        raise TypeChanError(f"cannot look for updates: {e}") from e
    return release if _numbers(release.version) > _numbers(__version__) else None


def install(release: Release, progress: Callable[[int], object] = lambda percent: None) -> None:
    file = appimage()
    if not file:
        raise TypeChanError("only the AppImage can update itself")
    try:
        # Beside the old file, so that replacing it is one step. Also removed if the app closes.
        with tempfile.TemporaryDirectory(dir=file.parent, prefix=".typechan-") as folder:
            new = Path(folder, ASSET)
            _download(release, new, progress)
            new.chmod(file.stat().st_mode | 0o100)
            # The running copy keeps the old file open.
            new.replace(file)
    except (OSError, http.client.HTTPException) as e:
        raise TypeChanError(f"cannot update {file}: {e}") from e


def start_new() -> None:
    subprocess.Popen(
        [str(appimage())],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        # Without what the app's window changed for itself. AppImageLauncher would ask
        # whether to move the file, which the user has decided before.
        env=dict(os.environ) | {"APPIMAGELAUNCHER_DISABLE": "1"},
    )


def _open(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "TypeChan"})
    return urllib.request.urlopen(request, timeout=_TIMEOUT)


def _parse(data: bytes) -> Release:
    try:
        release = json.loads(data)
        version = re.fullmatch(r"v(\d+(?:\.\d+)*)", release["tag_name"])[1]
        (asset,) = (a for a in release["assets"] if a["name"] == ASSET)
        sha256 = re.fullmatch(r"sha256:([0-9a-f]{64})", asset["digest"])[1]
        url = f"https://github.com/{REPO}/releases/download/v{version}/{ASSET}"
        return Release(version, url, int(asset["size"]), sha256)
    except (ValueError, KeyError, TypeError) as e:
        raise TypeChanError("cannot look for updates: the latest release is incomplete") from e


def _download(release: Release, target: Path, progress: Callable[[int], object]) -> None:
    digest, size, shown = hashlib.sha256(), 0, -1
    with _open(release.url) as response, target.open("wb") as f:
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > release.size:
                break
            digest.update(chunk)
            f.write(chunk)
            if (percent := size * 100 // release.size) != shown:
                progress(shown := percent)
        f.flush()
        os.fsync(f.fileno())
    if size != release.size or digest.hexdigest() != release.sha256:
        raise TypeChanError("the update was damaged on the way and not installed; try again")


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def _cmd_update(args: argparse.Namespace) -> None:
    if not appimage():
        raise TypeChanError("only the AppImage can update itself")
    if not (release := check()):
        print(f"TypeChan {__version__} is the latest version.")
        return
    print(f"Downloading TypeChan {release.version}, {release.size // 10**6} MB")
    install(release)
    print("Updated. Open TypeChan to finish.")


def register(subparsers) -> None:
    p = subparsers.add_parser("update", help="update the AppImage from GitHub")
    p.set_defaults(func=_cmd_update)
