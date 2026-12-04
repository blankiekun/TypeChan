"""karukan, its models and its dictionary, as they come with the AppImage or a package.

packaging/Dockerfile makes the folder. Fcitx 5 loads an addon from any full path,
so everything goes into the home folder and nothing needs root.
"""

import os
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from typechan import TypeChanError, engine, paths
from typechan.files import atomic_write

ADDONS = {"karukan": "karukan", "typechantranslate": "libtypechantranslate"}
# What x86-64-v3 adds and karukan is built to use. Without one of them, Fcitx 5 would crash.
_CPU = {"avx", "avx2", "bmi1", "bmi2", "f16c", "fma", "movbe", "abm"}


def source() -> Path | None:
    """The folder this copy of TypeChan came with. An AppImage's is gone once the app closes."""
    for path in (os.environ.get("TYPECHAN_ENGINE"), "/usr/lib/typechan/engine"):
        if path and Path(path, "VERSION").is_file():
            return Path(path)
    return None


def installed() -> Path | None:
    """The folder karukan is loaded from, if TypeChan set it up."""
    library = _library(paths.fcitx_data_dir() / "addon/karukan.conf")
    # .../engine-VERSION/5.1.12/karukan
    root = library.parent.parent if library.is_absolute() else None
    return root if root and _ours(root) else None


def outdated() -> bool:
    here, new = installed(), source()
    return bool(here and new and _version(here) != _version(new))


def install() -> None:
    """Put the addons, models and dictionary where Fcitx 5 and karukan find them."""
    new = source()
    if not new:
        raise TypeChanError(
            "this copy of TypeChan comes without Karukan; use the TypeChan AppImage"
        )
    _check_cpu()
    fcitx = fcitx_version()
    folders = [d for d in new.iterdir() if re.fullmatch(r"[\d.]+", d.name)]
    folders = sorted((_numbers(d.name), d.name) for d in folders)
    addons = {}
    for needed, folder in folders:
        if needed <= fcitx:
            for name, library in ADDONS.items():
                if (new / folder / f"{library}.so").is_file():
                    addons[name] = f"{folder}/{library}"
    if "karukan" not in addons:
        oldest = ".".join(map(str, folders[0][0]))
        raise TypeChanError(f"Karukan needs Fcitx 5 {oldest} or newer")

    root = new if new.is_relative_to("/usr") else _copy(new)
    data = paths.fcitx_data_dir()
    for name, library in addons.items():
        text = (new / f"share/addon/{name}.conf").read_text()
        text = re.sub(r"(?m)^Library=.*$", lambda _: f"Library={root / library}", text)
        atomic_write(data / f"addon/{name}.conf", text)
    atomic_write(
        data / "inputmethod/karukan.conf", (new / "share/inputmethod/karukan.conf").read_text()
    )
    atomic_write(
        paths.data_home() / "icons/hicolor/128x128/apps/fcitx-karukan.png",
        (new / "share/fcitx-karukan.png").read_bytes(),
    )
    _configure(root)
    # A running Fcitx 5 keeps the old files open, so it does not notice.
    for old in _home().glob("engine-*"):
        if old != root:
            shutil.rmtree(old, ignore_errors=True)


def remove() -> bool:
    """Undo install(). Learned words, the user's dictionary and their settings stay."""
    if not installed():
        return False
    _configure(None)
    data = paths.fcitx_data_dir()
    for name in ADDONS:
        conf = data / f"addon/{name}.conf"
        if _ours(_library(conf).parent.parent):
            conf.unlink()
    (data / "inputmethod/karukan.conf").unlink(missing_ok=True)
    (paths.data_home() / "icons/hicolor/128x128/apps/fcitx-karukan.png").unlink(missing_ok=True)
    for old in _home().glob("engine-*"):
        shutil.rmtree(old, ignore_errors=True)
    return True


def fcitx_version() -> tuple[int, ...]:
    try:
        result = subprocess.run(
            ["fcitx5", "--version"], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TypeChanError(f"cannot run fcitx5: {e}") from e
    if not (match := re.search(r"\d+(\.\d+)+", result.stdout)):
        raise TypeChanError("cannot tell which version of Fcitx 5 this is")
    return _numbers(match[0])


def _configure(root: Path | None) -> None:
    """Point karukan at the files in root, except where the user chose others."""
    data = engine.load()
    files = {
        ("models", "jinen-v2-small-q8"): "small/model.gguf",
        ("models", "jinen-v2-xsmall-q8"): "xsmall/model.gguf",
        ("conversion", "dict_path"): "dict.bin",
    }
    changes = []
    for (section, key), file in files.items():
        value = data.get(section, {}).get(key)
        if key == "dict_path" and value is None and paths.karukan_dict_file().exists():
            continue  # karukan finds the user's own one there
        mine = isinstance(value, str) and _ours(Path(value.removesuffix(f"/{file}")))
        if mine or (value is None and root):
            changes.append((section, key, str(root / file) if root else None))
    engine.change(changes)


def _copy(new: Path) -> Path:
    root = _home() / f"engine-{_version(new)}"
    if root.is_dir():
        return root
    try:
        root.parent.mkdir(parents=True, exist_ok=True)
        size = sum(f.stat().st_size for f in new.rglob("*") if f.is_file())
        if shutil.disk_usage(root.parent).free < size * 1.1:
            raise TypeChanError(f"not enough space in {root.parent}: {size // 10**6} MB needed")
        # Renamed when complete, so half a copy is never used.
        with tempfile.TemporaryDirectory(dir=root.parent, prefix=".engine-") as tmp:
            shutil.copytree(new, Path(tmp, "engine"))
            Path(tmp, "engine").rename(root)
    except (OSError, shutil.Error) as e:
        raise TypeChanError(f"cannot copy Karukan to {root.parent}: {e}") from e
    return root


def _home() -> Path:
    return paths.data_home() / "typechan"


def _ours(root: Path) -> bool:
    return (root.parent == _home() and root.name.startswith("engine-")) or (
        root == Path("/usr/lib/typechan/engine")
    )


def _library(conf: Path) -> Path:
    try:
        match = re.search(r"(?m)^Library=(.*)$", conf.read_text())
    except (OSError, UnicodeDecodeError):
        return Path()
    return Path(match[1]) if match else Path()


def _version(root: Path) -> str:
    try:
        return (root / "VERSION").read_text().strip()
    except OSError:
        return ""


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def _check_cpu() -> None:
    if platform.machine() != "x86_64":
        raise TypeChanError("Karukan comes for 64-bit Intel and AMD processors only")
    try:
        flags = re.search(r"(?m)^flags\s*:(.*)$", Path("/proc/cpuinfo").read_text())
    except OSError as e:
        raise TypeChanError(f"cannot check the processor: {e}") from e
    if not flags or _CPU - {*flags[1].split()}:
        raise TypeChanError("this processor is too old for Karukan, which needs AVX2")
