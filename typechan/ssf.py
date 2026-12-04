"""Turns Sogou .ssf skins into Fcitx 5 classic UI themes.

Based on the Fcitx 5 half of ssfconv by fkxxyz, GPL-3.0:
https://github.com/fkxxyz/ssfconv
which credits ssf2fcitx by VOID001 for the decryption and its key:
https://github.com/VOID001/ssf2fcitx

Skins are untrusted files. Nothing from a skin reaches the theme folder as is:
images are decoded here and saved again under our own names, and theme.conf
only holds numbers, colours and quoted text.
"""

import configparser
import io
import stat
import struct
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path

import numpy as np
from Crypto.Cipher import AES
from PIL import Image, ImageDraw

from typechan import TypeChanError

MAX_SSF_BYTES = 32 * 1024 * 1024
MAX_UNPACKED_BYTES = 128 * 1024 * 1024
MAX_FILES = 2000
MAX_NAME_BYTES = 1024
MAX_INI_BYTES = 1024 * 1024
MAX_IMAGE_SIDE = 4096
MAX_IMAGE_PIXELS = 8 * 1024 * 1024
# These add to the size of the candidate window, so a large one would cover the screen.
MAX_CONTENT_MARGIN = 512
# The least that one line of text takes up, in both directions, with Fcitx 5's default font.
MIN_TEXT = 12

# Every file convert() writes. The rest of the skin folder is not needed.
THEME_FILES = (
    "theme.conf",
    "panel.png",
    "highlight.png",
    "prev.png",
    "next.png",
    "menu.png",
    "radio.png",
    "arrow.png",
)

_KEY = bytes.fromhex("5236461AD38503669045162879033623DDBE6F03FF04E3CAD57FFCA350E49ED9")
_IV = bytes.fromhex("E07AAD35E090AA038A51FD05DF8C5D0F")

_DAMAGED = "this skin file is damaged or incomplete: "
_TOO_BIG = f"this skin unpacks to more than {MAX_UNPACKED_BYTES // 1024**2} MB, which no real skin needs"
_TOO_MANY = f"this skin holds more than {MAX_FILES} files, which no real skin needs"

Color = tuple[int, int, int]


def unpack(data: bytes, dest: Path) -> None:
    """Extract an .ssf file (either container format) into dest, a new or empty folder."""
    if len(data) > MAX_SSF_BYTES:
        raise TypeChanError(f"this skin file is larger than {MAX_SSF_BYTES // 1024**2} MB")
    if data[:4] == b"Skin":
        entries = _encrypted_entries(data)
    elif data[:2] == b"PK":
        entries = _zip_entries(data)
    else:
        raise TypeChanError("this is not a Sogou .ssf skin")

    files: dict[str, bytes] = {}
    seen = set()
    total = 0
    for name, content in entries:
        # Windows ignores case, so skins cannot rely on it.
        if name.lower() in seen:
            raise TypeChanError(f"this skin contains {name!r} twice")
        seen.add(name.lower())
        total += len(content)
        if total > MAX_UNPACKED_BYTES:
            raise TypeChanError(_TOO_BIG)
        files[name] = content

    try:
        dest.mkdir(parents=True, exist_ok=True)
        if any(dest.iterdir()):
            raise TypeChanError(f"{dest} is not empty")
        for name, content in files.items():
            path = dest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "xb") as f:
                f.write(content)
    except OSError as e:
        raise TypeChanError(f"cannot unpack the skin: {e.strerror or e}") from e


def _safe_name(name: str) -> str:
    """Check a relative path from a skin. Returns it with forward slashes."""
    path = name.replace("\\", "/")
    if any(ord(c) < 32 or c in ":\x7f" for c in path) or any(
        part in ("", ".", "..") for part in path.split("/")
    ):
        raise TypeChanError(f"this skin is unsafe: it uses the file name {name!r}")
    return path


def _encrypted_entries(data: bytes) -> Iterator[tuple[str, bytes]]:
    body = data[8:]
    if not body or len(body) % AES.block_size:
        raise TypeChanError(_DAMAGED + "its size is wrong")
    plain = AES.new(_KEY, AES.MODE_CBC, _IV).decrypt(body)
    inflate = zlib.decompressobj()
    try:
        # The first four bytes repeat the unpacked size.
        data = inflate.decompress(plain[4:], MAX_UNPACKED_BYTES + 1)
    except zlib.error as e:
        raise TypeChanError(_DAMAGED + "it cannot be decompressed") from e
    if len(data) > MAX_UNPACKED_BYTES:
        raise TypeChanError(_TOO_BIG)
    if not inflate.eof:
        raise TypeChanError(_DAMAGED + "the end is missing")

    def take(offset: int, size: int) -> bytes:
        if offset + size > len(data):
            raise TypeChanError(_DAMAGED + "it points past its own end")
        return data[offset : offset + size]

    def uint(offset: int) -> int:
        return struct.unpack("<I", take(offset, 4))[0]

    if uint(0) > len(data):
        raise TypeChanError(_DAMAGED + "it is shorter than it says")
    table_size = uint(4)
    if table_size % 4:
        raise TypeChanError(_DAMAGED + "its file table is broken")
    if table_size // 4 > MAX_FILES:
        raise TypeChanError(_TOO_MANY)
    for (offset,) in struct.iter_unpack("<I", take(8, table_size)):
        name_size = uint(offset)
        # Names may overlap, so a small file could hold thousands of huge ones.
        if name_size > MAX_NAME_BYTES:
            raise TypeChanError(_DAMAGED + "a file name is too long")
        try:
            name = take(offset + 4, name_size).decode("utf-16")
        except UnicodeDecodeError as e:
            raise TypeChanError(_DAMAGED + "a file name is unreadable") from e
        if "/" in name or "\\" in name:
            raise TypeChanError(f"this skin is unsafe: it uses the file name {name!r}")
        content = offset + 4 + name_size
        yield _safe_name(name), take(content + 4, uint(content))


def _zip_entries(data: bytes) -> Iterator[tuple[str, bytes]]:
    # Counted before zipfile builds an object for each one.
    if data.count(b"PK\x01\x02") > MAX_FILES:
        raise TypeChanError(_TOO_MANY)
    try:
        # Names without the UTF-8 flag come from Chinese Windows.
        with zipfile.ZipFile(io.BytesIO(data), metadata_encoding="gb18030") as zf:
            if sum(info.file_size for info in zf.infolist()) > MAX_UNPACKED_BYTES:
                raise TypeChanError(_TOO_BIG)
            for info in zf.infolist():
                name = _safe_name(info.filename.removesuffix("/"))
                if stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise TypeChanError(f"this skin is unsafe: {name!r} is a link or special file")
                if info.is_dir():
                    continue
                if info.flag_bits & 1:
                    raise TypeChanError("this skin is protected with a password")
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise TypeChanError("this skin uses an unsupported kind of compression")
                with zf.open(info) as f:
                    # Never read() without a size: it inflates far past a lying file_size.
                    content = f.read(info.file_size)
                if len(content) != info.file_size:
                    raise TypeChanError(_DAMAGED + f"{name!r} is shorter than it says")
                yield name, content
    except (
        zipfile.BadZipFile,
        zlib.error,
        struct.error,
        EOFError,
        NotImplementedError,
        OSError,
        ValueError,
    ) as e:
        raise TypeChanError(_DAMAGED + "it is not a valid zip file") from e


def open_image(path: Path) -> Image.Image:
    """Decode an untrusted image (the first frame, if animated) as RGBA."""
    try:
        with Image.open(path, formats=("PNG", "BMP", "GIF", "JPEG")) as image:
            w, h = image.size
            if max(w, h) > MAX_IMAGE_SIDE or w * h > MAX_IMAGE_PIXELS:
                raise TypeChanError(f"the image {path.name!r} is too large ({w} x {h})")
            return image.convert("RGBA")
    except Image.DecompressionBombError as e:
        raise TypeChanError(f"the image {path.name!r} is too large") from e
    except (OSError, SyntaxError, ValueError, EOFError, IndexError, struct.error, zlib.error) as e:
        raise TypeChanError(f"the image {path.name!r} is damaged or not a PNG, BMP, GIF or JPEG") from e


class _Skin:
    """skin.ini and the files it may refer to."""

    def __init__(self, folder: Path):
        self.files = {
            p.relative_to(folder).as_posix().lower(): p
            for p in folder.rglob("*")
            if p.is_file() and not p.is_symlink()
        }
        if "skin.ini" not in self.files:
            raise TypeChanError("this skin has no skin.ini file")
        if self.files["skin.ini"].stat().st_size > MAX_INI_BYTES:
            raise TypeChanError("this skin's skin.ini file is too large")
        self.ini = configparser.ConfigParser(
            allow_no_value=True, strict=False, interpolation=None, delimiters=("=",)
        )
        try:
            self.ini.read_string(self.files["skin.ini"].read_bytes().decode("utf-16"))
        except (configparser.Error, UnicodeDecodeError) as e:
            raise TypeChanError("this skin's skin.ini file is unreadable") from e

    def text(self, section: str, key: str) -> str:
        """The value on one line without control characters, or ""."""
        value = self.ini.get(section, key, fallback="") or ""
        return "".join(c for c in " ".join(value.split()) if c.isprintable())

    def numbers(self, section: str, key: str, count: int) -> tuple[int, ...] | None:
        value = self.text(section, key)
        if not value:
            return None
        try:
            # Negative margins are invalid in theme.conf.
            result = tuple(min(max(int(n), 0), MAX_IMAGE_SIDE) for n in value.split(","))
        except ValueError:
            result = ()
        if len(result) != count:
            raise TypeChanError(f"skin.ini is wrong: {key} in [{section}] must be {count} numbers")
        return result

    def color(self, key: str, default: Color) -> Color:
        value = self.text("Display", key)
        if not value:
            return default
        try:
            bgr = int(value, 16)
        except ValueError as e:
            raise TypeChanError(f"skin.ini is wrong: {key} in [Display] is not a colour") from e
        return (bgr & 255, bgr >> 8 & 255, bgr >> 16 & 255)

    def image(self, section: str, key: str) -> Image.Image | None:
        name = self.text(section, key).split(",")[0].strip()
        path = self.files.get(_safe_name(name).lower()) if name else None
        return open_image(path) if path else None


class _Scheme:
    """One of Sogou's candidate windows: an image and where the text goes on it."""

    def __init__(self, skin: _Skin, section: str):
        self.section = section
        self.image = skin.image(section, "pic")
        # Each is (top, bottom, left, right).
        self.pinyin = skin.numbers(section, "pinyin_marge", 4)
        self.words = skin.numbers(section, "zhongwen_marge", 4)
        # Each is (mode, start, end): the edges that must not be stretched.
        self.across = skin.numbers(section, "layout_horizontal", 3) or (0, 2, 2)
        self.down = skin.numbers(section, "layout_vertical", 3) or (0, 2, 2)
        self.separator = 1 if skin.text(section, "separator") else 0
        self.usable = bool(self.image and self.pinyin and self.words)

    def stretch_margin(self) -> dict[str, int]:
        w, h = self.image.size
        # At least one pixel must stay stretchable, or classic UI draws a hole.
        left, top = min(self.across[1], w - 1), min(self.down[1], h - 1)
        return _margin(
            left, min(self.across[2], w - 1 - left), top, min(self.down[2], h - 1 - top)
        )

    def fill_color(self) -> Color:
        """The average colour of the part that gets stretched."""
        m = self.stretch_margin()
        w, h = self.image.size
        area = np.asarray(self.image)[
            m["Top"] : h - m["Bottom"], m["Left"] : w - m["Right"]
        ].reshape(-1, 4)
        area = area[area[:, 3] > 0]
        return tuple(int(c) for c in area[:, :3].mean(axis=0)) if len(area) else (0, 0, 0)


def convert(skin_dir: Path, layout: str) -> tuple[str, str]:
    """Write THEME_FILES into an unpacked skin. Returns the skin's name and author.

    layout is the direction of the candidate list, "horizontal" or "vertical".
    If the skin has no window for it, the one for the other direction is used.
    """
    if layout not in ("horizontal", "vertical"):
        raise TypeChanError(f"unknown layout {layout!r}: use horizontal or vertical")
    try:
        return _convert(skin_dir, layout)
    except OSError as e:
        raise TypeChanError(f"cannot convert the skin: {e.strerror or e}") from e


def _convert(skin_dir: Path, layout: str) -> tuple[str, str]:
    skin = _Skin(skin_dir)
    name = skin.text("General", "skin_name")[:100].strip() or "Unnamed skin"
    author = skin.text("General", "skin_author")[:100]

    horizontal, vertical = _Scheme(skin, "Scheme_H1"), _Scheme(skin, "Scheme_V1")
    order = (vertical, horizontal) if layout == "vertical" else (horizontal, vertical)
    panel = next((s for s in order if s.usable), None)
    if panel is None:
        raise TypeChanError(
            "this skin has no usable candidate window: [Scheme_V1] or [Scheme_H1] in skin.ini "
            "needs pic, pinyin_marge and zhongwen_marge, and the image must exist"
        )

    other_color = skin.color("zhongwen_color", (0, 0, 0))
    first_color = skin.color("zhongwen_first_color", other_color)
    input_color = skin.color("pinyin_color", other_color)
    back_color = panel.fill_color()

    # Classic UI repeats the text margin around every line, Sogou sets each gap. So:
    #   above the input:     pinyin top                        = content top + text top
    #   input to candidates: pinyin bottom + line + words top  = text bottom + text top
    #   below the last line: words bottom                      = text bottom + content bottom
    # shortcut: in a vertical list the second gap also separates the candidates.
    # Split it if real skins look too loose.
    gap = min(panel.pinyin[1] + panel.separator + panel.words[0], 64)
    text_bottom = gap // 2
    text_top = gap - text_bottom
    content_top = panel.pinyin[0] - text_top
    if layout == "horizontal" and panel is horizontal:
        # These images are drawn for exactly one line of candidates, so fill their height.
        font_size = (skin.numbers("Display", "font_size", 1) or (16,))[0]
        content_bottom = panel.image.height - max(content_top, 0) - 2 * (font_size + gap)
    else:
        content_bottom = panel.words[1] - text_bottom
    text_side = 5
    left = max(panel.pinyin[2], panel.words[2]) - text_side
    right = max(panel.pinyin[3], panel.words[3]) - text_side

    # Sogou's window is never smaller than the edges of the image. Classic UI has no such limit and
    # would draw the edges over each other, so leave enough room even around a single character.
    edges = panel.stretch_margin()
    content_top, content_bottom, left, right = (max(n, 0) for n in (content_top, content_bottom, left, right))
    height = content_top + content_bottom + gap + MIN_TEXT
    width = left + right + 2 * text_side + MIN_TEXT
    missing = max(edges["Top"] + edges["Bottom"] - height, 0)
    if edges["Top"] <= content_top:
        content_top += missing  # the image grows above the text, which belongs to the lower edge
    else:
        content_bottom += missing
    right += max(edges["Left"] + edges["Right"] - width, 0)

    sections = {
        "Metadata": {
            "Name": _quote(name),
            "Author": _quote(author),
            "Description": _quote(skin.text("General", "skin_info")[:500]),
        },
        "InputPanel": {
            "NormalColor": _hex(other_color),
            "HighlightCandidateColor": _hex(first_color),
            "HighlightColor": _hex(input_color),
            "HighlightBackgroundColor": _hex(back_color),
        },
        "InputPanel/TextMargin": _margin(text_side, text_side, text_top, text_bottom),
        "InputPanel/ContentMargin": _content_margin(left, right, content_top, content_bottom),
        "InputPanel/Background": {"Image": "panel.png"},
        "InputPanel/Background/Margin": edges,
        "InputPanel/Highlight": {"Image": "highlight.png"},
        "InputPanel/Highlight/Margin": _margin(5, 5, 5, 5),
        "InputPanel/PrevPage": {"Image": "prev.png"},
        "InputPanel/PrevPage/ClickMargin": _margin(5, 5, 4, 4),
        "InputPanel/NextPage": {"Image": "next.png"},
        "InputPanel/NextPage/ClickMargin": _margin(5, 5, 4, 4),
        "Menu": {
            "NormalColor": _hex(other_color),
            "HighlightCandidateColor": _hex(first_color),
        },
        "Menu/Background": {"Image": "menu.png"},
        "Menu/Highlight": {"Image": "highlight.png"},
        "Menu/Highlight/Margin": _margin(10, 10, 5, 5),
        "Menu/Separator": {"Color": _hex(other_color)},
        "Menu/CheckBox": {"Image": "radio.png"},
        "Menu/SubMenu": {"Image": "arrow.png"},
        "Menu/TextMargin": _margin(5, 5, 5, 5),
    }
    if vertical.usable:
        menu_image = vertical.image
        side = min(vertical.words[2:])
        sections["Menu/Background/Margin"] = vertical.stretch_margin()
        sections["Menu/ContentMargin"] = _content_margin(
            side,
            side,
            vertical.pinyin[0] + vertical.pinyin[1] + vertical.separator + vertical.words[0],
            vertical.words[1],
        )
    else:
        menu_image = _shape((60, 60), back_color, "rounded_rectangle", (0, 0, 59.75, 59.75), radius=8)
        sections["Menu/Background/Margin"] = _margin(20, 20, 20, 20)
        sections["Menu/ContentMargin"] = _margin(8, 8, 8, 8)

    images = {
        "panel.png": panel.image,
        "menu.png": menu_image,
        # Sogou marks the selected word by its colour alone. Without a second
        # colour, the selection would be invisible.
        "highlight.png": Image.new(
            "RGBA", (38, 23), (*other_color, 64 if first_color == other_color else 0)
        ),
        "next.png": _shape((16, 24), other_color, "polygon", (5, 6, 5, 18, 11, 12)),
        "prev.png": _shape((16, 24), other_color, "polygon", (11, 6, 11, 18, 5, 12)),
        "radio.png": _shape((24, 24), other_color, "ellipse", (8, 8, 15.75, 15.75)),
        "arrow.png": _shape((6, 12), other_color, "polygon", (0, 0, 6, 6, 0, 12)),
    }
    for file, image in images.items():
        # A new image, so no metadata from the skin is written.
        Image.frombytes("RGBA", image.size, image.tobytes()).save(skin_dir / file, "PNG")
    (skin_dir / "theme.conf").write_text(
        "\n".join(
            f"[{section}]\n" + "".join(f"{key}={value}\n" for key, value in values.items())
            for section, values in sections.items()
        ),
        encoding="utf-8",
    )
    return name, author


def _margin(left: int, right: int, top: int, bottom: int) -> dict[str, int]:
    # Fcitx 5 rejects negative margins.
    return {k: max(v, 0) for k, v in zip(("Left", "Right", "Top", "Bottom"), (left, right, top, bottom))}


def _content_margin(*sides: int) -> dict[str, int]:
    return {side: min(value, MAX_CONTENT_MARGIN) for side, value in _margin(*sides).items()}


def _hex(color: Color) -> str:
    return "#%02x%02x%02x" % color


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _shape(size: tuple[int, int], color: Color, method: str, points: tuple, **options) -> Image.Image:
    """A filled shape. Drawn at four times the size, because Pillow has no smooth edges."""
    image = Image.new("RGBA", (size[0] * 4, size[1] * 4))
    options = {k: v * 4 for k, v in options.items()}
    getattr(ImageDraw.Draw(image), method)([p * 4 for p in points], fill=color, **options)
    return image.resize(size, Image.Resampling.BOX)
