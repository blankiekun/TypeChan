"""The desktop app. Importing this must not need Qt: the command line imports it too."""

import argparse
from pathlib import Path

from typechan import TypeChanError


def register(subparsers) -> None:
    p = subparsers.add_parser("gui", help="open the app")
    p.add_argument("file", nargs="?", type=Path, help="an .ssf skin to import")
    p.set_defaults(func=_cmd_gui)


def _cmd_gui(args: argparse.Namespace) -> int:
    try:
        from typechan.ui.window import main
    except ImportError as e:
        raise TypeChanError(f"the app needs PySide6: {e}") from e
    return main(args.file)
