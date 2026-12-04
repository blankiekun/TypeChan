"""The user dictionary: one Mozc TSV file in karukan's user_dicts folder.

Rules follow build_from_mozc_tsv in karukan-engine/src/dict.rs.
"""

import argparse
import codecs
import os
import unicodedata
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from typechan import TypeChanError, paths
from typechan.files import atomic_write, backup_once, write_config

# karukan ignores the part of speech, but Mozc needs one to import the file.
DEFAULT_POS = "名詞"

_HEADER = "# Written by TypeChan. Reading, word, part of speech, comment.\n"
# karukan looks words up by hiragana, and only its JSON dictionaries are converted for it.
_TO_HIRAGANA = {c: c - 0x60 for c in range(ord("ァ"), ord("ヶ") + 1)}


class Word(NamedTuple):
    reading: str
    word: str
    pos: str = DEFAULT_POS
    comment: str = ""


def dict_file() -> Path:
    return paths.karukan_user_dicts_dir() / "typechan.tsv"


def load() -> list[Word]:
    """The words, in file order. For one reading, earlier words are offered first."""
    path = dict_file()
    words, bad = _parse(_read(path) if path.exists() else "")
    if bad:
        # Going on would drop the line at the next save.
        raise TypeChanError(f"{path}, line {bad[0][0]}: {bad[0][1]}; fix it by hand")
    return words


def add(reading: str, word: str, pos: str = DEFAULT_POS, comment: str = "") -> Word:
    new = _clean(Word(reading, word, pos, comment))
    words = load()
    if _find(words, new) is not None:
        raise TypeChanError(f"{new.reading} → {new.word} is already in the dictionary")
    _save([*words, new])
    return new


def edit(reading: str, word: str, new: Word) -> Word:
    """Replace the entry (reading, word), keeping its place."""
    new = _clean(new)
    words = load()
    index = _index(words, reading, word)
    if _find(words, new) not in (None, index):
        raise TypeChanError(f"{new.reading} → {new.word} is already in the dictionary")
    words[index] = new
    _save(words)
    return new


def remove(entries: Iterable[tuple[str, str]]) -> None:
    """Remove each (reading, word), or nothing if one of them is not there."""
    left = Counter(_clean(Word(*entry))[:2] for entry in entries)
    kept = []
    for w in load():
        if left[w[:2]]:
            left[w[:2]] -= 1
        else:
            kept.append(w)
    for reading, word in left.elements():
        raise TypeChanError(f"{reading} → {word} is not in the dictionary")
    _save(kept)


def import_file(path: Path) -> tuple[int, int, list[tuple[int, str]]]:
    """Add the words of a Mozc or Google export.

    Returns (added, already there, [(line number, why it was skipped)]).
    """
    new, bad = _parse(_read(path))
    words = load()
    have = {w[:2] for w in words}
    present = len(words)
    for w in new:
        if w[:2] not in have:
            have.add(w[:2])
            words.append(w)
    added = len(words) - present
    if added:
        _save(words)
    return added, len(new) - added, bad


def export_file(path: Path, overwrite: bool = False) -> int:
    """Write the words for Mozc or Google. Returns how many."""
    words = load()
    if not overwrite and os.path.lexists(path):
        raise TypeChanError(f"{path} already exists")
    atomic_write(path, _format(words))
    return len(words)


def _read(path: Path) -> str:
    try:
        data = path.read_bytes()
        utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        return data.decode("utf-16" if utf16 else "utf-8-sig")
    except OSError as e:
        raise TypeChanError(f"cannot read {path}: {e.strerror}") from e
    except UnicodeDecodeError as e:
        raise TypeChanError(f"{path} is not a UTF-8 or UTF-16 text file") from e


def _parse(text: str) -> tuple[list[Word], list[tuple[int, str]]]:
    words, bad = [], []
    # Not splitlines(): karukan ends lines only at \n.
    for number, line in enumerate(text.split("\n"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        columns = line.split("\t")
        try:
            if not 2 <= len(columns) <= 4:
                raise TypeChanError("expected 2 to 4 columns separated by tabs")
            words.append(_clean(Word(*columns)))
        except TypeChanError as e:
            bad.append((number, str(e)))
    return words, bad


def _format(words: list[Word]) -> str:
    return "".join("\t".join(w) + "\n" for w in words)


def _save(words: list[Word]) -> None:
    path = dict_file()
    if words:
        write_config(path, _HEADER + _format(words))
        return
    backup_once(path)
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        raise TypeChanError(f"cannot delete {path}: {e.strerror}") from e


def _clean(entry: Word) -> Word:
    # Stripped, because karukan strips each line.
    reading, word, pos, comment = (field.strip() for field in entry)
    if not reading or not word:
        raise TypeChanError("the reading and the word must not be empty")
    if reading.startswith("#"):
        raise TypeChanError("a reading cannot start with #")
    if any(unicodedata.category(c) in ("Cc", "Cs") for c in reading + word + pos + comment):
        raise TypeChanError("tabs, newlines and control characters are not allowed")
    return Word(reading.translate(_TO_HIRAGANA), word, pos or DEFAULT_POS, comment)


def _find(words: list[Word], entry: Word) -> int | None:
    for i, w in enumerate(words):
        if w[:2] == entry[:2]:
            return i
    return None


def _index(words: list[Word], reading: str, word: str) -> int:
    key = _clean(Word(reading, word))
    index = _find(words, key)
    if index is None:
        raise TypeChanError(f"{key.reading} → {key.word} is not in the dictionary")
    return index


def _cmd_list(args: argparse.Namespace) -> None:
    print(_format(load()), end="")


def _cmd_add(args: argparse.Namespace) -> None:
    new = add(args.reading, args.word, args.pos, args.comment)
    print(f"Added {new.reading} → {new.word}")
    _restart_note()


def _cmd_edit(args: argparse.Namespace) -> None:
    words = load()
    old = words[_index(words, args.reading, args.word)]
    changes = {
        field: value
        for field in Word._fields
        if (value := getattr(args, f"new_{field}")) is not None
    }
    new = edit(args.reading, args.word, old._replace(**changes))
    print("\t".join(new))
    _restart_note()


def _cmd_remove(args: argparse.Namespace) -> None:
    remove([(args.reading, args.word)])
    print(f"Removed {args.reading} → {args.word}")
    _restart_note()


def _cmd_import(args: argparse.Namespace) -> None:
    added, present, bad = import_file(args.file)
    for number, reason in bad:
        print(f"line {number} skipped: {reason}")
    print(f"{added} added, {present} already there, {len(bad)} skipped")
    if added:
        _restart_note()
    # karukan's docs/user-dictionary.md asks for its binary format above this size.
    if len(load()) > 20_000:
        print("This many words slow down karukan's start and rank above its model.")


def _cmd_export(args: argparse.Namespace) -> None:
    print(f"{export_file(args.file)} words written to {args.file}")


def _restart_note() -> None:
    print("Restart Fcitx 5 to apply it.")


def register(subparsers) -> None:
    parser = subparsers.add_parser("dict", help="manage your own words")
    actions = parser.add_subparsers(metavar="ACTION", required=True)

    p = actions.add_parser("list", help="print all words, separated by tabs")
    p.set_defaults(func=_cmd_list)

    p = actions.add_parser("add", help="add a word")
    p.add_argument("reading", metavar="READING", help="in kana, such as かるかん")
    p.add_argument("word", metavar="WORD")
    p.add_argument("--pos", default=DEFAULT_POS, help="part of speech (default: %(default)s)")
    p.add_argument("--comment", default="")
    p.set_defaults(func=_cmd_add)

    p = actions.add_parser("edit", help="change a word")
    p.add_argument("reading", metavar="READING")
    p.add_argument("word", metavar="WORD")
    for field in Word._fields:
        p.add_argument(f"--{field}", dest=f"new_{field}", metavar="NEW")
    p.set_defaults(func=_cmd_edit)

    p = actions.add_parser("remove", help="remove a word")
    p.add_argument("reading", metavar="READING")
    p.add_argument("word", metavar="WORD")
    p.set_defaults(func=_cmd_remove)

    p = actions.add_parser("import", help="add the words of a Mozc or Google dictionary export")
    p.add_argument("file", metavar="FILE", type=Path)
    p.set_defaults(func=_cmd_import)

    p = actions.add_parser("export", help="write your words to a new Mozc TSV file")
    p.add_argument("file", metavar="FILE", type=Path)
    p.set_defaults(func=_cmd_export)
