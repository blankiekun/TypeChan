import argparse
import importlib
import importlib.util
import sys

from typechan import TypeChanError, __version__

# Each has register(subparsers), which adds its command and calls
# set_defaults(func=handler). handler(args) returns an exit code or None.
MODULES = ("skins", "catalog", "doctor", "engine", "userdict", "setup", "translate", "rewrite", "update", "ui")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="typechan", description="Japanese input for Fcitx 5")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    for name in MODULES:
        # Looked up first, so an import error inside a module is never hidden.
        if importlib.util.find_spec(f"typechan.{name}"):
            importlib.import_module(f"typechan.{name}").register(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except TypeChanError as e:
        print("typechan:", " ".join(str(e).split()), file=sys.stderr)
        return 1
