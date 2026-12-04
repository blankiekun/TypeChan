"""Read-only health checks."""

import argparse
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Literal, NamedTuple

from typechan import TypeChanError, bundle, desktop, engine, paths, setup

DICT_URL = "https://github.com/togatoga/karukan/releases/latest/download/dict.tgz"


# The app shows a button for this.
SETUP = "Run: typechan setup"


class Result(NamedTuple):
    name: str
    status: Literal["ok", "warn", "fail", "unknown"]
    detail: str
    fix: str = ""


def run() -> list[Result]:
    checks: list[tuple[str, Callable[[], tuple[str, ...]]]] = [
        ("Fcitx 5", _fcitx),
        ("Karukan", _karukan),
        ("Karukan settings", _settings),
        ("Conversion model", _model),
        ("System dictionary", _dictionary),
        ("Desktop settings", _environment),
        ("Skins", _skins),
    ]
    results = []
    for name, check in checks:
        try:
            results.append(Result(name, *check()))
        except (TypeChanError, OSError) as e:
            results.append(Result(name, "unknown", str(e)))
    return results


def _fcitx() -> tuple[str, ...]:
    if setup.fcitx_running():
        return "ok", "running"
    return "fail", "not running" if shutil.which("fcitx5") else "not installed", SETUP


def _karukan() -> tuple[str, ...]:
    if not setup.karukan_installed():
        return "fail", "not installed", SETUP
    if missing := _library_missing():
        return missing
    if not setup.karukan_enabled():
        return "warn", "installed, but not one of your input methods", SETUP
    if bundle.outdated():
        return "warn", "older than the one in this TypeChan", SETUP
    if setup.runs_old_karukan():
        return "warn", "updated, but Fcitx 5 still runs the old one", SETUP
    return "ok", "installed and one of your input methods"


def _library_missing() -> tuple[str, ...] | None:
    """Fcitx 5 looks for addon libraries only in its own folder or FCITX_ADDON_DIRS."""
    fix = f"Set FCITX_ADDON_DIRS as described in {setup.BUILD_INSTRUCTIONS}"
    if root := bundle.installed():
        return None if (root / "VERSION").is_file() else ("fail", f"{root} is gone", SETUP)
    if dirs := os.environ.get("FCITX_ADDON_DIRS"):
        if not any(Path(d, "karukan.so").exists() for d in dirs.split(":")):
            return "fail", "karukan.so is in no folder of FCITX_ADDON_DIRS", fix
    elif (paths.fcitx_data_dir() / "addon/karukan.conf").exists():
        return "fail", "installed in your home folder, where Fcitx 5 will not load it", fix
    return None


def _settings() -> tuple[str, ...]:
    path = paths.karukan_config_file()
    try:
        problems = engine.problems()
    except TypeChanError as e:
        problems = [str(e)]
    if problems:
        return (
            "fail",
            "; ".join(problems),
            f"Correct {path}. Until then karukan may ignore the whole file",
        )
    return "ok", f"no problem found in {path}" if path.exists() else "karukan's defaults"


def _bundled() -> bool:
    """Whether setup brings the model and dictionary, which a karukan from elsewhere does not get."""
    return bool(bundle.source() and (bundle.installed() or not setup.karukan_installed()))


def _model() -> tuple[str, ...]:
    # The same choice as spawn_model_loading in karukan-im/core/src/core/engine/init.rs.
    settings = engine.get_all()
    if settings["strategy"] == "adaptive":
        keys = ["model", "light_model"]
    else:
        keys = ["light_model" if settings["strategy"] == "light" else "model"]
    models = engine.models()
    missing = []
    for name in (str(settings[key]) for key in keys):
        match models.get(name):
            case str(path):
                files = [Path(path), Path(path).with_name("tokenizer.json")]
                if absent := [str(f) for f in files if not f.is_file()]:
                    return "fail", f"not found: {', '.join(absent)}", f"Correct [models] {name}"
            case {"repo": str(repo), "filename": str(filename)}:
                if not (_downloaded(repo, filename) and _downloaded(repo, "tokenizer.json")):
                    missing.append(name)
            case _:
                return (
                    "fail",
                    f"{name!r} is not a valid model",
                    "Choose one with: typechan engine set model NAME",
                )
    if missing and _bundled():
        return "warn", "not installed", SETUP
    if missing:
        return (
            "warn",
            f"not downloaded: {', '.join(missing)}",
            "Switch to Karukan while online to download it",
        )
    return "ok", "downloaded"


def _downloaded(repo: str, filename: str) -> bool:
    """Whether the Hugging Face cache has the file at the default revision, main."""
    folder = paths.huggingface_hub_dir() / f"models--{repo.replace('/', '--')}"
    try:
        commit = (folder / "refs/main").read_text().strip()
    except FileNotFoundError:
        return False
    return (folder / "snapshots" / commit / filename).is_file()


def _dictionary() -> tuple[str, ...]:
    custom = engine.dict_path()
    path = Path(custom) if custom is not None else paths.karukan_dict_file()
    fix = f"Download {DICT_URL} and unpack dict.bin to {path.parent}"
    if not path.is_absolute():
        return "fail", f"dict_path must be a full path, not {path}", "Correct dict_path"
    try:
        with path.open("rb") as f:
            header = f.read(8)
    except FileNotFoundError:
        return "warn", "not installed, so fewer words are known", SETUP if _bundled() else fix
    # Magic and version, see Dictionary::load in karukan-engine/src/dict.rs.
    if header != b"KRKN\x01\0\0\0":
        return "fail", f"{path} is not a dictionary karukan can read", fix
    return "ok", str(path)


def _environment() -> tuple[str, ...]:
    if not desktop.session():
        return "unknown", "this does not look like a desktop session (XDG_SESSION_TYPE)"
    if not (needs := desktop.needs()):
        return "ok", "suited to this desktop"
    if desktop.KWIN in needs or not desktop.waits_for_login():
        return "warn", "apps are not told to use Fcitx 5", SETUP
    names = ", ".join(needs)
    return (
        "warn",
        "not active yet",
        f"Log out and in. If this stays, remove {names} from /etc/environment and your shell's files",
    )


def _skins() -> tuple[str, ...]:
    if not setup.fcitx_running():
        return "unknown", "Fcitx 5 is not running"
    (ui,) = setup.fcitx_call("CurrentUI")
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland"
    if ui == "kimpanel":
        if "kde" not in desktop.names():
            return (
                "fail",
                "the desktop's input method panel draws the candidate window and ignores skins",
                "Turn off that panel or extension, if the window still appears without it",
            )
        # Plasma draws the window on X11. On Wayland the classic UI does, but
        # ClassicUI::reloadTheme then forces the Plasma theme if it can make one.
        if not wayland or shutil.which("fcitx5-plasma-theme-generator"):
            return (
                "fail",
                "KDE's Input Method Panel widget is active, so Fcitx 5 uses the Plasma look",
                "Remove the Input Method Panel widget from your panel, or turn off the "
                "'KDE Input Method Panel' addon in Fcitx 5's settings",
            )
        return "ok", "Fcitx 5 draws the candidate window"
    if ui == "typechan-ui":
        return "ok", "Fcitx 5 draws the candidate window, with animated skins"
    # Fcitx 5 falls back without a word, for example after an update.
    if "gnome" not in desktop.names() and any(
        (d / "addon/typechan-ui.conf").is_file() for d in paths.fcitx_data_dirs()
    ):
        return (
            "warn",
            "animated skins are installed but not in use, so skins do not move",
            "Restart Fcitx 5. If that does not help, rebuild typechan-ui for your Fcitx 5 version",
        )
    if ui == "classicui":
        if wayland and "gnome" in desktop.names():
            return "unknown", "untested on GNOME with Wayland; some apps may not show the skin"
        return "ok", "Fcitx 5 draws the candidate window"
    return "unknown", f"the candidate window is drawn by {ui or 'nothing'}"


def _cmd_doctor(args: argparse.Namespace) -> int:
    results = run()
    for r in results:
        print(f"{r.status:7}  {r.name}: {r.detail}")
        if r.fix:
            print(f"{'':7}  -> {r.fix}")
    return int(any(r.status == "fail" for r in results))


def register(subparsers) -> None:
    p = subparsers.add_parser("doctor", help="check the Japanese input setup")
    p.set_defaults(func=_cmd_doctor)
