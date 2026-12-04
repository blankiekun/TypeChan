"""karukan's config.toml. Rules follow karukan-im/core/src/config/settings.rs."""

import argparse
import tomllib
import unicodedata
from typing import NamedTuple

import tomlkit

from typechan import TypeChanError, paths
from typechan.files import write_config


class Setting(NamedTuple):
    section: str
    default: bool | int | str
    help: str
    choices: tuple[str, ...] = ()


# Defaults are from karukan's config/default.toml.
SETTINGS = {
    "live_conversion": Setting("conversion", True, "convert while typing, without pressing Space"),
    "persona": Setting(
        "conversion", "", "topics you write about; karukan uses the last 25 characters"
    ),
    "use_context": Setting("conversion", True, "use the text before the cursor"),
    "context_chars": Setting("conversion", 10, "how many characters before the cursor to use"),
    "punctuation": Setting(
        "symbol", "、。", "what the , and . keys type", ("、。", "，．", "、．", "，。")
    ),
    "strategy": Setting(
        "conversion",
        "adaptive",
        "which model runs: both, switching by speed, or only one",
        ("adaptive", "light", "main"),
    ),
    "model": Setting("conversion", "jinen-v2-small-q8", "main model"),
    "light_model": Setting("conversion", "jinen-v2-xsmall-q8", "fast model"),
}

# name -> a local GGUF path, or a Hugging Face file
DEFAULT_MODELS = {
    f"jinen-{v}-{size}-{q}": {
        "repo": f"togatogah/jinen-{v}-{size}.gguf",
        "filename": f"jinen-{v}-{size}-{quant}.gguf",
    }
    for v, size, q, quant in (
        ("v2", "small", "q8", "Q8_0"),
        ("v2", "xsmall", "q8", "Q8_0"),
        ("v2", "small", "q5", "Q5_K_M"),
        ("v2", "xsmall", "q5", "Q5_K_M"),
        ("v1", "small", "q5", "Q5_K_M"),
        ("v1", "xsmall", "q5", "Q5_K_M"),
    )
}


def load() -> dict:
    """The user's config.toml as plain data, {} if there is none."""
    return _parse(_read())


def get(name: str) -> bool | int | str:
    """The value in effect: the user's, or karukan's default."""
    setting = _setting(name)
    return _section(load(), setting.section).get(name, setting.default)


def get_all() -> dict[str, bool | int | str]:
    data = load()
    return {n: _section(data, s.section).get(n, s.default) for n, s in SETTINGS.items()}


def models() -> dict[str, str | dict]:
    """Every model that can be chosen, the user's own [models] included."""
    return DEFAULT_MODELS | _section(load(), "models")


def dict_path() -> str | None:
    """The system dictionary the user chose instead of the default one."""
    path = _section(load(), "conversion").get("dict_path")
    if path is not None and not isinstance(path, str):
        raise TypeChanError(f"dict_path must be text, not {path!r}")
    return path


def set(name: str, value: bool | int | str) -> None:
    """Change one setting. Comments, order and unknown keys stay as they are."""
    setting = _setting(name)
    _check(name, value, DEFAULT_MODELS | _section(load(), "models"))
    change([(setting.section, name, value)])


def change(values: list[tuple[str, str, object]]) -> None:
    """Write (section, key, value) entries as they are. None removes the key."""
    text = _read()
    expected = _parse(text)
    document = tomlkit.parse(text)
    for section, key, value in values:
        _section(expected, section)
        if value is None:
            if key in expected.get(section, {}):
                del expected[section][key], document[section][key]
            continue
        expected.setdefault(section, {})[key] = value
        if section not in document:
            document[section] = tomlkit.table()
        document[section][key] = value
    if expected == _parse(text):
        return
    result = tomlkit.dumps(document)
    if _parse(result) != expected:
        raise TypeChanError(
            f"cannot change {', '.join(key for _, key, _ in values)} safely in "
            f"{paths.karukan_config_file()}; edit the file by hand"
        )
    write_config(paths.karukan_config_file(), result)


def problems() -> list[str]:
    """Settings karukan would reject. One bad type makes it ignore the whole file."""
    found = []
    data = load()
    known = DEFAULT_MODELS | _section(data, "models")
    for name, setting in SETTINGS.items():
        section = _section(data, setting.section)
        if name in section:
            try:
                _check(name, section[name], known)
            except TypeChanError as e:
                found.append(str(e))
    return found


def _read() -> str:
    path = paths.karukan_config_file()
    try:
        # Not read_text(): it would turn CRLF into LF.
        return path.read_bytes().decode()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as e:
        raise TypeChanError(f"cannot read {path}: {e}") from e


def _parse(text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise TypeChanError(
            f"{paths.karukan_config_file()} is not valid TOML and was left alone: {e}"
        ) from e


def _section(data: dict, name: str) -> dict:
    section = data.get(name, {})
    if not isinstance(section, dict):
        raise TypeChanError(f"{name} must be a table in {paths.karukan_config_file()}")
    return section


def _setting(name: str) -> Setting:
    if name not in SETTINGS:
        raise TypeChanError(f"unknown setting {name!r} (known: {', '.join(SETTINGS)})")
    return SETTINGS[name]


def _check(name: str, value: object, known_models: dict) -> None:
    setting = SETTINGS[name]
    kind = type(setting.default)
    # type(), because True is also an int.
    if type(value) is not kind:
        wanted = {bool: "true or false", int: "a whole number", str: "text"}[kind]
        raise TypeChanError(f"{name} must be {wanted}, not {value!r}")
    if setting.choices and value not in setting.choices:
        raise TypeChanError(f"{name} must be one of {', '.join(setting.choices)}, not {value!r}")
    if kind is int and not 0 <= value < 2**63:
        raise TypeChanError(f"{name} must be 0 or more, not {value}")
    if kind is str and any(unicodedata.category(c) in ("Cc", "Cs") for c in value):
        raise TypeChanError(f"{name} must be a single line of text")
    if name in ("model", "light_model") and value not in known_models:
        raise TypeChanError(f"{name}: no model {value!r} (known: {', '.join(known_models)})")


def _from_text(name: str, text: str) -> bool | int | str:
    kind = type(_setting(name).default)
    if kind is bool:
        values = {"true": True, "on": True, "false": False, "off": False}
        return values.get(text.lower(), text)
    if kind is int:
        try:
            return int(text)
        except ValueError:
            return text
    return text


def _to_text(value: object) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def _cmd_get(args: argparse.Namespace) -> None:
    if args.name:
        print(_to_text(get(args.name)))
    else:
        for name, value in get_all().items():
            print(f"{name} = {_to_text(value)}")


def _cmd_set(args: argparse.Namespace) -> None:
    set(args.name, _from_text(args.name, args.value))
    print(f"{args.name} = {_to_text(get(args.name))}")
    print("Restart Fcitx 5 to apply it.")


def register(subparsers) -> None:
    parser = subparsers.add_parser("engine", help="show or change karukan's settings")
    actions = parser.add_subparsers(metavar="ACTION", required=True)
    width = max(map(len, SETTINGS))
    names = "settings:\n" + "\n".join(
        f"  {n:{width}}  {s.help}" + (f" ({', '.join(s.choices)})" if s.choices else "")
        for n, s in SETTINGS.items()
    )
    raw = argparse.RawDescriptionHelpFormatter
    p = actions.add_parser(
        "get", help="show one setting or all", epilog=names, formatter_class=raw
    )
    p.add_argument("name", nargs="?", metavar="NAME")
    p.set_defaults(func=_cmd_get)
    p = actions.add_parser("set", help="change a setting", epilog=names, formatter_class=raw)
    p.add_argument("name", metavar="NAME")
    p.add_argument("value", metavar="VALUE")
    p.set_defaults(func=_cmd_set)
