# TypeChan interface rules

Binding for everything under `typechan/ui/`. Where a task description disagrees with this file, this file wins.

## Idea

Skins are the only decoration. The app is plain and native, so the skins supply the colour.
It should feel like a well-made KDE utility, not a website.

## Window

- 960 × 640 by default, usable at 720 × 480.
- Left sidebar, text only, about 160 px: **Skins, Dictionary, Engine, Writing, Setup**. Opens on Skins.
- The sidebar already names the page. No page titles, no headers, no banners, no welcome screen.
- The store is not a page. Skins has two tabs: **Installed** and **Store**.
- Voice is one row in Setup.

## Look

- System palette, system font, system accent, light and dark. No hard-coded colours outside skin previews.
- One spacing unit of 8 px. 16 px page margin. Group with space first, then a single hairline. No group boxes, no cards, no nested frames, no shadows, no gradients.
- Density follows the content: the skin grid is roomy, the dictionary table is tight with compact rows.
- Two text sizes at most. Weight or the palette's secondary text colour separates the rest.
- Left-align forms, with fields at a sensible width. A hotkey field does not stretch across the window.
- Icons only where they replace text, such as a toolbar's add and remove, each with a tooltip and an accessible name. No icons beside labels, in the sidebar or on text buttons. No emoji.

## Pages

**Skins, Installed.** A grid of large previews, as the page itself and not inside a box. The name sits under each preview, nothing else. The active skin has an accent outline and a check mark. Double-click or Enter uses a skin. Remove is in the context menu and on the Delete key. A small bar holds **Import…**, the Vertical / Horizontal choice and **Revert**. A file can be dropped anywhere in the window; show the drop target only while dragging.

**Skins, Store.** The same grid, with author in secondary text and an **Install** button on the selected or hovered skin. Licence, size and source appear in a details popover. Sources are managed in a dialog from the bar.

**Previews** are the most important drawing in the app. Render the real background with its stretch margins, the skin's own text colours and correct spacing, sharp on high-DPI screens. Sample: reading `きょう`, candidates `今日` `京` `教` `強`. Never stretch or crop a skin to fill a tile; centre it. "Approximate" belongs in the tooltip.

**Dictionary.** A search field and a full-height table: Reading, Word, Type, Comment. Edit in place. Add and remove buttons, with Import and Export in a menu. No dialog for adding a word.

**Engine.** One short form. Only the settings people change. Everything else is under a collapsed **Advanced**.

**Writing.** Two short forms, Rewrite and Translate, and their time limit. Show only the fields the chosen service needs. One line says where the text is sent.

**Setup.** Show problems only: what is wrong, and the command or button that fixes it. If all is well, the page says "Everything works" and nothing more. Passed checks are behind **Show all checks**.

## Words

- Labels are 1 to 3 words. Buttons are verbs. Sentence case.
- No subtitles or descriptions under labels. If a label needs explaining, choose a better label.
- Help text only for a constraint, a privacy consequence or a destructive action. One sentence at most.
- Anything longer goes in a tooltip.
- Empty states are 2 to 4 words plus one button: "No skins yet" and **Import…**.
- Errors say what failed and what to do, in one or two short sentences. No "Oops", no "Please", no exclamation marks.
- No success pop-ups. The changed state is the confirmation.
- No technical names where a plain one exists: "Convert while typing", not `live_conversion`.
- Banned: seamless, effortless, powerful, elevate, unlock, streamline, enhance, smart, magic, "manage your".

## Behaviour

- Settings apply when changed. No Save or Apply buttons, except for text being typed, which applies on Enter or when the field loses focus.
- Confirm only what cannot be undone.
- Show progress on the control that started it. No full-window spinners.
- Motion only when it explains a change, and never when the desktop has animations turned off.
- Everything works by keyboard, with visible focus, a logical tab order and accessible names.

## Before calling a screen done

1. Take screenshots in light and dark, at 960 × 640 and 720 × 480, with no data and with realistic data.
2. Look at each one and delete every word, line, icon and frame whose absence would not confuse anyone.
3. Count the sentences on the page. More than one needs a reason from the rules above.
