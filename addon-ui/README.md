# typechan-ui: animated skins for Fcitx 5

A copy of Fcitx 5's classic UI that plays an animated GIF as the background of the candidate window. Everything else looks and works as before. This is a trial, see phase 2b in `PLAN.md`. `UPSTREAM.md` explains where the code comes from and how Fcitx 5 chooses between UIs.

## What it does

- Plays `[InputPanel/Background] Image=` in a theme's `theme.conf` if the file is an animated GIF. `theme.conf` needs no extra fields, and the stock UI shows the first frame of the same theme.
- Decodes in a second thread, the first time the window is shown. The still image is shown until then.
- Wakes up only when the next frame is due, and not at all while the window is hidden.
- Keeps a GIF as a still image if it is over a limit: 16 MiB file, 300 frames, 1,048,576 pixels per frame, 64 MiB for all decoded frames. The log says so. While decoding, GdkPixbuf needs extra memory on top.
- Shows at most 33 frames per second. Faster GIFs lose frames, not speed.
- **Off switch:** "Play animated skins" in the addon's settings, or `Animations=False` in `~/.config/fcitx5/conf/typechan-ui.conf`. The desktop's reduced motion setting also turns it off, if the desktop portal reports it.

Not there yet: animated overlays and highlights, several layers, formats other than GIF, animated `@2x` images. GIFs always loop.

## Settings

The theme, font and everything else come from `~/.config/fcitx5/conf/classicui.conf`, so a skin chosen in TypeChan counts for both UIs. Only `Animations` is in `typechan-ui.conf`. The addon's own settings page writes both files.

Changes made on the page of the stock "Classic User Interface" addon show only after Fcitx 5 restarts. Use TypeChan or this addon's page instead.

## Build and test

Needs Fcitx 5 **5.1.25 exactly**, plus cmake, ninja, extra-cmake-modules, wayland-protocols, yoga, gdk-pixbuf2, librsvg, pango, cairo and the xcb libraries. The `e2e` test also needs Xvfb, python-gobject and python-pillow, and is skipped without them.

    cd addon-ui
    cmake -B build -G Ninja -DCMAKE_INSTALL_PREFIX="$HOME/.local" -DCMAKE_INSTALL_LIBDIR=lib
    ninja -C build
    ctest --test-dir build --output-on-failure

`e2e` runs a second Fcitx 5 with its own home folder, D-Bus session and X server. It does not touch your desktop.

## Try it on your desktop

Nothing here needs root, and no existing file is changed. Keep a terminal open, so that you can undo it without typing Japanese.

1. Note the current UI, usually `classicui` or `kimpanel`:

       busctl --user call org.fcitx.Fcitx5 /controller org.fcitx.Fcitx.Controller1 CurrentUI

2. Install to `~/.local`:

       cmake --install build

3. Make a test skin and select it:

       python3 - <<'EOF'
       from pathlib import Path
       from PIL import Image, ImageDraw
       theme = Path.home() / ".local/share/fcitx5/themes/typechan-test"
       theme.mkdir(parents=True, exist_ok=True)
       frames = []
       for i in range(20):
           frame = Image.new("RGB", (200, 80), (250, 240, 245))
           x = i * 10
           ImageDraw.Draw(frame).ellipse([x, 2, x + 14, 16], fill=(230, 90, 140))
           frames.append(frame)
       frames[0].save(theme / "bg.gif", save_all=True, append_images=frames[1:], duration=60, loop=0)
       sides = "Left={0}\nRight={0}\nTop={0}\nBottom={0}\n"
       (theme / "theme.conf").write_text(
           "[Metadata]\nName=TypeChan test\n[InputPanel/Background]\nImage=bg.gif\n"
           "[InputPanel/Background/Margin]\n" + sides.format(20)
           + "[InputPanel/ContentMargin]\n" + sides.format(20))
       EOF
       (cd .. && python3 -m typechan skin use typechan-test)

4. Restart Fcitx 5 with "Restart" in its tray menu, or:

       busctl --user call org.fcitx.Fcitx5 /controller org.fcitx.Fcitx.Controller1 Restart

   If typing does not come back on KDE, open System Settings > Virtual Keyboard, choose "None", apply, choose Fcitx 5 again and apply. Logging out and in also works.

5. Run the command from step 1 again. It must say `typechan-ui`.

6. Check these:

   - Type Japanese in a Wayland program, for example Kate. A pink dot moves along the top edge of the candidate window.
   - Do the same in an XWayland program.
   - Type fast for a minute. It must feel the same as before.
   - Close the candidate window and watch `top -p "$(pgrep -x fcitx5)"`. CPU use must be 0.
   - Keep the candidate window open. CPU use should stay under 2 %.
   - Move between screens with different scaling, if you have them.
   - In Fcitx 5 Configuration > Addons > TypeChan Animated Skins, switch "Play animated skins" off and on. It must work without a restart.
   - Add KDE's Input Method Panel widget to a panel, if you want to test that case. Step 1 must still say `typechan-ui`.

7. Test the fallback: rename `~/.local/lib/fcitx5/libtypechan-ui.so`, restart Fcitx 5, and check that typing works and step 1 shows the old UI. Rename it back.

## Undo

    rm ~/.local/share/fcitx5/addon/typechan-ui.conf
    rm ~/.local/lib/fcitx5/libtypechan-ui.so
    rm -f ~/.config/fcitx5/conf/typechan-ui.conf
    (cd .. && python3 -m typechan skin revert)
    rm -r ~/.local/share/fcitx5/themes/typechan-test

Then restart Fcitx 5 as in step 4. The first line alone is enough to switch the addon off.

If Fcitx 5 crashes at start, run the first line and then start it again, on KDE Wayland through System Settings > Virtual Keyboard as in step 4. `coredumpctl info fcitx5` shows where it crashed.
