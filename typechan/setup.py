"""One step from nothing to Japanese input: Fcitx 5, karukan, the desktop's settings."""

import argparse
import contextlib
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

from typechan import TypeChanError, bundle, desktop, paths, skins
from typechan.files import backup_once, write_config

KARUKAN = "karukan"
# By ID or ID_LIKE in os-release. Debian's fcitx5 recommends the parts for GTK and Qt.
_PACKAGES = {
    "arch": "pacman -S --needed --noconfirm fcitx5 fcitx5-gtk fcitx5-qt fcitx5-configtool wl-clipboard",
    "debian": "apt-get update && apt-get install -y --install-recommends fcitx5 wl-clipboard",
    "ubuntu": "apt-get update && apt-get install -y --install-recommends fcitx5 wl-clipboard",
    "fedora": "dnf install -y fcitx5 fcitx5-autostart fcitx5-gtk fcitx5-qt fcitx5-configtool wl-clipboard",
    "opensuse": "zypper --non-interactive install fcitx5 fcitx5-gtk3 fcitx5-gtk4 "
    "fcitx5-qt5 fcitx5-qt6 fcitx5-configtool wl-clipboard",
}
BUILD_INSTRUCTIONS = (
    "https://github.com/togatoga/karukan/blob/main/karukan-im/fcitx5/README.md#install"
)


def set_up() -> None:
    """Do all that is missing."""
    if not shutil.which("fcitx5"):
        _install_fcitx()
    if bundle.installed() or not karukan_installed():
        bundle.install()
        skins.keep_vertical()
    desktop.set_up()
    if not fcitx_running():
        desktop.start_fcitx()
        _wait_for_fcitx()
    elif runs_old_karukan():
        restart_fcitx()
    add_karukan()


def runs_old_karukan() -> bool:
    """Whether Fcitx 5 still has the files in use that an update has replaced."""
    root = bundle.installed()
    if not root or not fcitx_running():
        return False
    try:
        lines = Path(f"/proc/{_fcitx_pid()}/maps").read_text().splitlines()
    except OSError:
        return False
    files = [line.split(maxsplit=5)[5] for line in lines if "/typechan/engine" in line]
    return any(f.endswith(" (deleted)") or not Path(f).is_relative_to(root) for f in files)


def restart_fcitx() -> None:
    """Does nothing if it does not run."""
    if not fcitx_running():
        return
    old = _fcitx_pid()
    if fcitx_call("CanRestart") == [True]:
        fcitx_call("Restart")
    elif desktop.kde_wayland() and desktop.kwin_uses_fcitx():
        # KWin gave Fcitx 5 a connection that only KWin can give to a new one.
        with desktop.kwin_without_fcitx():
            # It may already be closing, because KWin stopped it.
            if _runs(old):
                with contextlib.suppress(TypeChanError):
                    fcitx_call("Exit")
            for _ in range(100):
                if not _runs(old):
                    break
                time.sleep(0.1)
    else:
        raise TypeChanError("Fcitx 5 cannot restart itself here. Log out and in to finish")
    _wait_for_fcitx(old)


def _wait_for_fcitx(old: int | None = None) -> None:
    for _ in range(150):
        time.sleep(0.1)
        try:
            # A process that restarts in place keeps its number, but not the old files.
            if fcitx_running() and _ready() and (_fcitx_pid() != old or not runs_old_karukan()):
                return
        except TypeChanError:
            pass  # it is just starting or stopping
    raise TypeChanError("Fcitx 5 did not start. Log out and in, then try again")


def _runs(pid: int) -> bool:
    try:
        # Empty for a process that has ended and waits for its parent to notice.
        return bool(Path(f"/proc/{pid}/cmdline").read_bytes())
    except OSError:
        return False


def _fcitx_pid() -> int:
    (pid,) = _busctl(
        "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
        "GetConnectionUnixProcessID", "s", "org.fcitx.Fcitx5",
    )  # fmt: skip
    return pid


def _ready() -> bool:
    try:
        return bool(_group()[2])
    except TypeChanError:
        return False


def _install_fcitx() -> None:
    """Ask the distribution's package manager, which asks for the password."""
    try:
        release = platform.freedesktop_os_release()
    except OSError:
        release = {}
    ids = {release.get("ID", ""), *release.get("ID_LIKE", "").split()}
    command = next((c for i, c in _PACKAGES.items() if i in ids), None)
    if not command or Path("/run/ostree-booted").exists():
        raise TypeChanError("install Fcitx 5 with your system's package manager, then try again")
    if not shutil.which("pkexec"):
        raise TypeChanError(f"run this in a terminal, then try again: sudo sh -c '{command}'")
    result = subprocess.run(["pkexec", "sh", "-c", command], capture_output=True, text=True)
    if result.returncode in (126, 127):
        raise TypeChanError("Fcitx 5 was not installed, because the password was not given")
    if result.returncode or not shutil.which("fcitx5"):
        lines = (result.stderr or result.stdout).strip().splitlines()
        raise TypeChanError(f"Fcitx 5 could not be installed: {' '.join(lines[-2:])}")


def karukan_installed() -> bool:
    return all(
        any((d / folder / f"{KARUKAN}.conf").is_file() for d in paths.fcitx_data_dirs())
        for folder in ("addon", "inputmethod")
    )


def add_karukan() -> bool:
    """Add karukan after the current group's input methods. False if it was there already.

    Fcitx 5 keeps the profile in memory and writes it on exit and on a timer, so
    an edit to the file would be lost while it runs. Then Fcitx 5 is asked to
    make the change and save it, which is what its own settings window does.
    """
    if not karukan_installed():
        # Fcitx 5 deletes input methods it does not know from the profile.
        raise TypeChanError("karukan is not installed")
    if fcitx_running():
        return _add_running()
    return _add_to_file()


def karukan_enabled() -> bool:
    """Whether karukan is in the current group of input methods."""
    if fcitx_running():
        return KARUKAN in _names(_group()[2])
    return KARUKAN in _parse_profile(_read_profile())[1]


def fcitx_running() -> bool:
    """Raises TypeChanError if Fcitx 5 runs but cannot be asked."""
    try:
        (owned,) = _busctl(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", "s", "org.fcitx.Fcitx5",
        )  # fmt: skip
    except TypeChanError as e:
        if _fcitx_process():
            raise TypeChanError(f"Fcitx 5 is running but cannot be reached: {e}") from e
        return False
    if not owned and _fcitx_process():
        raise TypeChanError(
            "Fcitx 5 is running but is not on this D-Bus session; "
            "run this in the desktop session Fcitx 5 runs in, or quit Fcitx 5 first"
        )
    return owned


def fcitx_call(method: str, *args: str) -> list:
    """Call the running Fcitx 5. args are busctl's: a signature, then the values."""
    return _busctl(
        "org.fcitx.Fcitx5", "/controller", "org.fcitx.Fcitx.Controller1", method, *args
    )


def _busctl(*args: str) -> list:
    # shortcut: needs systemd's busctl; use another D-Bus client to support other inits.
    try:
        result = subprocess.run(
            # Without --auto-start=no, asking would start Fcitx 5.
            ["busctl", "--user", "--json=short", "--auto-start=no", "--timeout=5", "call", "--"]
            + list(args),
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError:
        raise TypeChanError("busctl (part of systemd) was not found") from None
    except subprocess.TimeoutExpired:
        raise TypeChanError("D-Bus did not answer") from None
    if result.returncode:
        raise TypeChanError(result.stderr.strip() or "D-Bus call failed")
    return json.loads(result.stdout)["data"] if result.stdout.strip() else []


def _fcitx_process() -> bool:
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            if comm.read_text() == "fcitx5\n" and comm.stat().st_uid == os.getuid():
                if _runs(int(comm.parent.name)):
                    return True
        except OSError:
            pass  # it has just exited
    return False


def _group() -> tuple[str, str, list[list[str]]]:
    """(group name, keyboard layout, [[input method, its layout], ...])"""
    (name,) = fcitx_call("CurrentInputMethodGroup")
    layout, items = fcitx_call("InputMethodGroupInfo", "s", name)
    return name, layout, items


def _names(items: list[list[str]]) -> list[str]:
    return [name for name, _ in items]


def _add_running() -> bool:
    _check_same_config()
    name, layout, items = _group()
    if KARUKAN in _names(items):
        return False

    def known() -> bool:
        (methods,) = fcitx_call("AvailableInputMethods")
        return any(m[0] == KARUKAN for m in methods)

    if not known():
        # Installed after Fcitx 5 started.
        fcitx_call("Refresh")
        for _ in range(30):
            time.sleep(0.1)
            if known():
                break
        else:
            raise TypeChanError(
                "Fcitx 5 does not find karukan; restart Fcitx 5, then run this again"
            )

    backup_once(paths.fcitx_profile())
    items = [*items, [KARUKAN, ""]]
    values = [value for item in items for value in item]
    # Keeps the group's default input method, see InputMethodManager::setGroup.
    fcitx_call("SetInputMethodGroupInfo", "ssa(ss)", name, layout, str(len(items)), *values)
    if _group() != (name, layout, items):
        raise TypeChanError("Fcitx 5 did not accept the change; add Karukan in its settings")
    return True


def _check_same_config() -> None:
    """The backup would be of the wrong file if Fcitx 5 had other folders than we do."""
    pid = _fcitx_pid()
    try:
        lines = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    except OSError as e:
        raise TypeChanError(f"cannot check which settings Fcitx 5 uses: {e.strerror}") from e
    env = dict(os.fsdecode(line).split("=", 1) for line in lines if b"=" in line)
    config = env.get("XDG_CONFIG_HOME") or f"{env.get('HOME', '')}/.config"
    theirs = Path(env.get("FCITX_CONFIG_HOME") or f"{config}/fcitx5")
    if theirs.resolve() != paths.fcitx_config_dir().resolve():
        raise TypeChanError(
            f"the running Fcitx 5 uses {theirs}, not {paths.fcitx_config_dir()}; "
            "nothing was changed"
        )


def _add_to_file() -> bool:
    text = _read_profile()
    group, methods = _parse_profile(text)
    if KARUKAN in methods:
        return False
    if text and not text.endswith("\n"):
        text += "\n"
    # Fcitx 5 reads sections in any order.
    text += f"\n[{group}/Items/{len(methods)}]\nName={KARUKAN}\nLayout=\n"
    write_config(paths.fcitx_profile(), text)
    return True


def _read_profile() -> str:
    path = paths.fcitx_profile()
    try:
        return path.read_bytes().decode()
    except FileNotFoundError:
        # Writing one here would stop Fcitx 5 from detecting the keyboard layout.
        raise TypeChanError(
            "Fcitx 5 has no input method list yet; start Fcitx 5, then run this again"
        ) from None
    except (OSError, UnicodeDecodeError) as e:
        raise TypeChanError(f"cannot read {path}: {e}") from e


def _parse_profile(text: str) -> tuple[str, list[str]]:
    """The current group's section, such as Groups/0, and its input methods."""
    values: dict[str, str] = {}
    section = ""
    for line in map(str.strip, text.split("\n")):
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        elif "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[f"{section}/{key}"] = value

    groups = {
        name: key.removesuffix("/Name")
        for key, name in values.items()
        if re.fullmatch(r"Groups/\d+/Name", key)
    }
    group = groups.get(values.get("GroupOrder/0", ""), "Groups/0")
    methods = []
    while (key := f"{group}/Items/{len(methods)}/Name") in values:
        methods.append(values[key].strip('"'))
    if not methods:
        raise TypeChanError(f"no input methods found in {paths.fcitx_profile()}")
    return group, methods


def _cmd_setup(args: argparse.Namespace) -> int:
    if args.remove:
        if not bundle.remove():
            print("TypeChan has not installed Karukan.")
            return 1
        print("Karukan was removed. Restart Fcitx 5 to finish.")
        return 0
    set_up()
    print("Karukan is one of your input methods.")
    if desktop.session() and desktop.needs():
        print("Log out and in to finish.")
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser("setup", help="install and set up everything for Japanese input")
    p.add_argument("--remove", action="store_true", help="remove the Karukan that setup installed")
    p.set_defaults(func=_cmd_setup)
