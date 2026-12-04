# TypeChan

Japanese input for Linux, built on [Fcitx 5](https://github.com/fcitx/fcitx5) and the
[karukan](https://github.com/togatoga/karukan) conversion engine. TypeChan is the app around
them: setup, skins, dictionaries, engine settings and translation. The app is never in the typing
path, so typing keeps working without it.

Early development. [PLAN.md](PLAN.md) has the design and what comes next.

## Install

Download `TypeChan-x86_64.AppImage` from the
[latest release](https://github.com/blankiekun/TypeChan/releases/latest), make it executable and open it. Then press **Set up** on the
Setup page. The file holds everything: the app, karukan, its two models, its dictionary and the
translation addon. Setup

- installs Fcitx 5 with your package manager if it is missing, the only step that asks for a password
- puts karukan into `~/.local/share/typechan` and adds it after your other input methods
- tells the desktop to use Fcitx 5, if it does not yet

It needs a 64-bit Intel or AMD processor with AVX2, and a distribution from 2022 or later with
glibc, systemd and Fcitx 5.0.14 or newer. The translation addon needs Fcitx 5.1.25.
`TypeChan-x86_64.AppImage setup --remove` takes karukan out again.

When a newer release is out, the app says so and **Update** installs it: it downloads the new
AppImage, replaces the old one and opens it, which updates karukan and restarts Fcitx 5. To find
out, the AppImage asks GitHub each time it opens. `TypeChan-x86_64.AppImage update` does the same
in a terminal.

To build the file, run `packaging/build.sh`. It needs Docker.

To release, set the version in `typechan/__init__.py` and `packaging/PKGBUILD`, commit, and push a
tag such as `v0.2.0`. GitHub then builds the AppImage and publishes it.

## Run from source

This runs the app, but without karukan in it.

Needs Python 3.12 or newer. On Arch:

    sudo pacman -S pyside6 python-numpy python-pillow python-pycryptodome python-tomlkit
    python -m typechan gui

Elsewhere, use a virtual environment:

    python -m venv .venv
    .venv/bin/pip install -e '.[test]'
    .venv/bin/typechan gui

Asking Fcitx 5 anything needs `busctl` (systemd) and `dbus-send` (D-Bus).

Everything the app does is also a command. `typechan COMMAND --help` explains each one.

| Command | What it does |
|---|---|
| `setup`, `doctor` | Install and set up everything, and check it |
| `skin` | Install Sogou `.ssf` skins, switch, go back, remove |
| `store` | Install skins from online catalogs you add |
| `dict` | Your own words, with import and export in Mozc's format |
| `engine` | karukan's settings |
| `rewrite` | Choose the AI and hotkey for improving what you wrote |
| `update` | Update the AppImage from GitHub |
| `translate` | Choose the command, hotkey and time limit for translation |
| `gui` | Open the app |

## Packages and addons

On Arch, run `packaging/build.sh` and then `makepkg` in `packaging/`. It builds two packages:

- `typechan`: the same as the AppImage.
- `typechan-ui`, see below.

The addons:

- `addon-translate`, part of the AppImage. Press Ctrl+Alt+J, type English, press Enter, and the
  translation appears as a candidate. Off until you choose a command that translates.
  It also rewrites: press Ctrl+Alt+R while typing, or with text selected, and choose More natural,
  Check grammar, Casual, Polite or Formal, or type a wish such as "make this an email to my boss".
  Each version comes with a short reason. The AI is NanoGPT, with your own key, or any command that
  reads the request and prints the answer. Off until you choose one on the Writing page.
- `addon-ui`, the package `typechan-ui`: an optional addon that plays animated skins. It works with Fcitx 5
  **5.1.25 only** and takes over the candidate window once installed and Fcitx 5 restarts.
  [addon-ui/README.md](addon-ui/README.md) explains how to try it and how to undo it.

The addons need cmake, ninja and a C++20 compiler to build.

## State

Tested automatically, with temporary home folders, a private Fcitx 5 on a virtual X server and
made-up skins:

- every command and every page of the app
- skin import, including files made to do harm
- switching skins in a running Fcitx 5 with both the stock candidate window and `typechan-ui`
- both addons
- the AppImage in containers without a network, with Ubuntu 22.04, Debian 12 and 13, Fedora, Arch and
  openSUSE Tumbleweed: setup, typing a sentence with karukan, removing it
- updating karukan while Fcitx 5 runs under KWin, in a container

**Not tested yet:**

- any of it in daily use on a real desktop, including the candidate window on Wayland
- real Sogou skins
- installing Fcitx 5 through the password prompt, and the desktop settings after a new login
- downloads from a public catalog. There is none yet, so the store starts empty.
- the GitHub workflow that builds the catalog
- the GitHub workflow that builds the AppImage

**Not there yet:**

- Imported `.ssf` skins are always still images. `typechan-ui` plays themes with a GIF background,
  but the importer does not make those.
- Dictionary packs, the accuracy tests and a Japanese interface.
- Voice input is only a row in Setup that points to fcitx5-vinput.

karukan always asks for a vertical candidate list, so a horizontal skin only suits other engines.

## Your files

Before TypeChan first changes a config file, it saves the original under
`~/.local/state/typechan/backups/`, at the file's full path plus `.orig`. Copy it back to undo.

## Tests

    python -m pytest

Tests use a temporary home folder and never touch your settings or the running Fcitx 5. The
preview test needs a Japanese font.

For each addon, `addon-translate` and `addon-ui`:

    cmake -S addon-ui -B addon-ui/build -G Ninja
    cmake --build addon-ui/build
    ctest --test-dir addon-ui/build --output-on-failure

## Licence

GPL-3.0, see [LICENSE](LICENSE). `addon-ui` is LGPL-2.1-or-later, because it is a copy of Fcitx 5's
classic UI.
