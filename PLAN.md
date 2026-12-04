# TypeChan: plan for a full-featured Japanese IME on Linux

Written 2026-12-03. Upstream facts were checked that day. Anything not checked is marked **unverified**.

## The plan in short

Replace Mozc with **karukan**, an existing neural Japanese engine for Fcitx 5 written in Rust. Do not write an engine.
TypeChan is the layer that is missing on Linux: one app that sets everything up and manages skins, dictionaries, voice and AI tools.

| Part | What we use | What we write |
|---|---|---|
| OS integration, candidate window | Fcitx 5 | nothing |
| Kana-kanji conversion | karukan, pinned to a commit | pull requests for the gaps in phase 4 |
| Fallback engine | Mozc, as packaged by the distro | nothing |
| Voice input | fcitx5-vinput, optional package | a setup page |
| Skins | `ssfconv`, vendored and fixed | vertical layout, safe import, store |
| Animated skins | Fcitx 5's classic UI source (LGPL-2.1+) | `typechan-ui`, a renderer addon based on it |
| Dictionaries | `karukan-dict`, public word lists | pack catalog, installer, monthly build |
| Translate as you type | any command the user chooses | one small Fcitx 5 addon |
| Settings | nothing suitable exists for karukan | the TypeChan app |

## Why karukan

| | Mozc | karukan | hazkey | hazkey-community |
|---|---|---|---|---|
| Conversion | statistical | neural + dictionary | statistical + optional neural | same as hazkey |
| Live conversion | no | yes | yes | yes |
| Language | C++ / Bazel | Rust / Cargo | Swift + C++ | Swift + C++ |
| Stars | 3046 | 807 | 259 | 15 |
| Last push | Dec 2026 | Nov 2026 | Mar 2026 | Nov 2026 |
| Licence | BSD and others | MIT or Apache-2.0 | MIT | MIT |
| Arch package | official repo | AUR | AUR | none found |
| Edit clause by clause | yes | open PR #165 | requested (#6) | yes |
| Typo correction | limited | not documented | not documented | yes, off by default |
| Settings GUI | yes | none | yes | yes |

- karukan's `jinen-v2-small` Q8 model scores **80.5% exact match** on AJIMEE-Bench, at 44 ms median and 100 ms p90 on 4 CPU threads (published by its author). It needs no GPU, so it does not compete with games.
- It already uses surrounding text, learns from choices, reads Mozc-format user dictionaries and ships a benchmark tool.
- **Second choice: hazkey-community.** It has more features today, but has one active maintainer, few users and a Swift toolchain. Switch to it if karukan fails the phase 0 test.
- **Mozkey** (Mozc plus neural correction, 1094 stars) is worth watching, but its releases target Windows and macOS.

No source compares any of these with Google Japanese Input on the same test. "Better than Google" is a goal to measure, not a fact to build on.

## Corrections to the pasted notes

| Claim | What I found |
|---|---|
| HazKey is the best base | The original has had no push since March 2026. karukan was not mentioned and fits better. |
| Add a 1B to 3B LLM to re-rank candidates | Dropped. The conversion model already reads the context, at about 110M parameters. A larger model adds delay and VRAM use for an unproven gain. |
| Build voice input on `whisper.cpp` | Already built: fcitx5-vinput (671 stars, active) has local recognition and LLM clean-up. Its registry includes SenseVoice, which covers Japanese. |
| Embed `ssfconv` as is | Unsafe for downloaded skins, and it only maps Sogou's horizontal layout to the candidate window. See phase 2. |
| Rehost the Remix-Design skins | GitHub detects no licence on that repo. Link to it, or ask the authors. |
| Add big word lists as user dictionaries | Harmful in karukan: exact user-dictionary matches rank **above** the model. See phase 3. |

## Architecture

```
 apps ── Fcitx 5 ──┬── karukan addon ── model + dictionaries   (Rust, upstream)
                   ├── mozc addon                              (fallback)
                   ├── vinput addon                            (optional)
                   ├── typechan-translate addon                (C++, ours)
                   └── typechan-ui, or classicui ── theme folder
                                                        ▲
 TypeChan app (Python, PySide6) ────────────────────────┘
   writes: themes, dictionary packs, karukan config.toml, Fcitx 5 config
   reads:  skins/catalog.json, dicts/catalog.json  (GitHub Pages)
```

- **The app is never in the typing path.** If it crashes or is uninstalled, typing still works. There is no TypeChan daemon. The two addons do run inside Fcitx 5, so they stay small and can be switched off.
- **Python for the app**, because `ssfconv` is Python and nothing here is speed-critical. The fast code is in karukan.
- **The app is GPL-3.0**, because it includes `ssfconv`. The engine keeps its own licence.
- **The interface follows [DESIGN.md](DESIGN.md).** Anyone building, reviewing or fixing `typechan/ui/` reads it first. It overrides task prompts on layout, pages, styling and wording, and breaking one of its rules counts as a defect in review.
- **Every app action is also a CLI command** (`typechan skin install x.ssf`), which is how it gets tested.

```
TypeChan/
  typechan/         cli.py  ui/  skins.py  ssf.py  dicts.py  doctor.py
  addon-translate/  C++ Fcitx 5 addon
  addon-ui/         C++ animated skin renderer
  catalog/          skins/  dicts/  build scripts, published by GitHub Pages
  bench/            test sentences and runner
  packaging/        PKGBUILD first, then rpm and deb
  tests/
```

## Phases

Sizes are rough guesses for one person: S is days, M is 1 to 2 weeks, L is 3 weeks or more.

### Phase 0: prove the base (S)

1. Install karukan from the AUR **next to** Mozc. Nothing is removed.
2. Run AJIMEE-Bench on karukan, Mozc and zenz-v3.2. Mozc needs a small runner.
3. Write 200 sentences in your own style: chat, games, anime, programming. AJIMEE-Bench is Wikipedia text and says little about slang.
4. Type with karukan daily for a week. Log crashes, slow moments and each time you switch back to Mozc.
5. Convert about 20 real `.ssf` skins in a sandbox and look at the results. Include at least 5 animated ones, and note how they store frames, timing and layers.

**Continue if:** karukan beats Mozc on both sets, has no crash in a week, and p90 stays under 100 ms, including with a game running.
**Otherwise:** repeat with hazkey-community.

### Phase 1: app and setup (M)

- **Setup page** that installs nothing silently. It detects the distro, shows the exact package command, then adds karukan to the Fcitx 5 profile after a backup.
- **`typechan doctor`** checks: Fcitx 5 running, addon loaded, model downloaded, environment variables right for the desktop, and whether the desktop will honour skins.
- **Engine settings page** for karukan's `config.toml`: live conversion, persona, context, punctuation, model. Unknown keys and comments must survive a save.
- **User dictionary page:** add, edit, import and export words in Mozc TSV format.

**Done when:** a clean Arch KDE machine goes from nothing to typing Japanese using only the app.

### Phase 2: skins and the store (M to L)

**Import, first:**
- Vendor `ssfconv` and fix the file-writing bug: for encrypted skins it joins the filename stored inside the skin to the output path unchecked, so a hostile skin could write to `../../.zshrc`.
- Reject absolute paths, `..`, links, oversized files and oversized images. Convert into a temporary folder, then move it into `~/.local/share/fcitx5/themes/`.
- Replace its `assert False` failures with readable errors.
- Add the vertical layout: `ssfconv` uses Sogou's `Scheme_V1` only for menus, but Japanese candidate lists are usually vertical.
- Drag and drop, `.ssf` file association, live preview, revert to previous skin.

**Store, second:**
- A public repo with GitHub Pages, as your notes describe: `catalog.json` plus one folder per skin.
- Add these fields to each entry: `sha256`, `size`, `license`, `source`, `catalog_version`. The app refuses a file whose hash differs.
- Submissions by pull request. CI converts the skin in a sandbox, renders the preview itself and requires a licence. A human merges.
- **Only original or openly licensed skins.** For Sogou's gallery, the app opens the website in a browser and the user imports the download. No scraping.
- Third-party catalog URLs: HTTPS only, with a warning when adding one. They get the same import checks.

**Limits to state in the app:**
- Skins apply where Fcitx 5's classic UI draws the window. On KDE Wayland, Fcitx 5 has delegated to it since 5.1.3, but KDE's "Input Method Panel" widget has been reported to reset the theme. `doctor` checks for this.
- On GNOME Wayland the Shell extension draws the window, so skins will probably not apply (**unverified**).
- Until phase 2b, animated skins show one still frame. After it, they still do wherever the classic UI is used instead of `typechan-ui`.

**Done when:** 18 of the 20 test skins look right in both layouts, and a set of hostile skins is rejected by tests.

### Phase 2b: animated skin renderer (L)

**Approach:** copy Fcitx 5's classic UI (about 10,700 lines) into a separate addon, `typechan-ui`, and add animation. It already handles Wayland and X11 windows, scaling, text, mouse input and one overlay image per background.

A separate Qt/QML program was the other option. It is a poor fit: on Wayland the window that follows the cursor is created through the input method's own connection, which belongs to the Fcitx 5 process.

1. **Spike (days).** Build the unmodified copy under its own name and get Fcitx 5 to use it on KDE Wayland, including when KDE's panel integration hands over to the classic UI. Then play one GIF background.
2. **Animation.** Today the theme loader reads every image as a still. Load all frames with their timing, and redraw only when the next frame is due.
3. **Layers.** Support several overlays with their own position, order and timing, as far as the phase 0 skins need them.
4. **Theme format.** Keep `theme.conf` valid for the classic UI and put the extra data in a second file beside it, so every skin still works as a still without our addon.
5. **Converter and store.** Export the animation data from `.ssf`, show animated previews, and mark animated skins in the catalog.

**Rules:**
- Drawing must never delay typing. Decode frames off the main thread, and drop frames when busy.
- No timers or redraws while the window is hidden.
- Cap frame rate, frame count and decoded memory, because skins are untrusted files.
- An "animations off" switch, also followed when the desktop asks for reduced motion.
- If the addon fails to load, Fcitx 5 must fall back to the classic UI. Test this.

**Done when:** the animated test skins play correctly on KDE Wayland and X11, key-to-screen delay matches the classic UI, and CPU use is zero while hidden and under 2% of one core while visible.

**If the spike fails:** offer the animation change to Fcitx 5 upstream instead of shipping our own copy. Worth proposing in any case, since it would remove our maintenance cost.

### Phase 3: dictionary packs (M)

- **Engine change first.** karukan ranks: learned words, user dictionary, model, system dictionary. A million-word pack must sit **below** the model, or rare titles will outrank everyday words. Propose an upstream "packs" folder at system-dictionary rank.
- **If upstream declines:** merge chosen packs into a single `dict.bin` on the user's machine. The scores must be on one scale either way.
- **First packs:**

| Pack | Source | Note |
|---|---|---|
| Base vocabulary | SudachiDict | already karukan's system dictionary |
| Wikipedia titles | mozcdic-ut-jawiki | CC BY-SA |
| People and places | mozcdic-ut personal-names, place-names | check each licence |
| Net slang, anime, games | dic-nico-intersection-pixiv | repo says MIT, last push Sept 2024 |
| Programming | our own list | small and hand-checked |

- Skip NEologd at first: the upstream word list has not been pushed since December 2023.
- **Freshness:** a monthly GitHub Actions job rebuilds the packs and publishes them as release files with hashes. The app asks before updating.
- **Quality gate:** the job runs both test sets. A pack that lowers accuracy by more than 0.5 points is not published.
- **Sync:** no code. Document pointing the user dictionary folder at Syncthing or git. Do not sync the learning file, because two machines would overwrite each other.

**Done when:** installing every pack improves the slang test set and does not lower AJIMEE-Bench.

### Phase 4: close the gaps with Mozc and Google (L, upstream)

Send these to karukan as pull requests. Keep a patch only while its PR is open.

1. **Clause editing.** PR #165 is open. Test it and report back rather than rewriting it.
2. **Crash isolation.** karukan runs the model inside the Fcitx 5 process, so a crash there stops all input. Issue #20 reports one. If phase 0 sees any, move the engine into its own process. karukan already has a JSON-RPC server for macOS.
3. **Typo tolerance:** swapped romaji keys, missing `っ`, `ありがとー`. Show corrections as extra candidates, never as the first choice.
4. **Next-word suggestions** after a commit, from the user's own word pairs. Stored locally, with clear and off switches.
5. **Smaller items** with open work: 半角/全角 toggle (#128), numpad (#147), config hot reload (#93).

Mozc features to check in phase 0: reconverting committed text, deleting one learned word, word usage notes.

**Done when:** you have gone two weeks without switching to Mozc.

### Phase 5: voice and translation (M)

- **Voice:** a page that detects fcitx5-vinput, shows the install command and recommends the SenseVoice model. Test its Japanese accuracy on 50 recorded sentences before recommending it.
- **Translate:** a small addon. A hotkey opens an input line, you type English, press Enter, and the Japanese appears as a candidate.
  - The backend is **a command**: text on stdin, translation on stdout. That covers your `local-llm` script, DeepL through `curl` or anything else, with no API keys in TypeChan.
  - It runs without blocking typing, has a timeout and can be cancelled with Esc.
  - Off by default. Never active in password fields. The app says plainly when a chosen command sends text online.
- Nothing starts the Ollama service or keeps a model in VRAM.

**Done when:** translating never delays a keystroke, and cancelling always returns to normal typing.

### Phase 6: release (M)

1. AUR package.
2. Fedora and Debian/Ubuntu packages, each tested in a VM.
3. English and Japanese interface, and a short install guide.

| Desktop | Typing | Skins |
|---|---|---|
| KDE Wayland | main target | yes |
| Sway, Hyprland | supported | expected, **unverified** |
| X11 desktops | supported | yes |
| GNOME Wayland | supported with extension | probably not |
| IBus | not supported; karukan PR #167 is a prototype | no |

## Privacy and safety rules

- Typed text never leaves the machine unless the user sets up an online command or online voice provider.
- No telemetry. Network use is limited to model, skin and pack downloads the user can see.
- Everything downloaded is untrusted: hash-checked, size-limited and path-checked.
- The app backs up any Fcitx 5 or karukan config file before its first change.

## Main risks

| Risk | Response |
|---|---|
| karukan is mostly one person's work | Permissive licence, pinned commit, Mozc stays installed, hazkey-community as plan B |
| Neural conversion can alter or invent text | Keep the kana and dictionary candidates visible; count these errors in phase 0 |
| Model licence is CC BY-SA 4.0 | Download it from the author's page, show credit in the app, do not bundle it |
| Skin copyright | Open licences only in our store, local import for the rest |
| `typechan-ui` drifts from Fcitx 5's classic UI | Keep our changes in few files, merge upstream at each Fcitx 5 release, offer the feature upstream |
| Sogou skins vary more than expected | The 20-skin test in phase 0 sets the scope before we build the store |

## Not doing

- Our own engine, model training or a Mozc fork.
- Sound effects or scripted behaviour in skins.
- LLM re-ranking of candidates.
- A cloud account or sync server.
- Chinese input, Windows or macOS.

## Order and next step

Phase 0, then 1, 2, 2b, 3. Phases 4 and 5 can overlap. The first usable release is the end of phase 2, with still skins; animation follows in 2b and does not hold it up.

**Next:** phase 0, steps 1 and 2. They take about a day and decide whether the rest of this plan stands.

## Sources

- Engines: [karukan](https://github.com/togatoga/karukan), [hazkey](https://github.com/7ka-Hiira/hazkey), [hazkey-community](https://github.com/presire/hazkey-community), [Mozc](https://github.com/google/mozc), [Mozkey](https://github.com/koyasi777/mozkey)
- Accuracy: [jinen-v2-small model card](https://huggingface.co/togatogah/jinen-v2-small.gguf), [AJIMEE-Bench](https://github.com/azooKey/AJIMEE-Bench)
- Voice: [fcitx5-vinput](https://github.com/fcitx5-vinput/fcitx5-vinput), [its model registry](https://github.com/fcitx5-vinput/vinput-registry)
- Skins: [ssfconv](https://github.com/fkxxyz/ssfconv), [Remix-Design skins](https://github.com/Remix-Design/Sogou-Input-Skin), [Sogou gallery](https://pinyin.sogou.com/skins/)
- Dictionaries: [merge-ut-dictionaries](https://github.com/utuhiro78/merge-ut-dictionaries), [SudachiDict](https://github.com/WorksApplications/SudachiDict), [dic-nico-intersection-pixiv](https://github.com/ncaq/dic-nico-intersection-pixiv), [NEologd](https://github.com/neologd/mecab-ipadic-neologd)
- Renderer base: [Fcitx 5 classic UI](https://github.com/fcitx/fcitx5/tree/master/src/ui/classic)
- KDE theming: [Fcitx 5.1.3 notes](https://groups.google.com/g/fcitx/c/rODByjbO1O4), [theme reset report](https://bbs.archlinux.org/viewtopic.php?id=310345)
