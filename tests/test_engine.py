import tomllib

import pytest

from typechan import TypeChanError, engine, paths
from typechan.cli import main

CONFIG = """\
# my notes
future_key = 1

[conversion]
strategy = "main"  # only one
persona = "ゲーム"   # games
chunk_chars = 20

[models]
mine = "/models/mine.gguf"
"""


def write(text):
    path = paths.karukan_config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


def test_defaults_without_a_file():
    assert engine.get("live_conversion") is True
    assert engine.get_all()["model"] == "jinen-v2-small-q8"
    assert not paths.karukan_config_file().exists()


def test_set_changes_only_one_value():
    path = write(CONFIG)
    engine.set("persona", "アニメ")
    assert path.read_text() == CONFIG.replace("ゲーム", "アニメ")


def test_set_adds_missing_keys_and_sections():
    path = write(CONFIG)
    engine.set("live_conversion", False)
    engine.set("punctuation", "，．")
    text = path.read_text()
    for line in CONFIG.splitlines():
        assert line in text
    data = tomllib.loads(text)
    assert data["conversion"]["live_conversion"] is False
    assert data["symbol"] == {"punctuation": "，．"}


def test_set_creates_the_file():
    engine.set("context_chars", 20)
    assert tomllib.loads(paths.karukan_config_file().read_text()) == {
        "conversion": {"context_chars": 20}
    }


@pytest.mark.parametrize(
    "text",
    [
        'conversion.persona = "x"\nother = 1\n',
        'conversion = { persona = "x" }\n',
        '[conversion]\r\npersona = "x"\r\n',
        '[learning]\nenabled = true\n[conversion]\npersona = "x"',
    ],
)
def test_other_toml_layouts(text):
    path = write(text)
    expected = tomllib.loads(text)
    engine.set("use_context", False)
    expected["conversion"]["use_context"] = False
    assert tomllib.loads(path.read_bytes().decode()) == expected


@pytest.mark.parametrize("text", ["[conversion\n", "a = 1\na = 2\n", "conversion = 3\n"])
def test_broken_config_is_never_overwritten(text):
    path = write(text)
    with pytest.raises(TypeChanError):
        engine.set("persona", "x")
    assert path.read_text() == text


def test_config_that_is_not_utf8():
    path = paths.karukan_config_file()
    path.parent.mkdir(parents=True)
    path.write_bytes(b"# \xff\n")
    with pytest.raises(TypeChanError):
        engine.set("persona", "x")
    assert path.read_bytes() == b"# \xff\n"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("live_conversion", "yes"),
        ("live_conversion", 1),
        ("context_chars", True),
        ("context_chars", -1),
        ("context_chars", 2**63),
        ("punctuation", "!?"),
        ("strategy", "fast"),
        ("model", "nope"),
        ("persona", "a\nb"),
        ("unknown", 1),
    ],
)
def test_invalid_values(name, value):
    with pytest.raises(TypeChanError):
        engine.set(name, value)
    assert not paths.karukan_config_file().exists()


def test_own_model_can_be_chosen():
    write(CONFIG)
    engine.set("model", "mine")
    assert engine.get("model") == "mine"


def test_problems():
    write('[conversion]\nlive_conversion = "on"\nmodel = "nope"\npersona = "ok"\n')
    assert [p.split()[0] for p in engine.problems()] == ["live_conversion", "model:"]


def test_cli(capsys):
    assert main(["engine", "set", "live_conversion", "off"]) == 0
    assert main(["engine", "set", "context_chars", "many"]) == 1
    capsys.readouterr()
    assert main(["engine", "get", "live_conversion"]) == 0
    assert capsys.readouterr().out == "false\n"
    assert main(["engine", "get"]) == 0
    assert "context_chars = 10\n" in capsys.readouterr().out
