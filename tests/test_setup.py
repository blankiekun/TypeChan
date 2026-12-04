import os
import shutil
import subprocess
import time

import pytest

from typechan import TypeChanError, bundle, desktop, engine, paths, setup

PROFILE = """\
[Groups/0]
# Group Name
Name="Other one"
Default Layout=us
DefaultIM=keyboard-us

[Groups/0/Items/0]
Name=keyboard-us
Layout=

[Groups/1]
# Group Name
Name=Default
Default Layout=us
DefaultIM=mozc

[Groups/1/Items/0]
Name=keyboard-us
# Layout=

[Groups/1/Items/1]
Name=mozc
# Layout=

[GroupOrder]
0=Default
1="Other one"

"""


@pytest.fixture
def fcitx_stopped(monkeypatch):
    # The developer's own Fcitx 5 is visible in /proc.
    monkeypatch.setattr(setup, "_fcitx_process", lambda: False)


@pytest.fixture
def karukan():
    for folder, text in {
        "addon": "[Addon]\nName=Karukan\nCategory=InputMethod\nLibrary=karukan\n"
        "Type=SharedLibrary\nOnDemand=True\nConfigurable=True\n",
        "inputmethod": "[InputMethod]\nName=Karukan\nLangCode=ja\nAddon=karukan\n",
    }.items():
        path = paths.fcitx_data_dirs()[1] / folder / "karukan.conf"
        path.parent.mkdir(parents=True)
        path.write_text(text)


def write_profile(text=PROFILE):
    path = paths.fcitx_profile()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def engine_folder(tmp_path, monkeypatch):
    """A small stand-in for the folder that packaging/Dockerfile makes."""

    def make(version="1"):
        root = tmp_path / f"app-{version}/engine"
        files = {
            "VERSION": version,
            "5.0.14/karukan.so": "",
            "5.1.12/karukan.so": "",
            "5.1.25/libtypechantranslate.so": "",
            "share/addon/karukan.conf": "[Addon]\nName=Karukan\nLibrary=karukan\n",
            "share/addon/typechantranslate.conf": "[Addon]\nLibrary=libtypechantranslate\n",
            "share/inputmethod/karukan.conf": "[InputMethod]\nAddon=karukan\n",
            "share/fcitx-karukan.png": "",
            "dict.bin": "",
            "small/model.gguf": "",
            "xsmall/model.gguf": "",
        }
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        monkeypatch.setenv("TYPECHAN_ENGINE", str(root))

    monkeypatch.setattr(bundle, "fcitx_version", lambda: (5, 1, 25))
    monkeypatch.setattr(bundle, "_check_cpu", lambda: None)
    make()
    return make


def library(name):
    path = paths.fcitx_data_dir() / f"addon/{name}.conf"
    return path.read_text().split("Library=")[1].strip() if path.exists() else None


@pytest.mark.parametrize(
    ("version", "folder", "translate"),
    [((5, 0, 14), "5.0.14", False), ((5, 1, 9), "5.0.14", False),
     ((5, 1, 12), "5.1.12", False), ((5, 2), "5.1.12", True)],
)  # fmt: skip
def test_install_fits_fcitx(engine_folder, monkeypatch, version, folder, translate):
    monkeypatch.setattr(bundle, "fcitx_version", lambda: version)
    bundle.install()
    root = paths.data_home() / "typechan/engine-1"
    assert library("karukan") == f"{root}/{folder}/karukan"
    assert bool(library("typechantranslate")) is translate
    assert engine.models()["jinen-v2-small-q8"] == f"{root}/small/model.gguf"
    assert engine.dict_path() == f"{root}/dict.bin"
    assert setup.karukan_installed() and not bundle.outdated()


def test_too_old(engine_folder, monkeypatch):
    monkeypatch.setattr(bundle, "fcitx_version", lambda: (5, 0, 9))
    with pytest.raises(TypeChanError, match="5.0.14"):
        bundle.install()
    assert not paths.fcitx_data_dir().exists()


def test_update_and_remove_keep_what_the_user_chose(engine_folder):
    config = paths.karukan_config_file()
    config.parent.mkdir(parents=True)
    config.write_text('# mine\n[models]\njinen-v2-xsmall-q8 = "/my/model.gguf"\n')
    bundle.install()
    engine_folder("2")
    assert bundle.outdated()
    bundle.install()
    assert [d.name for d in (paths.data_home() / "typechan").iterdir()] == ["engine-2"]
    assert "engine-2" in library("karukan") and "engine-2" in engine.dict_path()
    assert engine.models()["jinen-v2-xsmall-q8"] == "/my/model.gguf"

    assert bundle.remove() and not bundle.remove()
    assert not setup.karukan_installed() and engine.dict_path() is None
    assert engine.load() == {"models": {"jinen-v2-xsmall-q8": "/my/model.gguf"}, "conversion": {}}
    assert config.read_text().startswith("# mine")
    assert not list((paths.data_home() / "typechan").iterdir())


def test_the_users_own_dictionary_is_kept(engine_folder):
    paths.karukan_dict_file().parent.mkdir(parents=True)
    paths.karukan_dict_file().touch()
    bundle.install()
    assert engine.dict_path() is None


def test_setup_leaves_another_karukan_alone(engine_folder, fcitx_stopped, karukan, monkeypatch):
    write_profile()
    monkeypatch.setattr(setup.shutil, "which", lambda name: name)
    monkeypatch.setattr(desktop, "set_up", lambda: None)
    monkeypatch.setattr(setup, "fcitx_running", lambda: True)
    monkeypatch.setattr(setup, "add_karukan", lambda: True)
    setup.set_up()
    assert library("karukan") is None and not bundle.remove()


@pytest.mark.parametrize("stuck", [False, True])
def test_restart_through_kwin(monkeypatch, stuck):
    kwinrc = paths.config_home() / "kwinrc"
    kwinrc.parent.mkdir(parents=True, exist_ok=True)
    kwinrc.write_text("[Wayland]\nInputMethod[$e]=/apps/fcitx5.desktop\n[Other]\nInputMethod=x\n")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    log, state = [], {"pid": 1}

    def call(method):
        log.append(method)
        if method == "Exit":
            state["pid"] = None
        return [False]

    def set_kwin(file):
        log.append(file)
        if file and not state["pid"]:
            state["pid"] = 2

    monkeypatch.setattr(desktop, "_set_kwin", set_kwin)
    monkeypatch.setattr(desktop, "_started_by_kwin", lambda: stuck)
    monkeypatch.setattr(desktop.time, "sleep", lambda _: None)
    monkeypatch.setattr(setup, "_runs", lambda pid: state["pid"] == pid)
    monkeypatch.setattr(setup, "fcitx_call", call)
    monkeypatch.setattr(setup, "fcitx_running", lambda: bool(state["pid"]))
    monkeypatch.setattr(setup, "_fcitx_pid", lambda: state["pid"])
    monkeypatch.setattr(setup, "_ready", lambda: True)
    if stuck:
        with pytest.raises(TypeChanError, match="KDE"):
            setup.restart_fcitx()
        assert state["pid"] == 1  # typing still works
    else:
        setup.restart_fcitx()
    # KDE's setting always comes back.
    assert log == ["CanRestart", "", *([] if stuck else ["Exit"]), "/apps/fcitx5.desktop"]


def test_nothing_to_install(monkeypatch):
    monkeypatch.delenv("TYPECHAN_ENGINE", raising=False)
    monkeypatch.setattr(bundle, "source", lambda: None)
    with pytest.raises(TypeChanError, match="AppImage"):
        bundle.install()


def test_desktop_settings(monkeypatch, isolated_home):
    for name in ("GTK_IM_MODULE", "QT_IM_MODULE", "QT_IM_MODULES", "XMODIFIERS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "XFCE")
    monkeypatch.setattr(desktop.shutil, "which", lambda name: None)
    launcher = isolated_home / "usr/share/applications/org.fcitx.Fcitx5.desktop"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("[Desktop Entry]\n")
    desktop.set_up()
    written = paths.config_home() / "environment.d/90-typechan.conf"
    assert written.read_text() == "QT_IM_MODULE=fcitx\nXMODIFIERS=@im=fcitx\n"
    assert (paths.config_home() / "autostart/org.fcitx.Fcitx5.desktop").exists()
    assert desktop.waits_for_login()


def test_add_to_the_file(fcitx_stopped, karukan):
    path = write_profile()
    assert not setup.karukan_enabled()
    assert setup.add_karukan()
    expected = PROFILE + "\n[Groups/1/Items/2]\nName=karukan\nLayout=\n"
    assert path.read_text() == expected
    assert setup.karukan_enabled()
    assert not setup.add_karukan()
    assert path.read_text() == expected
    backup = paths.typechan_state_dir() / f"backups/{path.relative_to('/')}.orig"
    assert backup.read_text() == PROFILE


def test_missing_or_odd_profile(fcitx_stopped, karukan):
    with pytest.raises(TypeChanError, match="start Fcitx 5"):
        setup.add_karukan()
    assert not paths.fcitx_profile().exists()
    path = write_profile("nonsense")
    with pytest.raises(TypeChanError):
        setup.add_karukan()
    assert path.read_text() == "nonsense"


def test_refuses_when_fcitx_cannot_be_reached(monkeypatch, karukan):
    path = write_profile()
    monkeypatch.setattr(setup, "_fcitx_process", lambda: True)
    with pytest.raises(TypeChanError, match="is running"):
        setup.add_karukan()
    assert path.read_text() == PROFILE


# A private Fcitx 5 on a private D-Bus session, without any display.
@pytest.fixture
def private_fcitx(isolated_home, monkeypatch):
    if not all(map(shutil.which, ("fcitx5", "dbus-daemon", "busctl"))):
        pytest.skip("needs fcitx5, dbus-daemon and busctl")
    for name in ("WAYLAND_DISPLAY", "WAYLAND_SOCKET", "DISPLAY", "FCITX_ADDON_DIRS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_DATA_DIRS", os.environ["XDG_DATA_DIRS"] + ":/usr/share")
    # Abstract, because a path under tmp_path can be too long for a socket.
    address = f"unix:abstract=typechan-test-{os.getpid()}"
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address)
    config = isolated_home / "bus.conf"
    # No service folders, so this bus can start nothing.
    config.write_text(
        f"<busconfig><type>session</type><listen>{address}</listen><policy context='default'>"
        "<allow send_destination='*' eavesdrop='true'/><allow eavesdrop='true'/><allow own='*'/>"
        "</policy></busconfig>"
    )
    bus = ["dbus-daemon", f"--config-file={config}", "--nofork", "--print-address"]
    processes = [subprocess.Popen(bus, stdout=subprocess.PIPE)]
    assert processes[0].stdout.readline()

    def start():
        addons = "--enable=dbus,keyboard"
        processes.append(subprocess.Popen(["fcitx5", "--disable=all", addons]))
        for _ in range(50):
            if processes[-1].poll() is not None:
                break
            try:
                if setup.fcitx_call("CurrentInputMethodGroup"):
                    return processes[-1]
            except TypeChanError:
                time.sleep(0.1)
        pytest.fail("the private Fcitx 5 did not start")

    yield start
    for process in reversed(processes):
        process.terminate()
        process.wait(10)


def installed_addons():
    """Install a second input method, standing in for Mozc."""
    for folder in ("addon", "inputmethod"):
        source = paths.fcitx_data_dirs()[1] / folder / "karukan.conf"
        text = source.read_text().replace("karukan", "other").replace("Karukan", "Other")
        source.with_name("other.conf").write_text(text)


def test_add_while_fcitx_runs(private_fcitx, karukan):
    installed_addons()
    path = write_profile(PROFILE.replace("mozc", "other"))
    # Installed only after Fcitx 5 has started.
    system = paths.fcitx_data_dirs()[1]
    karukan_files = [system / "addon/karukan.conf", system / "inputmethod/karukan.conf"]
    for f in karukan_files:
        f.rename(f.with_suffix(".later"))
    fcitx = private_fcitx()
    for f in karukan_files:
        f.with_suffix(".later").rename(f)

    before = path.read_text()
    assert setup.add_karukan() is True
    assert setup.add_karukan() is False
    assert setup.karukan_enabled()
    backup = paths.typechan_state_dir() / f"backups/{path.relative_to('/')}.orig"
    assert backup.read_text() == before

    fcitx.terminate()
    fcitx.wait(10)
    text = path.read_text()
    group, methods = setup._parse_profile(text)
    assert methods == ["keyboard-us", "other", "karukan"]
    assert f"[{group}]\n" in text
    assert "DefaultIM=other\n" in text
    assert "Name=Other one" in text.replace('"', "")


def test_fcitx_keeps_what_was_added_to_the_file(private_fcitx, karukan, monkeypatch):
    installed_addons()
    path = write_profile(PROFILE.replace("mozc", "other"))
    monkeypatch.setattr(setup, "_fcitx_process", lambda: False)
    setup.add_karukan()
    private_fcitx()
    assert setup.karukan_enabled()
    setup.fcitx_call("Save")
    assert setup._parse_profile(path.read_text())[1] == ["keyboard-us", "other", "karukan"]


def test_refuses_fcitx_with_another_home(private_fcitx, karukan, monkeypatch, tmp_path):
    write_profile()
    private_fcitx()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "elsewhere"))
    with pytest.raises(TypeChanError, match="nothing was changed"):
        setup.add_karukan()
