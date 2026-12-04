"""Installs skins as Fcitx 5 themes and chooses which one is used."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from typechan import TypeChanError, files, paths

# Only folders with this file belong to TypeChan. Other themes are never changed.
_MARKER = "typechan.json"
_SOURCE = "skin.ssf"  # the original, for set_layout()
_BUILT_IN = ("default", "default-dark", "plasma")
_MAX_HISTORY = 20


@dataclass
class Skin:
    id: str  # folder name in paths.fcitx_themes_dir()
    name: str
    author: str
    layout: str  # "vertical" or "horizontal"
    active: bool


def install(path: Path, layout: str = "vertical") -> str:
    """Convert an .ssf file into a theme. Returns its theme id.

    Installing the same file again replaces the theme, for example to change its layout.
    """
    from typechan import ssf

    path = Path(path)
    themes = paths.fcitx_themes_dir()
    try:
        with open(path, "rb") as f:
            data = f.read(ssf.MAX_SSF_BYTES + 1)
        themes.mkdir(parents=True, exist_ok=True)
        # Inside the themes folder, so that moving the result is a rename.
        with tempfile.TemporaryDirectory(prefix=".typechan-", dir=themes) as tmp:
            source, theme = Path(tmp, "source"), Path(tmp, "theme")
            ssf.unpack(data, source)
            name, author = ssf.convert(source, layout)
            theme.mkdir()
            for file in ssf.THEME_FILES:
                (source / file).rename(theme / file)
            (theme / _SOURCE).write_bytes(data)
            info = {"name": name, "author": author, "layout": layout}
            (theme / _MARKER).write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")

            # Skin names are not unique, so the content is part of the id.
            theme_id = f"{_slug(name)}-{hashlib.sha256(data).hexdigest()[:8]}"
            target = themes / theme_id
            old = None
            if target.exists(follow_symlinks=False):
                _check_ours(target)
                old = target.rename(Path(tmp, "old"))
            try:
                theme.rename(target)
            except OSError:
                if old:
                    old.rename(target)
                raise
    except OSError as e:
        raise TypeChanError(f"cannot install {path}: {e.strerror or e}") from e
    conf = _read_conf()
    if theme_id in _active(conf):
        _write_conf(conf, _direction(target))
        reload_fcitx()
    return theme_id


def can_set_layout(theme_id: str) -> bool:
    """Not for skins from TypeChan 0.1.0, which did not keep the original."""
    return (paths.fcitx_themes_dir() / theme_id / _SOURCE).is_file()


def set_layout(theme_id: str, layout: str) -> None:
    """Make an installed skin vertical or horizontal."""
    _check_id(theme_id)
    if not can_set_layout(theme_id):
        raise TypeChanError("import this skin again to change its direction")
    _check_ours(paths.fcitx_themes_dir() / theme_id)
    install(paths.fcitx_themes_dir() / theme_id / _SOURCE, layout)


def list_installed() -> list[Skin]:
    """The skins TypeChan installed, sorted by name."""
    active = _active(_read_conf())
    skins = []
    for marker in paths.fcitx_themes_dir().glob(f"*/{_MARKER}"):
        theme = marker.parent
        # Hidden folders are unfinished installs.
        if theme.name.startswith(".") or not _is_ours(theme):
            continue
        info = _read_marker(theme)
        skins.append(Skin(theme.name, info["name"], info["author"], info["layout"], theme.name in active))
    return sorted(skins, key=lambda s: (s.name, s.id))


def activate(theme_id: str) -> None:
    """Use a theme, and remember the current one for revert().

    Skins from TypeChan also set the direction of the candidate list they were made for.
    """
    _check_id(theme_id)
    if not _exists(theme_id):
        raise TypeChanError(f"there is no skin called {theme_id!r}")
    conf = _read_conf()
    new = {"Theme": theme_id}
    if _get(conf, "UseDarkTheme") == "True":
        # Otherwise the skin would disappear whenever the desktop is dark.
        new["DarkTheme"] = theme_id
    theme = paths.fcitx_themes_dir() / theme_id
    if _is_ours(theme):
        new |= _direction(theme)
    old = {key: _get(conf, key) for key in new}
    if old != new:
        _write_history([*_read_history(), old][-_MAX_HISTORY:])
        _write_conf(conf, new)
    reload_fcitx()


def keep_vertical() -> None:
    """Our karukan follows Fcitx 5's setting, whose default is a horizontal list."""
    conf = _read_conf()
    if _get(conf, "Vertical Candidate List") is None:
        _write_conf(conf, {"Vertical Candidate List": "True"})
        reload_fcitx()


def revert() -> str:
    """Go back to the theme used before the last activate(). Returns its theme id."""
    history = _read_history()
    while history:
        old = history.pop()
        if _exists(old["Theme"] or "default"):
            _write_conf(_read_conf(), old)
            _write_history(history)
            reload_fcitx()
            return old["Theme"] or "default"
    raise TypeChanError("there is no earlier skin to go back to")


def remove(theme_id: str) -> None:
    """Delete a skin TypeChan installed. If it is in use, revert to the one before it."""
    _check_id(theme_id)
    theme = paths.fcitx_themes_dir() / theme_id
    if not theme.exists(follow_symlinks=False):
        raise TypeChanError(f"there is no skin called {theme_id!r}")
    _check_ours(theme)

    history = _read_history()
    kept = [old for old in history if theme_id not in (old["Theme"], old.get("DarkTheme"))]
    if kept != history:
        _write_history(kept)
    if theme_id in _active(_read_conf()):
        try:
            revert()
        except TypeChanError:
            pass
        # The user may have picked it in Fcitx 5's own settings, so it can still be in use.
        conf = _read_conf()
        left = {key: None for key in ("Theme", "DarkTheme") if _get(conf, key) == theme_id}
        if left:
            _write_conf(conf, left)
            reload_fcitx()
    try:
        # Moved first, so Fcitx 5 never sees half a theme.
        with tempfile.TemporaryDirectory(prefix=".typechan-", dir=theme.parent) as tmp:
            theme.rename(Path(tmp, "old"))
    except OSError as e:
        raise TypeChanError(f"cannot remove {theme}: {e.strerror or e}") from e


def reload_fcitx() -> bool:
    """Make a running Fcitx 5 read classicui.conf and the theme again.

    Returns False if it is not running or cannot be reached. It then reads them at its next start.
    """
    # Asked first, because calling Fcitx 5 over D-Bus would start it.
    if "boolean true" not in _dbus(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus.NameHasOwner",
        "string:org.fcitx.Fcitx5",
    ):
        return False
    addons = ["classicui"]
    # Only if it is in use, because reloading an addon also loads it.
    if '"typechan-ui"' in _controller("CurrentUI"):
        addons.append("typechan-ui")
    return all([_controller("ReloadAddonConfig", f"string:{addon}") for addon in addons])


def _controller(method: str, *args: str) -> str:
    return _dbus("org.fcitx.Fcitx5", "/controller", f"org.fcitx.Fcitx.Controller1.{method}", *args)


def _dbus(dest: str, path: str, method: str, *args: str) -> str:
    """Call a D-Bus method. Returns the printed reply, or "" if that failed."""
    command = ["dbus-send", "--session", "--print-reply", "--reply-timeout=3000"]
    try:
        result = subprocess.run(
            [*command, f"--dest={dest}", path, method, *args],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


def _slug(name: str) -> str:
    words = re.sub(r"[^\w]+", "-", unicodedata.normalize("NFKC", name)).strip("-_").lower()
    return words[:40].rstrip("-_") or "skin"


def _check_id(theme_id: str) -> None:
    if theme_id in ("", ".", "..") or "/" in theme_id or not theme_id.isprintable():
        raise TypeChanError(f"{theme_id!r} is not a skin id")


def _exists(theme_id: str) -> bool:
    return theme_id in _BUILT_IN or any(
        (folder / "themes" / theme_id / "theme.conf").is_file()
        for folder in paths.fcitx_data_dirs()
    )


def _is_ours(theme: Path) -> bool:
    return not theme.is_symlink() and (theme / _MARKER).is_file()


def _check_ours(theme: Path) -> None:
    if not _is_ours(theme):
        raise TypeChanError(f"{theme} was not installed by TypeChan, so it is left alone")


def _read_marker(theme: Path) -> dict[str, str]:
    info = {"name": theme.name, "author": "", "layout": "vertical"}
    try:
        info |= json.loads((theme / _MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        pass  # A damaged note must not stop the user from using or removing the skin.
    return info


def _direction(theme: Path) -> dict[str, str]:
    return {"Vertical Candidate List": str(_read_marker(theme)["layout"] == "vertical")}


# classicui.conf is edited line by line, so comments and other settings stay as they are.


def _read_conf() -> list[str]:
    path = paths.fcitx_classicui_conf()
    try:
        # Surrogates carry bytes that are not UTF-8 through to _write_conf.
        text = path.read_bytes().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return []
    except OSError as e:
        raise TypeChanError(f"cannot read {path}: {e.strerror or e}") from e
    return text.split("\n")


def _own_lines(conf: list[str]) -> int:
    """How many lines come before the first [group]. Classic UI's settings have none."""
    return next((i for i, line in enumerate(conf) if line.strip().startswith("[")), len(conf))


def _get(conf: list[str], key: str) -> str | None:
    value = None
    for line in conf[: _own_lines(conf)]:
        name, equals, rest = line.strip().partition("=")
        if equals and name == key:
            value = rest
    if value and len(value) > 1 and value[0] == value[-1] == '"':
        value = re.sub(r"\\(.)", r"\1", value[1:-1])
    return value


def _write_conf(conf: list[str], settings: dict[str, str | None]) -> None:
    """Set keys in classicui.conf. None removes a key, which means Fcitx 5's default."""
    for key, value in settings.items():
        end = _own_lines(conf)
        found = [i for i in range(end) if conf[i].strip().startswith(f"{key}=")]
        at = found[0] if found else 0
        lines = [line for i, line in enumerate(conf) if i not in found]
        if value is not None:
            escaped = value.replace("\\", "\\\\").replace('"', '\\"')
            lines.insert(at, f'{key}="{escaped}"' if escaped != value or " " in value else f"{key}={value}")
        conf = lines
    if conf[-1:] != [""]:
        conf = [*conf, ""]
    files.write_config(
        paths.fcitx_classicui_conf(), "\n".join(conf).encode("utf-8", "surrogateescape")
    )


def _active(conf: list[str]) -> set[str]:
    active = {_get(conf, "Theme") or "default"}
    if _get(conf, "UseDarkTheme") == "True":
        active.add(_get(conf, "DarkTheme") or "default-dark")
    return active


def _history_file() -> Path:
    return paths.typechan_state_dir() / "skins.json"


def _read_history() -> list[dict[str, str | None]]:
    """The settings each activate() replaced, newest last."""
    try:
        history = json.loads(_history_file().read_text(encoding="utf-8"))
        return [old for old in history if "Theme" in old]
    except (OSError, ValueError, TypeError):
        return []


def _write_history(history: list[dict[str, str | None]]) -> None:
    files.atomic_write(_history_file(), json.dumps(history, ensure_ascii=False))


def register(subparsers) -> None:
    skin = subparsers.add_parser("skin", help="install and choose skins for the candidate window")
    actions = skin.add_subparsers(metavar="ACTION", required=True)

    p = actions.add_parser("install", help="install a Sogou .ssf skin")
    p.add_argument("file", type=Path)
    p.add_argument(
        "--layout",
        choices=("vertical", "horizontal"),
        default="vertical",
        help="direction of the candidate list (default: vertical)",
    )
    p.set_defaults(func=_cmd_install)

    p = actions.add_parser("list", help="show installed skins")
    p.set_defaults(func=_cmd_list)

    p = actions.add_parser("use", help="switch to a skin")
    p.add_argument("id")
    p.set_defaults(func=_cmd_use)

    p = actions.add_parser("layout", help="change the direction of a skin's candidate list")
    p.add_argument("id")
    p.add_argument("layout", choices=("vertical", "horizontal"))
    p.set_defaults(func=lambda args: set_layout(args.id, args.layout))

    p = actions.add_parser("revert", help="go back to the skin used before")
    p.set_defaults(func=_cmd_revert)

    p = actions.add_parser("remove", help="delete a skin installed by TypeChan")
    p.add_argument("id")
    p.set_defaults(func=_cmd_remove)


def _cmd_install(args: argparse.Namespace) -> None:
    theme_id = install(args.file, args.layout)
    print(f"Installed {theme_id}\nUse it with: typechan skin use {theme_id}")


def _cmd_list(args: argparse.Namespace) -> None:
    skins = list_installed()
    if not skins:
        print("No skins installed.")
    for s in skins:
        by = f" by {s.author}" if s.author else ""
        print(f"{'*' if s.active else ' '} {s.id}  {s.name}{by} ({s.layout})")


def _cmd_use(args: argparse.Namespace) -> None:
    activate(args.id)
    print(f"Now using {args.id}")


def _cmd_revert(args: argparse.Namespace) -> None:
    print(f"Now using {revert()}")


def _cmd_remove(args: argparse.Namespace) -> None:
    remove(args.id)
    print(f"Removed {args.id}")
