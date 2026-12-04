"""The AI that rewrites the user's sentences: NanoGPT, or a command of their own."""

import argparse
import getpass
import json
import os
import shlex
import shutil
import sys
import urllib.request
from dataclasses import replace
from pathlib import Path

from typechan import TypeChanError, paths, translate
from typechan.files import atomic_write

URL = "https://api.nano-gpt.com/api/v1"
KEYS_URL = "https://nano-gpt.com/api"
MODEL = "google/gemma-4-31b-it"
THINKING = ("none", "low", "medium", "high")
_THINKING_TIME = 90  # seconds, at least


def load() -> dict[str, str]:
    """NanoGPT's settings: url, key, model and how much it thinks first."""
    defaults = {"url": URL, "key": "", "model": MODEL, "thinking": "none"}
    try:
        data = json.loads(_config_file().read_text("utf-8"))
    except FileNotFoundError:
        return defaults
    except (OSError, ValueError) as e:
        raise TypeChanError(f"cannot read {_config_file()}: {e}") from e
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise TypeChanError(f"{_config_file()} is damaged; delete it and enter the key again")
    return defaults | data


def uses_nanogpt(settings: translate.Settings) -> bool:
    return str(_script()) in settings.rewrite_command


def use_nanogpt(key: str, model: str, thinking: str = "none") -> None:
    key, model = key.strip(), model.strip() or MODEL
    if not key:
        raise TypeChanError(f"enter an API key; you get one at {KEYS_URL}")
    # It goes into an HTTP header.
    if not key.isascii() or not key.isprintable() or " " in key:
        raise TypeChanError("this is not an API key")
    if thinking not in THINKING:
        raise TypeChanError(f"thinking must be one of {', '.join(THINKING)}")
    python = "/usr/bin/python3" if os.access("/usr/bin/python3", os.X_OK) else None
    python = python or shutil.which("python3")
    if not python:
        raise TypeChanError("install Python 3 with your system's package manager first")
    config = load() | {"key": key, "model": model, "thinking": thinking}
    atomic_write(_config_file(), json.dumps(config), mode=0o600)
    # Copied, because an AppImage's own files are gone when the app closes.
    atomic_write(_script(), Path(__file__).with_name("ask.py").read_bytes())
    settings = translate.load()
    settings.rewrite_command = [python, "-I", str(_script()), str(_config_file())]
    if thinking != "none":
        settings.timeout = max(settings.timeout, _THINKING_TIME)
    translate.save(settings)


def use(command: list[str]) -> None:
    """Rewrite with this command, or not at all if it is empty."""
    translate.save(replace(translate.load(), rewrite_command=command))


def models() -> list[str]:
    """The models NanoGPT offers. Needs no key."""
    request = urllib.request.Request(f"{URL}/models", headers={"User-Agent": "TypeChan"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return sorted(m["id"] for m in json.load(response)["data"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise TypeChanError(f"cannot get the list of models: {e}") from e


def _config_file() -> Path:
    return paths.typechan_config_dir() / "ai.json"


def _script() -> Path:
    return paths.data_home() / "typechan/ask.py"


def _get(args: argparse.Namespace) -> None:
    settings = translate.load()
    if uses_nanogpt(settings):
        config = load()
        print(f"service:  NanoGPT, {config['model']}")
        print(f"thinking: {config['thinking']}")
    else:
        print("command: ", shlex.join(settings.rewrite_command) or "none (rewriting is off)")
    print("hotkey:  ", " or ".join(settings.rewrite_hotkeys))


def _set(args: argparse.Namespace) -> None:
    if args.command_line[:1] == ["--"]:
        del args.command_line[0]
    if bool(args.nanogpt) + bool(args.off) + bool(args.command_line) > 1:
        raise TypeChanError("give only one of --nanogpt, --off or a command")
    if args.nanogpt:
        config = load()
        # Not an argument: other programs can see those.
        if sys.stdin.isatty():
            key = getpass.getpass("API key (empty keeps the old one): ")
        else:
            key = sys.stdin.readline()
        use_nanogpt(
            key.strip() or config["key"],
            args.model or config["model"],
            args.thinking or config["thinking"],
        )
    elif args.off or args.command_line:
        use(args.command_line)
    elif not args.hotkey:
        raise TypeChanError("nothing to set; see typechan rewrite set --help")
    if args.hotkey:
        translate.save(replace(translate.load(), rewrite_hotkeys=[args.hotkey]))
        print("Restart Fcitx 5 to use the new hotkey.")
    _get(args)


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "rewrite",
        help="improve what you wrote, with an AI you choose",
        description="Press the hotkey while typing or with text selected, then choose what to do "
        "or type it. Needs the typechantranslate addon. The text goes to the AI you choose.",
    )
    actions = parser.add_subparsers(metavar="ACTION", required=True)
    actions.add_parser("get", help="show the settings").set_defaults(func=_get)
    p = actions.add_parser(
        "set",
        help="choose the AI and hotkey",
        epilog="examples: typechan rewrite set --nanogpt; "
        "typechan rewrite set -- local-llm --think=false",
    )
    p.add_argument("--nanogpt", action="store_true", help=f"use NanoGPT; get a key at {KEYS_URL}")
    p.add_argument("--model", help=f"NanoGPT's model ({MODEL})")
    p.add_argument("--thinking", choices=THINKING, help="think first: better, but slower (none)")
    p.add_argument("--off", action="store_true", help="turn rewriting off")
    p.add_argument("--hotkey", metavar="KEY", help="for example Control+Alt+R")
    p.add_argument(
        "command_line", nargs=argparse.REMAINDER, metavar="COMMAND",
        help="gets the request on stdin and prints the answer",
    )  # fmt: skip
    p.set_defaults(func=_set)
