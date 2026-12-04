# Upstream source and how Fcitx 5 picks its UI

## What was copied

- Source: <https://github.com/fcitx/fcitx5>, tag `5.1.25`, commit `373a3ad4983ac07054d6ce3967a59c356af942ec` (2026-12-01).
- Licence: LGPL-2.1-or-later, text in `LICENSES/`. The two XML files in `input-method-v2/` carry their own MIT licence text.
- `upstream/` keeps the folder layout of the Fcitx 5 repository:

| Folder | Why it is here |
|---|---|
| `src/ui/classic` | The renderer. Left out: `themes/` (the fcitx5 package installs them), `CMakeLists.txt` and `classicui.conf.in.in` (replaced by ours). |
| `src/lib/fcitx-wayland` | Wayland wrappers that Fcitx 5 does not install. Only the eight protocols the renderer uses. |
| `src/lib/fcitx/misc_p.h`, `src/lib/fcitx-utils/{misc_p,endian_p}.h` | Private headers, not installed. |
| `src/frontend/waylandim/waylandim_public.h` | Not installed either. |

Yoga comes from the system package.

## What was changed (2026-12-03)

About 140 added lines in eight files of `src/ui/classic`. Everything else is identical.

| File | Change |
|---|---|
| `classicui.cpp`, `.h` | Own log name, config file, UI name and theme settings address. Shares every setting with `classicui.conf` except the new `Animations` option, which is in `typechan-ui.conf`. Follows reduced motion from the desktop portal. Not available on GNOME. Refuses to start in any other Fcitx 5 version. |
| `theme.cpp`, `.h` | `setInputPanelFrame()` replaces the background image with a frame. |
| `inputwindow.cpp`, `.h` | The timer for the next frame. |
| `waylandinputwindow.h`, `xcbinputwindow.h` | `repaint()` is now an override. |

New code is in `src/`: `animation.*` (decoding, limits, schedule) and `backgroundanimation.*` (worker thread, start and stop).

To see the changes:

    git clone --depth 1 --branch 5.1.25 https://github.com/fcitx/fcitx5
    diff -ru fcitx5/src/ui/classic addon-ui/upstream/src/ui/classic

## Moving to a new Fcitx 5 release

1. In a Fcitx 5 clone, run `git diff OLD NEW -- src/ui/classic src/lib/fcitx-wayland src/lib/fcitx/misc_p.h src/lib/fcitx-utils/misc_p.h src/lib/fcitx-utils/endian_p.h src/frontend/waylandim/waylandim_public.h` and apply it in `upstream/` with `patch -p1`. Hunks for files we left out can be skipped.
2. Change the version in `find_package(Fcitx5Core ... EXACT)` and in this file.
3. Build and run `ctest`.

This is needed for **every** Fcitx 5 release, even without changes in these folders. The addon uses C++ objects that belong to other addons, for example `waylandui.cpp:34` casts a pointer to the `wayland` addon's `Display` class, and nothing checks that both sides agree on the memory layout.

## How Fcitx 5 picks a UI

Paths and lines refer to Fcitx 5 5.1.25.

1. `Instance::initialize()` calls `UserInterfaceManager::load()` with the name given by `fcitx5 -u NAME`, normally empty (`src/lib/fcitx/instance.cpp:1409`, `1504`, `1519`).
2. With a name that loads, only that UI is used. Otherwise all enabled UI addons are sorted by `UIPriority`, highest first (`src/lib/fcitx/userinterfacemanager.cpp:181-214`).
3. `updateAvailability()` goes through the list, loads each addon and takes the first that loads, says `available()` and fits the keyboard mode (`userinterfacemanager.cpp:312-346`, `67-78`). It runs again when a UI reports a change.

| Addon | UIPriority | Available |
|---|---|---|
| `typechan-ui` | 60 | always, except on GNOME |
| `kimpanel` | 50 | while something owns the D-Bus name `org.kde.impanel`, such as KDE's Input Method Panel widget (`src/ui/kimpanel/kimpanel.cpp:135-141`, `610-615`) |
| `classicui` | 0, the default | always |

So `typechan-ui` takes over as soon as it is installed. No Fcitx 5 setting has to change, and removing it restores the old state.

## The hand-over from kimpanel

When `kimpanel` is the UI on KDE and the text field is on Wayland or XWayland, it does not draw the candidate list. It passes the update to the addon **named** `classicui` (`kimpanel.cpp:295-305`). The name is fixed in the code (`FCITX_ADDON_DEPENDENCY_LOADER(classicui, ...)`, macro in `src/lib/fcitx/addoninstance.h:243`).

- An addon with another name never gets this hand-over.
- The alternative is to shadow the name: a `classicui.conf` in the user's `fcitx5/addon` folder that points to our library. Then there is no fallback, because the stock library is no longer known to Fcitx 5.
- We avoid both with the higher priority. `kimpanel` is then never the active UI.

**Skins under kimpanel:** while `kimpanel` is active and `fcitx5-plasma-theme-generator` is installed (Arch ships it in `fcitx5-configtool`), the classic UI ignores the chosen theme and always uses the generated `plasma` theme (`src/ui/classic/classicui.cpp:186-214`). This fits the "KDE resets my theme" reports. It also affects still skins with the stock UI. `typechan-ui` is not affected.

**What is lost** by replacing `kimpanel` on KDE:

- The Input Method Panel widget gets no data. The normal Fcitx 5 tray icon appears instead.
- Programs that use Fcitx 5's D-Bus frontend, run on Wayland and cannot draw the list themselves. `kimpanel` gets a position for them, the classic UI and our copy draw an X11 window in the wrong place (`classicui.cpp:438-453`). The GTK and Qt modules of Fcitx 5 draw the list themselves, so this should be rare.

**GNOME:** only the Shell extension can place the window there, through `kimpanel`. `typechan-ui` reports itself as not available, so nothing changes on GNOME.

## When our addon fails

| Failure | Result | Tested |
|---|---|---|
| Library missing, or it does not load | The loader returns null, the addon is marked as failed (`src/lib/fcitx/sharedlibraryloader.cpp:68-138`, `addonmanager.cpp:191-210`) and the next UI is used | yes |
| Fcitx 5 was updated and the addon was not rebuilt | Our factory throws, the loader catches it (`sharedlibraryloader.cpp:129-137`), next UI | yes |
| The constructor throws | The same | no |
| It crashes while running | **Fcitx 5 crashes as a whole.** There is no fallback, and it would pick the addon again after a restart | - |

The last row is the main risk of this approach. The classic UI has the same property, but our copy has far fewer users.

The stock classic UI can be loaded at the same time, because the tray icon calls it by name for text icons (`src/modules/notificationitem/notificationitem.cpp:135`, `189`). That works.

## Result of the trial

Nothing blocks the approach. Open points:

- A rebuild for every Fcitx 5 release. On Arch the animation stops after each Fcitx 5 update until the addon is rebuilt, but typing and still skins keep working.
- GdkPixbuf marked its whole animation API as deprecated in 2.44 without a replacement. It still works. libglycin would be the next step.
