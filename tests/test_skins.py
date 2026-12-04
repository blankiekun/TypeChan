import subprocess

import pytest
from test_ssf import V1, make_encrypted, make_zip, skin_files

from typechan import TypeChanError, cli, files, paths, skins


REAL_RELOAD = skins.reload_fcitx


@pytest.fixture(autouse=True)
def reloads(monkeypatch):
    """Counts reloads, and keeps every test away from D-Bus."""
    calls = []
    monkeypatch.setattr(skins, "reload_fcitx", lambda: calls.append(1))
    return calls


@pytest.fixture
def ssf_file(tmp_path):
    path = tmp_path / "skin.ssf"
    path.write_bytes(make_encrypted(skin_files(name="桜 Skin!")))
    return path


def other_ssf(tmp_path):
    path = tmp_path / "other.ssf"
    path.write_bytes(make_zip(skin_files(V1, name="Other")))
    return path


def conf(text=None):
    path = paths.fcitx_classicui_conf()
    if text is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return path.read_text()


def foreign_theme(name):
    theme = paths.fcitx_themes_dir() / name
    theme.mkdir(parents=True)
    (theme / "theme.conf").write_text("[Metadata]\nName=Mine\n")
    return theme


def test_install_and_list(ssf_file, reloads):
    theme_id = skins.install(ssf_file)
    assert theme_id.startswith("桜-skin-")
    theme = paths.fcitx_themes_dir() / theme_id
    assert {p.name for p in theme.iterdir()} == {
        *("theme.conf", "panel.png", "highlight.png", "prev.png", "next.png"),
        *("menu.png", "radio.png", "arrow.png", "typechan.json", "skin.ssf"),
    }
    assert theme.stat().st_mode & 0o055  # not the private mode of temporary folders
    assert skins.list_installed() == [skins.Skin(theme_id, "桜 Skin!", "Someone", "vertical", False)]
    assert not reloads and not paths.fcitx_classicui_conf().exists()


def test_install_again_replaces_it(ssf_file, reloads):
    theme_id = skins.install(ssf_file)
    skins.activate(theme_id)
    assert skins.install(ssf_file, "horizontal") == theme_id
    assert [(s.layout, s.active) for s in skins.list_installed()] == [("horizontal", True)]
    assert "Vertical Candidate List=False\n" in conf()
    assert len(reloads) == 2
    assert [p.name for p in paths.fcitx_themes_dir().iterdir()] == [theme_id]


def test_set_layout(ssf_file):
    theme_id = skins.install(ssf_file)
    skins.activate(theme_id)
    ssf_file.unlink()
    for layout in ("horizontal", "vertical", "horizontal"):
        assert cli.main(["skin", "layout", theme_id, layout]) == 0
        assert [(s.layout, s.active) for s in skins.list_installed()] == [(layout, True)]
    assert "Vertical Candidate List=False\n" in conf()
    (paths.fcitx_themes_dir() / theme_id / "skin.ssf").unlink()
    with pytest.raises(TypeChanError, match="import this skin again"):
        skins.set_layout(theme_id, "vertical")


def test_keep_vertical(reloads):
    skins.keep_vertical()
    assert conf() == "Vertical Candidate List=True\n"
    conf("Vertical Candidate List=False\n")
    skins.keep_vertical()
    assert conf() == "Vertical Candidate List=False\n" and len(reloads) == 1


def test_failed_install_leaves_nothing(tmp_path, ssf_file, monkeypatch):
    bad = tmp_path / "bad.ssf"
    bad.write_bytes(make_zip({"skin.ini": b"x", "../../evil": b"x"}))
    with pytest.raises(TypeChanError, match="unsafe"):
        skins.install(bad)
    bad.write_bytes(make_zip(skin_files() | {"v.png": b"broken"}))
    with pytest.raises(TypeChanError, match="damaged"):
        skins.install(bad)
    with pytest.raises(TypeChanError, match="No such file"):
        skins.install(tmp_path / "missing.ssf")
    assert list(paths.fcitx_themes_dir().iterdir()) == []


def test_failed_replacement_keeps_the_old_skin(ssf_file, monkeypatch):
    theme_id = skins.install(ssf_file)
    rename = skins.Path.rename

    def broken(self, target):
        if self.name == "theme":
            raise OSError("disk trouble")
        return rename(self, target)

    monkeypatch.setattr(skins.Path, "rename", broken)
    with pytest.raises(TypeChanError, match="disk trouble"):
        skins.install(ssf_file, "horizontal")
    assert [s.layout for s in skins.list_installed()] == ["vertical"]


def test_never_touches_other_themes(ssf_file):
    theme = foreign_theme("mine")
    assert skins.list_installed() == []
    with pytest.raises(TypeChanError, match="not installed by TypeChan"):
        skins.remove("mine")

    # The id a skin will get may be taken, even by a link to one of our skins.
    theme_id = skins.install(ssf_file)
    ours = paths.fcitx_themes_dir() / theme_id
    ours.rename(ours.with_name("moved"))
    ours.symlink_to("moved")
    for change in (lambda: skins.install(ssf_file), lambda: skins.remove(theme_id)):
        with pytest.raises(TypeChanError, match="not installed by TypeChan"):
            change()
    assert ours.is_symlink() and (theme / "theme.conf").exists()


@pytest.mark.parametrize("bad", ["", ".", "..", "../x", "/etc", "a\nTheme=x"])
def test_bad_ids(bad):
    for action in (skins.activate, skins.remove):
        with pytest.raises(TypeChanError, match="not a skin id"):
            action(bad)
    with pytest.raises(TypeChanError, match="no skin"):
        skins.activate("missing")
    with pytest.raises(TypeChanError, match="no skin"):
        skins.remove("missing")


def test_activate_and_revert(tmp_path, ssf_file, reloads):
    foreign_theme("My Theme")
    before = '# Font\nFont="Sans 12"\n# Theme\nTheme="My Theme"\nVertical Candidate List=False\n\n[Other]\nTheme=keep\n'
    conf(before)
    a, b = skins.install(ssf_file), skins.install(other_ssf(tmp_path), "horizontal")

    skins.activate(a)
    assert conf() == before.replace('"My Theme"', a).replace("List=False", "List=True")
    assert [s.active for s in skins.list_installed() if s.id == a] == [True]
    skins.activate(a)  # must not count as a change
    skins.activate(b)
    assert skins.revert() == a
    assert skins.revert() == "My Theme"
    assert conf() == before
    assert len(reloads) == 5
    with pytest.raises(TypeChanError, match="no earlier skin"):
        skins.revert()
    assert files.backup_once(paths.fcitx_classicui_conf()).read_text() == before


def test_activate_without_a_config_file(ssf_file):
    theme_id = skins.install(ssf_file)
    skins.activate(theme_id)
    assert sorted(conf().split()) == sorted(
        f"Theme={theme_id} Vertical Candidate List=True".split()
    )
    assert skins.revert() == "default"
    assert conf() == ""


def test_activate_covers_the_dark_theme(ssf_file):
    conf("UseDarkTheme=True\nTheme=default\nDarkTheme=default-dark\n")
    theme_id = skins.install(ssf_file)
    skins.activate(theme_id)
    assert f"\nTheme={theme_id}\nDarkTheme={theme_id}\n" in conf()
    skins.revert()
    assert conf() == "UseDarkTheme=True\nTheme=default\nDarkTheme=default-dark\n"


def test_activate_keeps_bytes_that_are_not_utf8(ssf_file):
    conf("")
    paths.fcitx_classicui_conf().write_bytes(b"Font=\xff\r\nTheme=default")
    skins.activate(skins.install(ssf_file))
    assert b"Font=\xff\r\nTheme=" in paths.fcitx_classicui_conf().read_bytes()


def test_activate_a_system_theme_keeps_the_direction():
    conf("Vertical Candidate List=True\n")
    theme = paths.fcitx_data_dirs()[1] / "themes/sys"
    theme.mkdir(parents=True)
    (theme / "theme.conf").touch()
    skins.activate("sys")
    assert set(conf().split("\n")) == {"Theme=sys", "Vertical Candidate List=True", ""}


def test_remove(tmp_path, ssf_file):
    a, b = skins.install(ssf_file), skins.install(other_ssf(tmp_path))
    skins.activate(a)
    skins.activate(b)
    skins.remove(a)
    assert [s.id for s in skins.list_installed()] == [b]
    # b is in use, and a is gone, so this goes back to what came before both.
    skins.remove(b)
    assert conf() == ""
    assert list(paths.fcitx_themes_dir().iterdir()) == []


def test_remove_a_skin_chosen_outside_typechan(ssf_file):
    theme_id = skins.install(ssf_file)
    conf(f"UseDarkTheme=True\nTheme={theme_id}\nDarkTheme={theme_id}\n")
    skins.remove(theme_id)
    assert conf() == "UseDarkTheme=True\n"


def test_revert_skips_themes_that_are_gone(tmp_path, ssf_file):
    theme = foreign_theme("mine")
    conf("Theme=mine\n")
    skins.activate(skins.install(ssf_file))
    (theme / "theme.conf").unlink()
    with pytest.raises(TypeChanError, match="no earlier skin"):
        skins.revert()


def test_cli(ssf_file, capsys):
    assert cli.main(["skin", "list"]) == 0
    assert capsys.readouterr().out == "No skins installed.\n"
    assert cli.main(["skin", "install", str(ssf_file), "--layout", "horizontal"]) == 0
    theme_id = capsys.readouterr().out.split()[1]
    assert cli.main(["skin", "use", theme_id]) == 0
    capsys.readouterr()
    cli.main(["skin", "list"])
    assert capsys.readouterr().out == f"* {theme_id}  桜 Skin! by Someone (horizontal)\n"
    assert cli.main(["skin", "revert"]) == 0
    assert cli.main(["skin", "remove", theme_id]) == 0
    assert cli.main(["skin", "revert"]) == 1
    assert capsys.readouterr().err == "typechan: there is no earlier skin to go back to\n"


# The real reload_fcitx, with a fake dbus-send


@pytest.mark.parametrize(
    "owner, ui, reloaded",
    [
        ("boolean true", "classicui", ["classicui"]),
        # It reads the same settings, but Fcitx 5 reloads only the addon that is named.
        ("boolean true", "typechan-ui", ["classicui", "typechan-ui"]),
        # Calling Fcitx 5 when it is not running would start it.
        ("boolean false", "classicui", []),
        (OSError(), "classicui", []),
    ],
)
def test_reload(monkeypatch, owner, ui, reloaded):
    calls = []

    def run(command, **_):
        if isinstance(owner, OSError):
            raise owner
        reply = "method return"
        if "org.freedesktop.DBus.NameHasOwner" in command:
            reply = owner
        elif "org.fcitx.Fcitx.Controller1.CurrentUI" in command:
            reply = f'method return\n   string "{ui}"\n'
        elif "org.fcitx.Fcitx.Controller1.ReloadAddonConfig" in command:
            calls.append(command[-1].removeprefix("string:"))
        return subprocess.CompletedProcess(command, 0, reply)

    monkeypatch.setattr(skins.subprocess, "run", run)
    assert REAL_RELOAD() is bool(reloaded)
    assert calls == reloaded
