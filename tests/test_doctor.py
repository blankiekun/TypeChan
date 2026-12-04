import pytest

from typechan import TypeChanError, desktop, doctor, engine, paths, setup
from typechan.cli import main


@pytest.fixture(autouse=True)
def kde(monkeypatch):
    """KDE Wayland with Fcitx 5 running. Returns the variables to change."""
    for name in ("GTK_IM_MODULE", "QT_IM_MODULE", "QT_IM_MODULES", "FCITX_ADDON_DIRS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XMODIFIERS", "@im=fcitx")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("KDE_SESSION_VERSION", "6")
    monkeypatch.setattr(setup, "fcitx_running", lambda: True)
    use_ui(monkeypatch, "classicui")


def use_ui(monkeypatch, name):
    monkeypatch.setattr(setup, "fcitx_call", lambda method: {"CurrentUI": [name]}[method])


def result(name):
    return next(r for r in doctor.run() if r.name == name)


def put(path, data=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_fcitx_not_running(monkeypatch):
    monkeypatch.setattr(setup, "fcitx_running", lambda: False)
    assert result("Fcitx 5").status == "fail"
    assert result("Skins").status == "unknown"


def test_unreachable_fcitx_is_unknown(monkeypatch):
    def unreachable():
        raise TypeChanError("no bus")

    monkeypatch.setattr(setup, "fcitx_running", unreachable)
    assert result("Fcitx 5") == ("Fcitx 5", "unknown", "no bus", "")


def test_karukan(monkeypatch):
    assert result("Karukan").status == "fail"
    system, user = paths.fcitx_data_dirs()[1], paths.fcitx_data_dir()
    put(system / "addon/karukan.conf")
    put(system / "inputmethod/karukan.conf")
    monkeypatch.setattr(setup, "karukan_enabled", lambda: False)
    assert result("Karukan").status == "warn"
    monkeypatch.setattr(setup, "karukan_enabled", lambda: True)
    assert result("Karukan").status == "ok"

    put(user / "addon/karukan.conf")
    assert result("Karukan").status == "fail"
    monkeypatch.setenv("FCITX_ADDON_DIRS", f"/nowhere:{user}")
    assert result("Karukan").status == "fail"
    put(user / "karukan.so")
    assert result("Karukan").status == "ok"


def test_settings():
    assert result("Karukan settings").status == "ok"
    put(paths.karukan_config_file(), b"[conversion]\nuse_context = 1\n")
    assert "use_context" in result("Karukan settings").detail
    put(paths.karukan_config_file(), b"[conversion")
    assert result("Karukan settings").status == "fail"
    assert result("Conversion model").status == "unknown"


def download(name):
    source = engine.DEFAULT_MODELS[name]
    folder = paths.huggingface_hub_dir() / f"models--{source['repo'].replace('/', '--')}"
    put(folder / "refs/main", b"abc")
    put(folder / "snapshots/abc/tokenizer.json")
    return put(folder / "snapshots/abc" / source["filename"])


def test_model():
    assert result("Conversion model").status == "warn"
    download("jinen-v2-small-q8")
    assert result("Conversion model").detail == "not downloaded: jinen-v2-xsmall-q8"
    engine.set("strategy", "main")
    assert result("Conversion model").status == "ok"
    engine.set("strategy", "light")
    assert result("Conversion model").status == "warn"


def test_local_model(tmp_path):
    put(
        paths.karukan_config_file(),
        f'[conversion]\nstrategy = "main"\nmodel = "a"\n[models]\na = "{tmp_path}/a.gguf"\n'.encode(),
    )
    assert result("Conversion model").status == "fail"
    put(tmp_path / "a.gguf")
    put(tmp_path / "tokenizer.json")
    assert result("Conversion model").status == "ok"


def test_dictionary(tmp_path):
    assert result("System dictionary").status == "warn"
    put(paths.karukan_dict_file(), b"<html>not found")
    assert result("System dictionary").status == "fail"
    put(paths.karukan_dict_file(), b"KRKN\x01\0\0\0rest")
    assert result("System dictionary").status == "ok"
    put(paths.karukan_config_file(), f'[conversion]\ndict_path = "{tmp_path}/d"\n'.encode())
    assert result("System dictionary").status == "warn"
    put(paths.karukan_config_file(), b'[conversion]\ndict_path = "~/d"\n')
    assert result("System dictionary").status == "fail"


@pytest.mark.parametrize(
    ("env", "kwin", "needs"),
    [
        ({}, True, {}),
        ({}, False, {"KWin"}),
        ({"GTK_IM_MODULE": "fcitx", "QT_IM_MODULE": "fcitx"}, False, {}),
        ({"GTK_IM_MODULE": "fcitx", "QT_IM_MODULE": "fcitx"}, True, {}),
        ({"GTK_IM_MODULE": "fcitx"}, False, {"KWin"}),
        ({"GTK_IM_MODULE": "ibus"}, True, {"GTK_IM_MODULE"}),
        ({"XMODIFIERS": ""}, True, {"XMODIFIERS"}),
        ({"XDG_CURRENT_DESKTOP": "sway"}, False, {"QT_IM_MODULE"}),
        ({"XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "QT_IM_MODULE": "fcitx"}, False, {}),
        (
            {"XDG_SESSION_TYPE": "x11", "QT_IM_MODULE": "fcitx", "GTK_IM_MODULE": "ibus"},
            False,
            {"GTK_IM_MODULE"},
        ),
    ],
)
def test_desktop_settings(monkeypatch, env, kwin, needs):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    if kwin:
        put(
            paths.config_home() / "kwinrc",
            b"[Wayland]\nInputMethod[$e]=/usr/share/applications/fcitx5-wayland-launcher.desktop\n",
        )
    assert set(desktop.needs()) == set(needs)
    assert result("Desktop settings").status == ("warn" if needs else "ok")


def test_environment_outside_a_desktop(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "tty")
    assert result("Desktop settings").status == "unknown"


@pytest.mark.parametrize(
    ("ui", "desktop_name", "session", "generator", "status"),
    [
        ("typechan-ui", "KDE", "wayland", True, "ok"),
        ("classicui", "KDE", "wayland", True, "ok"),
        ("classicui", "GNOME", "wayland", False, "unknown"),
        ("classicui", "GNOME", "x11", False, "ok"),
        ("kimpanel", "KDE", "wayland", True, "fail"),
        ("kimpanel", "KDE", "wayland", False, "ok"),
        ("kimpanel", "KDE", "x11", False, "fail"),
        ("kimpanel", "GNOME", "wayland", False, "fail"),
        ("", "KDE", "wayland", True, "unknown"),
    ],
)
def test_skins(monkeypatch, ui, desktop_name, session, generator, status):
    use_ui(monkeypatch, ui)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", desktop_name)
    monkeypatch.setenv("XDG_SESSION_TYPE", session)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: name if generator else None)
    assert result("Skins").status == status


def test_animated_skins_that_did_not_load(monkeypatch):
    put(paths.fcitx_data_dirs()[1] / "addon/typechan-ui.conf")
    assert result("Skins").status == "warn"
    use_ui(monkeypatch, "typechan-ui")
    assert result("Skins").status == "ok"
    use_ui(monkeypatch, "kimpanel")  # it is not available on GNOME
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    assert "rebuild" not in result("Skins").fix


def test_cli(capsys):
    assert main(["doctor"]) == 1
    assert "fail     Karukan: not installed" in capsys.readouterr().out
