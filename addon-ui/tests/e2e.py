#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 TypeChan contributors
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Runs the addon in a private Fcitx 5 on a private X server and looks at it.

Usage: e2e.py BUILD_DIR. Never touches the desktop it is started from: home
folder, runtime folder, D-Bus session and display are all temporary.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

SKIP = 77
COLORS = [(250, 40, 40), (40, 250, 40), (40, 40, 250)]
YELLOW = (250, 250, 0)
THEME = """[Metadata]
Name=Test
[InputPanel/Background]
Image={image}
[InputPanel/Background/Margin]
Left=10
Right=10
Top=10
Bottom=10
[InputPanel/ContentMargin]
Left=30
Right=30
Top=30
Bottom=30
"""


def make_home(root, build, image="bg.gif", config="", library=None):
    from PIL import Image

    data = root / "home/.local/share/fcitx5"
    theme = data / "themes/test"
    theme.mkdir(parents=True)
    frames = [Image.new("RGB", (80, 60), color) for color in COLORS]
    frames[0].save(theme / "bg.gif", save_all=True, append_images=frames[1:], duration=100, loop=0)
    frames[0].save(theme / "still.png")
    frames[0].save(theme / "still.gif")
    (theme / "theme.conf").write_text(THEME.format(image=image))

    conf = root / "home/.config/fcitx5/conf"
    conf.mkdir(parents=True)
    (conf / "classicui.conf").write_text("Theme=test\n")
    if config:
        (conf / "typechan-ui.conf").write_text(config)

    if library != "":
        (data / "addon").mkdir()
        lines = (build / "typechan-ui.conf").read_text().splitlines()
        library = library or str(build / "libtypechan-ui")
        lines = [f"Library={library}" if x.startswith("Library=") else x for x in lines]
        (data / "addon/typechan-ui.conf").write_text("\n".join(lines) + "\n")


# Without service folders nothing is started on demand, such as a second Fcitx 5.
BUS_CONFIG = """<busconfig>
  <type>session</type>
  <listen>unix:tmpdir=/tmp</listen>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>"""


@contextmanager
def fcitx(root, display, env, panel):
    """Starts Fcitx 5 and yields (process id, D-Bus caller)."""
    from gi.repository import Gio

    (root / "run").mkdir(mode=0o700)
    env = env | {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": str(root / "home"),
        "XDG_RUNTIME_DIR": str(root / "run"),
        "DISPLAY": display,
    }
    (root / "bus.conf").write_text(BUS_CONFIG)
    bus = subprocess.Popen(
        ["dbus-daemon", f"--config-file={root / 'bus.conf'}", "--nofork", "--print-address"],
        stdout=subprocess.PIPE, text=True,
    )
    address = bus.stdout.readline().strip()
    (root / "address").write_text(address)
    log = open(root / "log", "w")
    process = subprocess.Popen(
        ["fcitx5", "--disable=mozc,hazkey,karukan", "--keep"],
        env=env | {"DBUS_SESSION_BUS_ADDRESS": address},
        stdout=log, stderr=log,
    )
    connection = Gio.DBusConnection.new_for_address_sync(
        address,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None,
    )

    if panel:  # Stands in for KDE's Input Method Panel widget.
        Gio.bus_own_name_on_connection(connection, "org.kde.impanel", 0, None, None)

    def call(path, interface, method, args=None):
        for _ in range(100):
            try:
                return connection.call_sync(
                    "org.fcitx.Fcitx5", path, f"org.fcitx.Fcitx.{interface}", method,
                    args, None, 0, 5000, None,
                ).unpack()
            except Exception as error:
                if "ServiceUnknown" not in str(error) and "UnknownObject" not in str(error):
                    raise
                time.sleep(0.1)
        raise RuntimeError("Fcitx 5 did not start: " + (root / "log").read_text())

    try:
        yield process.pid, call
        assert process.poll() is None, "Fcitx 5 crashed"
        process.terminate()
        assert process.wait(10) == 0, "Fcitx 5 did not exit cleanly"
    except BaseException:
        print((root / "log").read_text(), file=sys.stderr)
        raise
    finally:
        process.kill()
        bus.terminate()
        bus.wait()
        log.close()


def open_window(call):
    """Opens the quick phrase prompt, which stays until Escape."""
    from gi.repository import GLib

    args = GLib.Variant("(a(ss))", ([("program", "e2e")],))
    path, _ = call("/org/freedesktop/portal/inputmethod", "InputMethod1", "CreateInputContext", args)

    def key(sym, state=0):
        args = GLib.Variant("(uuubu)", (sym, 0, state, False, 0))
        call(path, "InputContext1", "ProcessKeyEvent", args)

    call(path, "InputContext1", "FocusIn")
    key(0x60, 1 << 6)  # Super+grave
    return lambda: key(0xFF1B)


def grab(display):
    from PIL import ImageGrab

    return ImageGrab.grab(xdisplay=display)


def colors_seen(display, seconds):
    """The colors just inside the window, and how often they changed."""
    seen = []
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        image = grab(display)
        box = image.getbbox()
        seen.append(image.getpixel((box[0] + 15, box[1] + 15)) if box else None)
        time.sleep(0.01)
    return set(seen), sum(a != b for a, b in zip(seen, seen[1:]))


def wakeups(pid):
    total = 0
    for task in Path(f"/proc/{pid}/task").iterdir():
        for line in (task / "status").read_text().splitlines():
            if line.startswith("voluntary_ctxt_switches"):
                total += int(line.split()[1])
    return total


def cpu_ticks(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def current_ui(call):
    return call("/controller", "Controller1", "CurrentUI")[0]


def config_of(call, addon):
    from gi.repository import GLib

    uri = f"fcitx://config/addon/{addon}"
    return call("/controller", "Controller1", "GetConfig", GLib.Variant("(s)", (uri,)))[0]


def use_skin(root, theme_id):
    """What the app does when the user picks a skin."""
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": str(root / "home"),
        "DBUS_SESSION_BUS_ADDRESS": (root / "address").read_text(),
        "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    subprocess.run(
        ["/usr/bin/python3", "-m", "typechan", "skin", "use", theme_id],
        env=env, check=True, stdout=subprocess.DEVNULL,
    )


def main(build, display):
    from gi.repository import GLib
    from PIL import Image

    def scenario(name, env={}, panel=False, **options):
        root = Path(tempfile.mkdtemp(prefix="typechan-ui-"))
        roots.append(root)
        make_home(root, build, **options)
        print("-", name, flush=True)
        return fcitx(root, display, env, panel)

    roots = []
    try:
        with scenario("animated background") as (pid, call):
            assert current_ui(call) == "typechan-ui"
            close = open_window(call)
            time.sleep(1)
            colors, changes = colors_seen(display, 2)
            print("  colors", colors, "changes in 2 s:", changes)
            assert colors == set(COLORS)
            assert 17 <= changes <= 21  # One change every 100 ms.
            before = cpu_ticks(pid)
            time.sleep(3)
            print(f"  CPU while visible: {(cpu_ticks(pid) - before) / os.sysconf('SC_CLK_TCK') / 3:.1%}")
            close()
            time.sleep(1.5)
            assert grab(display).getbbox() is None
            before = wakeups(pid)
            time.sleep(3)
            print("  wakeups in 3 s while hidden:", wakeups(pid) - before)
            assert wakeups(pid) - before <= 2
            open_window(call)  # Plays again after being hidden.
            time.sleep(0.5)
            assert colors_seen(display, 1)[0] == set(COLORS)

            # Both can be loaded at once: the tray icon asks the classic UI for
            # its text icons.
            config_of(call, "classicui")
            assert current_ui(call) == "typechan-ui"
            assert colors_seen(display, 1)[0] == set(COLORS)

            # Switching animations off works at once, and only touches our file.
            assert config_of(call, "typechan-ui")["Animations"] == "True"
            uri = "fcitx://config/addon/typechan-ui"
            value = GLib.Variant("a{sv}", {"Animations": GLib.Variant("s", "False")})
            call("/controller", "Controller1", "SetConfig", GLib.Variant("(sv)", (uri, value)))
            time.sleep(0.5)
            assert len(colors_seen(display, 1)[0]) == 1
            conf = roots[-1] / "home/.config/fcitx5/conf"
            assert "Animations=False" in (conf / "typechan-ui.conf").read_text()
            assert (conf / "classicui.conf").read_text() == "Theme=test\n"

        # Also after the addon's own settings have been saved.
        for config in ("", "Theme=test\nAnimations=True\n"):
            with scenario(f"choosing a skin, own file {config!r}", config=config) as (_, call):
                home = roots[-1] / "home"
                yellow = home / ".local/share/fcitx5/themes/yellow"
                yellow.mkdir()
                Image.new("RGB", (80, 60), YELLOW).save(yellow / "p.png")
                (yellow / "theme.conf").write_text(THEME.format(image="p.png"))
                close = open_window(call)
                time.sleep(1)
                assert colors_seen(display, 1)[0] == set(COLORS)
                close()
                use_skin(roots[-1], "yellow")
                close = open_window(call)
                time.sleep(0.5)
                assert colors_seen(display, 0.5)[0] == {YELLOW}
                close()

                # The other way round: a skin chosen in the addon's settings.
                config_of(call, "classicui")
                uri = "fcitx://config/addon/typechan-ui"
                value = GLib.Variant("a{sv}", {"Theme": GLib.Variant("s", "test")})
                call("/controller", "Controller1", "SetConfig", GLib.Variant("(sv)", (uri, value)))
                conf = home / ".config/fcitx5/conf"
                assert "Theme=test\n" in (conf / "classicui.conf").read_text()
                assert "Animations" not in (conf / "classicui.conf").read_text()
                assert (conf / "typechan-ui.conf").read_text().split() == ["Animations=True"]
                assert config_of(call, "classicui")["Theme"] == "test"
                open_window(call)
                time.sleep(1)
                assert colors_seen(display, 1)[0] == set(COLORS)

        with scenario("KDE panel widget is running", panel=True) as (_, call):
            time.sleep(1)
            assert current_ui(call) == "typechan-ui"
        with scenario("KDE panel widget without typechan-ui", panel=True, library="") as (_, call):
            time.sleep(1)
            assert current_ui(call) == "kimpanel"

        with scenario("animations off", config="Animations=False\n") as (_, call):
            assert current_ui(call) == "typechan-ui"
            open_window(call)
            time.sleep(1)
            assert colors_seen(display, 1)[0] == {COLORS[0]}

        for image in ("still.png", "still.gif", "bg.gif"):
            shots = []
            for library in (None, ""):
                config = "Animations=False\n" if image == "bg.gif" and library is None else ""
                with scenario(
                    f"{image} in {'classicui' if library == '' else 'typechan-ui'}",
                    image=image, library=library, config=config,
                ) as (_, call):
                    assert current_ui(call) == ("classicui" if library == "" else "typechan-ui")
                    open_window(call)
                    time.sleep(1)
                    shots.append(grab(display))
            assert shots[0].getbbox() and shots[0].tobytes() == shots[1].tobytes()

        with scenario("library is missing", library="/nonexistent/libtypechan-ui") as (_, call):
            assert current_ui(call) == "classicui"
            open_window(call)
            time.sleep(1)
            assert colors_seen(display, 0.5)[0] == {COLORS[0]}

        fake = {"LD_PRELOAD": str(build / "libfakeversion.so")}
        with scenario("built for another version", env=fake) as (_, call):
            assert current_ui(call) == "classicui"
    finally:
        for root in roots:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    try:
        import gi  # noqa: F401
        import PIL  # noqa: F401
    except ImportError as error:
        print(error)
        sys.exit(SKIP)
    if not all(map(shutil.which, ("Xvfb", "fcitx5", "dbus-daemon"))):
        print("needs Xvfb, fcitx5 and dbus-daemon")
        sys.exit(SKIP)
    read, write = os.pipe()
    server = subprocess.Popen(
        ["Xvfb", "-displayfd", str(write), "-screen", "0", "800x600x24", "-nolisten", "tcp"],
        pass_fds=[write], stderr=subprocess.DEVNULL,
    )
    os.close(write)
    try:
        number = os.read(read, 16).decode().strip()
        main(Path(sys.argv[1]).resolve(), f":{number}")
    finally:
        server.terminate()
        server.wait()
