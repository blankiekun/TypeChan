import pytest

from typechan import TypeChanError, files, translate
from typechan.cli import main
from typechan.translate import Settings


def test_off_by_default(capsys):
    assert translate.load() == Settings(command=[], timeout=30, hotkeys=["Control+Alt+J"])
    assert main(["translate", "get"]) == 0
    assert "translation is off" in capsys.readouterr().out
    assert not translate.config_file().exists()


def test_set_writes_the_format_the_addon_reads(capsys):
    args = ["--timeout", "5", "/bin/sh", "-c", 'echo "a b"', "--off", "x"]
    assert main(["translate", "set", *args]) == 0
    assert "goes wherever that command sends it" in capsys.readouterr().out
    # addon-translate/test/testtranslate.cpp feeds this format to the addon.
    assert translate.config_file().read_text() == (
        "Timeout=5\n\n"
        '[Command]\n0=/bin/sh\n1=-c\n2="echo \\"a b\\""\n3=--off\n4=x\n\n'
        "[Hotkey]\n0=Control+Alt+J\n\n"
        "[RewriteHotkey]\n0=Control+Alt+R\n"
    )

    assert main(["translate", "set", "--hotkey", "Super+F9"]) == 0
    settings = translate.load()
    assert settings.command == ["/bin/sh", "-c", 'echo "a b"', "--off", "x"]
    assert (settings.timeout, settings.hotkeys) == (5, ["Super+F9"])

    assert main(["translate", "set", "--off"]) == 0
    assert translate.load() == Settings(command=[], timeout=5, hotkeys=["Super+F9"])


def test_double_dash_before_the_command():
    assert main(["translate", "set", "--timeout", "5", "--", "/bin/sh", "--", "x"]) == 0
    assert translate.load().command == ["/bin/sh", "--", "x"]


def test_arguments_survive_a_round_trip():
    command = ["/bin/sh", "", " ", "\\n", '"', '"a"', "a\nb\tc", "#x", "[y]", "a=b", "日本語", "\\"]
    translate.save(Settings(command=command))
    assert translate.load().command == command


def test_keeps_unknown_settings_and_a_backup():
    path = translate.config_file()
    path.parent.mkdir(parents=True)
    original = "# Comment\nTimeout=999\nNew=1\n\n[Command]\n0=old\n1=gone\n\n[Group/Sub]\nKey=\"a b\"\n"
    path.write_text(original)
    assert translate.load().timeout == 30
    translate.save(Settings(command=["/bin/sh"]))
    text = path.read_text()
    assert "New=1\n" in text and '[Group/Sub]\nKey="a b"\n' in text and "gone" not in text
    assert files.backup_once(path).read_text() == original


def test_keeps_a_hotkey_written_by_hand():
    path = translate.config_file()
    path.parent.mkdir(parents=True)
    path.write_text("[Hotkey]\n0=Control+semicolon\n")
    assert main(["translate", "set", "--timeout", "5"]) == 0
    assert translate.load() == Settings(timeout=5, hotkeys=["Control+semicolon"])


def test_stores_the_full_path_of_the_program(tmp_path, monkeypatch):
    program = tmp_path / "my-translator"
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    translate.save(Settings(command=["my-translator", "ja"]))
    assert translate.load().command == [str(program), "ja"]


@pytest.mark.parametrize(
    "settings",
    [
        Settings(command=["/nonexistent/program"]),
        Settings(command=["/bin/sh", "\udcff"]),
        Settings(command=["/bin/sh", "a\0b"]),
        Settings(timeout=0),
        Settings(timeout=121),
        Settings(hotkeys=["a"]),
        Settings(hotkeys=["Ctrl+J"]),
        Settings(hotkeys=["Control+Foo"]),
        Settings(hotkeys=["F13"]),
        Settings(hotkeys=["Control+J\nX=1"]),
    ],
)
def test_rejects_bad_settings(settings):
    with pytest.raises(TypeChanError):
        translate.save(settings)
    assert not translate.config_file().exists()


@pytest.mark.parametrize("args", [[], ["--off", "/bin/sh"]])
def test_set_usage_errors(args):
    assert main(["translate", "set", *args]) == 1
    assert not translate.config_file().exists()


@pytest.mark.parametrize("args", [["translate"], ["translate", "get"], ["translate", "set"]])
def test_help_says_where_the_text_goes(args, capsys):
    with pytest.raises(SystemExit):
        main([*args, "--help"])
    assert "wherever that command sends it" in " ".join(capsys.readouterr().out.split())
