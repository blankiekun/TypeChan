"""What the desktop needs so that apps talk to Fcitx 5.

Rules from WaylandModule::selfDiagnose in Fcitx 5 and from its wiki.
"""

import contextlib
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from typechan import TypeChanError, paths
from typechan.files import atomic_write, backup_once, write_config

KWIN = "KWin"  # in needs(): KDE must be told to use Fcitx 5 as its virtual keyboard
_FCITX = ("fcitx", "fcitx5")
_MODULES = ("GTK_IM_MODULE", "QT_IM_MODULE")


def names() -> list[str]:
    return os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":")


def session() -> str | None:
    value = os.environ.get("XDG_SESSION_TYPE", "")
    return value if value in ("wayland", "x11") else None


def kde_wayland() -> bool:
    return session() == "wayland" and "kde" in names()


def kwin_uses_fcitx() -> bool:
    try:
        text = (paths.config_home() / "kwinrc").read_text(errors="replace")
    except OSError:
        return False
    section = re.search(r"(?ms)^\[Wayland\]\s*$(.*?)(?=^\[|\Z)", text)
    # KDE writes InputMethod[$e]= for a path.
    return bool(section and re.search(r"(?mi)^InputMethod(\[\$\w+\])?=.*fcitx", section[1]))


@contextlib.contextmanager
def kwin_without_fcitx():
    """KWin stops its part of Fcitx 5, and starts Fcitx 5 again afterwards.

    KDE's System Settings does the same when another virtual keyboard is chosen.
    """
    section = re.search(r"(?ms)^\[Wayland\]\s*$(.*?)(?=^\[|\Z)",
                        (paths.config_home() / "kwinrc").read_text())  # fmt: skip
    file = re.search(r"(?mi)^InputMethod(?:\[\$\w+\])?=(.*)$", section[1])[1]
    backup_once(paths.config_home() / "kwinrc")
    try:
        _set_kwin("")
        # KWin ignores a value that has not changed, so it must have seen this one.
        for _ in range(50):
            if not _started_by_kwin():
                break
            time.sleep(0.1)
        else:
            raise TypeChanError("KDE did not let go of Fcitx 5. Log out and in to finish")
        yield
    finally:
        _set_kwin(file)


def _started_by_kwin() -> bool:
    processes = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            # pid (name) state parent ...; the name can hold spaces and brackets.
            pid, rest = stat.read_text().split(" (", 1)
            name, rest = rest.rsplit(") ", 1)
            processes[pid] = name, rest.split()[1], stat.stat().st_uid
        except (OSError, ValueError):
            pass  # it has just exited
    return any(
        name.startswith("fcitx5") and uid == os.getuid()
        and processes.get(parent, ("",))[0].startswith("kwin_wayland")
        for name, parent, uid in processes.values()
    )  # fmt: skip


def needs() -> dict[str, str]:
    """Variables that should have another value, and KWIN."""
    env = os.environ.get
    found = {}
    if env("XMODIFIERS") != "@im=fcitx":
        found["XMODIFIERS"] = "@im=fcitx"
    qt_list = env("QT_IM_MODULES", "")
    if kde_wayland():
        # KWin offers the input method to apps itself. Fcitx 5's own modules work as well.
        unset = [name for name in _MODULES if env(name, "") in ("", "wayland")]
        if "fcitx" in qt_list or "wayland" in qt_list:
            unset = [name for name in unset if name != "QT_IM_MODULE"]
        if unset and not kwin_uses_fcitx():
            found[KWIN] = "fcitx5"
        found |= {n: "fcitx" for n in _MODULES if env(n, "") not in ("", "wayland", *_FCITX)}
        if "wayland" in qt_list or "fcitx" in qt_list:
            found.pop("QT_IM_MODULE", None)
        return found
    if env("QT_IM_MODULE", "") not in _FCITX and "fcitx" not in qt_list:
        found["QT_IM_MODULE"] = "fcitx"
    # Empty is fine: GTK can be set up in its own settings files, or use Wayland.
    if env("GTK_IM_MODULE", "") not in ("", "wayland", *_FCITX):
        found["GTK_IM_MODULE"] = "fcitx"
    return found


def waits_for_login() -> bool:
    """Whether set_up() has written all that is needed, and only a new session is missing."""
    written = _written()
    return all(written.get(k) == v for k, v in needs().items() if k != KWIN) and bool(written)


def set_up() -> None:
    if not session():
        return
    missing = needs()
    if missing.pop(KWIN, None):
        _use_in_kwin()
    if missing:
        values = _written() | missing
        lines = [f"{name}={value}\n" for name, value in sorted(values.items())]
        write_config(_environment_file(), "".join(lines))
        if shutil.which("im-config"):  # Debian and Ubuntu set the variables with this
            backup_once(Path.home() / ".xinputrc")
            _run("im-config", "-n", "fcitx5")
    _autostart()


def start_fcitx() -> None:
    try:
        subprocess.Popen(
            ["fcitx5", "-d"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=dict(os.environ),  # without what the app's window changed for itself
        )
    except OSError as e:
        raise TypeChanError(f"cannot start Fcitx 5: {e}") from e


def _environment_file() -> Path:
    return paths.config_home() / "environment.d/90-typechan.conf"


def _written() -> dict[str, str]:
    try:
        lines = _environment_file().read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    return dict(line.split("=", 1) for line in lines if "=" in line and line[0] != "#")


def _use_in_kwin() -> None:
    folders = [d.parent / "applications" for d in paths.fcitx_data_dirs()]
    for name in ("fcitx5-wayland-launcher.desktop", "org.fcitx.Fcitx5.desktop"):
        for folder in folders:
            file = folder / name
            if file.is_file() and "X-KDE-Wayland-VirtualKeyboard=true" in file.read_text():
                backup_once(paths.config_home() / "kwinrc")
                _set_kwin(str(file))
                return


def _set_kwin(file: str) -> None:
    tool = shutil.which("kwriteconfig6") or shutil.which("kwriteconfig5")
    if not tool:
        raise TypeChanError("choose Fcitx 5 under Virtual Keyboard in KDE's System Settings")
    _run(tool, "--file", "kwinrc", "--group", "Wayland", "--key", "InputMethod", "--notify", file)


def _autostart() -> None:
    name = "org.fcitx.Fcitx5.desktop"
    system = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
    folders = [paths.config_home(), *map(Path, system.split(":"))]
    if kwin_uses_fcitx() or any((d / "autostart" / name).exists() for d in folders):
        return
    for folder in paths.fcitx_data_dirs():
        file = folder.parent / "applications" / name
        if file.is_file():
            atomic_write(paths.config_home() / "autostart" / name, file.read_bytes())
            return


def _run(*command: str) -> None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TypeChanError(f"{Path(command[0]).name} failed: {e}") from e
    if result.returncode:
        raise TypeChanError(f"{Path(command[0]).name} failed: {result.stderr.strip()}")
