"""Settings of the typechantranslate Fcitx 5 addon (addon-translate/)."""

import argparse
import os
import re
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from typechan import TypeChanError, paths
from typechan.files import write_config

PRIVACY = (
    "The text you type there is given to the command you choose, and goes wherever that "
    "command sends it. If the command uses an online service, your text leaves this computer."
)
MIN_TIMEOUT, MAX_TIMEOUT = 1, 120  # as in addon-translate/translate.h

_ESCAPES = {"\\": "\\", '"': '"', "\n": "n", "\f": "f", "\r": "r", "\t": "t", "\v": "v"}
_UNESCAPES = {v: k for k, v in _ESCAPES.items()}
# Fcitx 5 drops a hotkey whose key it does not know. These names it does.
HOTKEY = re.compile(
    r"((Control|Alt|Shift|Super)\+)+"
    r"([A-Za-z0-9]|space|BackSpace|Insert|Delete|Page_Up|Page_Down"
    r"|Return|Tab|Home|End|Left|Right|Up|Down|F([1-9]|1[0-2]))"
    r"|F([1-9]|1[0-2])"
)


@dataclass
class Settings:
    command: list[str] = field(default_factory=list)  # program and arguments; empty means off
    timeout: int = 30  # seconds
    hotkeys: list[str] = field(default_factory=lambda: ["Control+Alt+J"])
    rewrite_command: list[str] = field(default_factory=list)
    rewrite_hotkeys: list[str] = field(default_factory=lambda: ["Control+Alt+R"])


def config_file() -> Path:
    return paths.fcitx_config_dir() / "conf" / "typechantranslate.conf"


def load() -> Settings:
    config = _read()
    settings = Settings(
        command=_list(config, "Command"), rewrite_command=_list(config, "RewriteCommand")
    )
    try:
        timeout = int(config[""]["Timeout"])
        if MIN_TIMEOUT <= timeout <= MAX_TIMEOUT:
            settings.timeout = timeout
    except (KeyError, ValueError):
        pass  # The addon uses its default too.
    settings.hotkeys = _list(config, "Hotkey") or settings.hotkeys
    settings.rewrite_hotkeys = _list(config, "RewriteHotkey") or settings.rewrite_hotkeys
    return settings


def save(settings: Settings) -> None:
    """Check settings and write them. The addon reads the file at each use.

    Only a new hotkey needs a restart of Fcitx 5.
    """
    if not MIN_TIMEOUT <= settings.timeout <= MAX_TIMEOUT:
        raise TypeChanError(f"the timeout must be {MIN_TIMEOUT} to {MAX_TIMEOUT} seconds")
    config = _read()
    written = _list(config, "Hotkey") + _list(config, "RewriteHotkey")
    for key in settings.hotkeys + settings.rewrite_hotkeys:
        # One that was written by hand may use other keys.
        if not HOTKEY.fullmatch(key) and key not in written:
            raise TypeChanError(
                f"bad hotkey {key!r}: use Control, Alt, Shift or Super with a key, "
                "as in Control+Alt+J, or a function key"
            )
    if {k.lower() for k in settings.hotkeys} & {k.lower() for k in settings.rewrite_hotkeys}:
        raise TypeChanError("translating and rewriting need different hotkeys")
    command, rewrite_command = map(_full_path, (settings.command, settings.rewrite_command))

    config[""]["Timeout"] = str(settings.timeout)
    for name, values in (
        ("Command", command),
        ("Hotkey", settings.hotkeys),
        ("RewriteCommand", rewrite_command),
        ("RewriteHotkey", settings.rewrite_hotkeys),
    ):
        config.pop(name, None)
        config[""].pop(name, None)
        if values:
            config[name] = {str(i): value for i, value in enumerate(values)}
    lines = []
    for group, values in config.items():
        if group:
            lines += ["", f"[{group}]"]
        lines += [f"{name}={_escape(value)}" for name, value in values.items()]
    write_config(config_file(), "\n".join(lines) + "\n")


def _full_path(command: list[str]) -> list[str]:
    command = list(command)
    if command:
        program = shutil.which(command[0])
        if not program:
            raise TypeChanError(f"command not found: {command[0]}")
        # Fcitx 5 is started by the desktop, often without ~/.local/bin in PATH.
        command[0] = os.path.abspath(program)
    if any("\0" in arg or not _is_utf8(arg) for arg in command):
        raise TypeChanError("the command must be valid text")
    return command


def _read() -> dict[str, dict[str, str]]:
    """The file as {group: {name: value}}, read the way Fcitx 5 reads it."""
    path = config_file()
    try:
        text = path.read_text("utf-8")
    except FileNotFoundError:
        text = ""
    except (OSError, UnicodeDecodeError) as e:
        raise TypeChanError(f"cannot read {path}: {e}") from e
    config: dict[str, dict[str, str]] = {"": {}}
    group = ""
    for line in text.split("\n"):
        line = line.strip(" \t\r\n\v\f")
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1]
            config.setdefault(group, {})
        elif "=" in line:
            name, value = line.split("=", 1)
            config[group][name] = _unescape(value)
    return config


def _list(config: dict[str, dict[str, str]], group: str) -> list[str]:
    values = config.get(group, {})
    result = []
    while str(len(result)) in values:
        result.append(values[str(len(result))])
    return result


def _escape(value: str) -> str:
    escaped = "".join("\\" + _ESCAPES[c] if c in _ESCAPES else c for c in value)
    return f'"{escaped}"' if escaped != value or " " in value else value


def _unescape(value: str) -> str:
    if len(value) < 2 or value[0] != '"' or value[-1] != '"':
        return value
    return re.sub(r"\\(.)", lambda m: _UNESCAPES.get(m[1], m[1]), value[1:-1])


def _is_utf8(text: str) -> bool:
    try:
        text.encode()
        return True
    except UnicodeEncodeError:
        return False


def _get(args: argparse.Namespace) -> None:
    settings = load()
    print("command:", shlex.join(settings.command) or "none (translation is off)")
    print("timeout:", settings.timeout, "seconds")
    print("hotkey: ", " or ".join(settings.hotkeys))


def _set(args: argparse.Namespace) -> None:
    settings = load()
    if args.command_line[:1] == ["--"]:
        del args.command_line[0]
    if args.off and args.command_line:
        raise TypeChanError("give either --off or a command")
    if not (args.off or args.command_line or args.timeout is not None or args.hotkey):
        raise TypeChanError("nothing to set; see typechan translate set --help")
    if args.off or args.command_line:
        settings.command = args.command_line
    if args.timeout is not None:
        settings.timeout = args.timeout
    if args.hotkey:
        settings.hotkeys = [args.hotkey]
    save(settings)
    _get(args)
    if args.command_line:
        print(PRIVACY)
    if args.hotkey:
        print("Restart Fcitx 5 to use the new hotkey.")


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "translate",
        help="translate as you type, with a command you choose",
        description="Press the hotkey, type English, press Enter, and the translation appears "
        "as a candidate. Needs the typechantranslate addon. " + PRIVACY,
    )
    actions = parser.add_subparsers(metavar="ACTION", required=True)
    get = actions.add_parser("get", help="show the settings", description=PRIVACY)
    get.set_defaults(func=_get)
    set_ = actions.add_parser(
        "set",
        help="choose the command, timeout and hotkey",
        description="The command gets your text on stdin and must print the translation, in "
        "UTF-8, on stdout. It runs without a shell. " + PRIVACY,
        epilog="example: typechan translate set --timeout 60 "
        "local-llm 'Translate to Japanese. Print only the translation.'",
    )
    set_.add_argument("--off", action="store_true", help="remove the command")
    set_.add_argument(
        "--timeout",
        type=int,
        metavar="SECONDS",
        help=f"stop the command after this time ({MIN_TIMEOUT} to {MAX_TIMEOUT})",
    )
    set_.add_argument("--hotkey", metavar="KEY", help="for example Control+Alt+J")
    set_.add_argument(
        "command_line",
        nargs=argparse.REMAINDER,
        metavar="COMMAND ...",
        help="the program and its arguments, after all other options",
    )
    set_.set_defaults(func=_set)
