import configparser
import io
import stat
import struct
import tracemalloc
import zipfile
import zlib

import pytest
from Crypto.Cipher import AES
from PIL import Image

from typechan import TypeChanError, ssf

KEY = bytes.fromhex("5236461ad38503669045162879033623ddbe6f03ff04e3cad57ffca350e49ed9")
IV = bytes.fromhex("e07aad35e090aa038a51fd05df8c5d0f")

H1 = """[Scheme_H1]
pic=H.png
layout_horizontal=0,30,40
layout_vertical=0,10,12
pinyin_marge=10,6,20,22
zhongwen_marge=8,14,25,18
separator=line.png
"""
V1 = """[Scheme_V1]
pic=v.png,extra
layout_horizontal=0,11,13
layout_vertical=0,50,17
pinyin_marge=12,5,16,16
zhongwen_marge=9,15,21,24
"""


def png(size=(200, 100), color=(255, 250, 240, 255), format="PNG"):
    out = io.BytesIO()
    Image.new("RGBA", size, color).save(out, format)
    return out.getvalue()


def ini(*schemes, info="", name="Test skin", first="0x0000ff"):
    return (
        f"[General]\nskin_name={name}\nskin_author=Someone\nskin_version=1.0\nskin_info=100% cute\n{info}"
        f"[Display]\nfont_size=18\npinyin_color=0x332211\nzhongwen_first_color={first}\n"
        "zhongwen_color=0x112233\n" + "".join(schemes)
    ).encode("utf-16")


def skin_files(*schemes, **options):
    return {
        "skin.ini": ini(*(schemes or (H1, V1)), **options),
        "h.PNG": png(),
        "v.png": png((90, 120), (10, 20, 30, 255)),
    }


def make_zip(files, compression=zipfile.ZIP_DEFLATED):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression) as zf:
        for name, content in files.items() if isinstance(files, dict) else files:
            zf.writestr(name, content)
    return out.getvalue()


def container(files):
    """The plain contents of an encrypted skin."""
    files = list(files.items() if isinstance(files, dict) else files)
    offsets, body, start = [], b"", 8 + 4 * len(files)
    for name, content in files:
        name = name.encode("utf-16")
        offsets.append(start + len(body))
        body += struct.pack("<I", len(name)) + name + struct.pack("<I", len(content)) + content
    table = struct.pack(f"<{len(files)}I", *offsets)
    return struct.pack("<II", start + len(body), len(table)) + table + body


def encrypt(plain):
    data = struct.pack("<I", len(plain)) + zlib.compress(plain)
    data += b"\0" * (-len(data) % 16)
    return b"Skin" + b"\x03\0\0\0" + AES.new(KEY, AES.MODE_CBC, IV).encrypt(data)


def make_encrypted(files):
    return encrypt(container(files))


def theme_conf(folder):
    conf = configparser.ConfigParser(interpolation=None)
    conf.optionxform = str
    conf.read_string((folder / "theme.conf").read_text("utf-8"))
    return {section: dict(conf[section]) for section in conf.sections()}


def margin(*values):
    return dict(zip(("Left", "Right", "Top", "Bottom"), map(str, values)))


def convert(tmp_path, files, layout="vertical"):
    folder = tmp_path / f"skin-{layout}"
    ssf.unpack(make_zip(files), folder)
    ssf.convert(folder, layout)
    return folder, theme_conf(folder)


def rejected(tmp_path, data, message):
    dest = tmp_path / "parent/dest"
    with pytest.raises(TypeChanError, match=message):
        ssf.unpack(data, dest)
    assert not dest.parent.exists()


@pytest.mark.parametrize("make", [make_zip, make_encrypted])
def test_unpack(tmp_path, make):
    files = skin_files() | {"图　片.png": b"x", "empty": b""}
    ssf.unpack(make(files), tmp_path / "out")
    assert {p.name: p.read_bytes() for p in (tmp_path / "out").iterdir()} == files


def test_zip_with_folder_and_chinese_windows_names(tmp_path):
    data = make_zip({"AAAA.png": b"1", "sub/b.png": b"2", "sub2\\c.png": b"3", "dir/": b""})
    ssf.unpack(data.replace(b"AAAA", "图片".encode("gbk")), tmp_path / "out")
    assert (tmp_path / "out/图片.png").read_bytes() == b"1"
    assert (tmp_path / "out/sub/b.png").read_bytes() == b"2"
    assert (tmp_path / "out/sub2/c.png").read_bytes() == b"3"


def test_unpack_refuses_a_used_folder(tmp_path):
    (tmp_path / "skin.ini").symlink_to("/dev/null")
    with pytest.raises(TypeChanError, match="not empty"):
        ssf.unpack(make_zip(skin_files()), tmp_path)


# Hostile containers


BAD_NAMES = ["/etc/x", "../x", "a/../../x", "..", "C:\\x", "..\\x", "a\nb", ""]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_zip_bad_name(tmp_path, name):
    rejected(tmp_path, make_zip([(name, b"x")]), "unsafe")


@pytest.mark.parametrize("name", [*BAD_NAMES, "a/b", "a\\b", "a\0b"])
def test_encrypted_bad_name(tmp_path, name):
    rejected(tmp_path, make_encrypted([(name, b"x")]), "unsafe")


@pytest.mark.parametrize("kind", [stat.S_IFLNK, stat.S_IFIFO])
def test_zip_link(tmp_path, kind):
    link = zipfile.ZipInfo("link")
    link.create_system = 3
    link.external_attr = (kind | 0o777) << 16
    rejected(tmp_path, make_zip([(link, b"/etc/passwd")]), "link")


@pytest.mark.parametrize("make", [make_zip, make_encrypted])
def test_duplicate_names(tmp_path, make):
    rejected(tmp_path, make([("a.png", b"1"), ("A.PNG", b"2")]), "twice")


@pytest.mark.parametrize("make", [make_zip, make_encrypted])
def test_too_many_files(tmp_path, make):
    rejected(tmp_path, make([(str(i), b"") for i in range(ssf.MAX_FILES + 1)]), "files")


def test_file_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(ssf, "MAX_SSF_BYTES", 100)
    rejected(tmp_path, make_zip(skin_files()), "larger than")


def test_unknown_format(tmp_path):
    rejected(tmp_path, b"GIF89a", "not a Sogou")
    rejected(tmp_path, b"", "not a Sogou")


def test_zip_bomb(tmp_path, monkeypatch):
    monkeypatch.setattr(ssf, "MAX_UNPACKED_BYTES", 1000)
    rejected(tmp_path, make_zip({"a": b"\0" * 600, "b": b"\0" * 600}), "unpacks to more")


def test_zip_lying_size(tmp_path):
    """A bomb that claims to be small, and a file that claims to be bigger than it is."""
    real = struct.pack("<I", 5000)
    data = make_zip({"a": b"\0" * 5000})
    assert data.count(real) == 2
    rejected(tmp_path, data.replace(real, struct.pack("<I", 50)), "not a valid zip")
    rejected(tmp_path, data.replace(real, struct.pack("<I", 9000)), "shorter")


def test_zip_truncated_or_damaged(tmp_path):
    data = make_zip({"a": bytes(range(256)) * 9}, zipfile.ZIP_STORED)
    rejected(tmp_path, data[:-30], "not a valid zip")
    rejected(tmp_path, data[:500], "not a valid zip")
    rejected(tmp_path, data.replace(b"\x10\x11", b"\x11\x10", 1), "not a valid zip")


def test_zip_password_and_odd_compression(tmp_path):
    data = bytearray(make_zip({"a": b"x"}))
    data[data.index(b"PK\x01\x02") + 8] |= 1
    rejected(tmp_path, bytes(data), "password")
    rejected(tmp_path, make_zip({"a": b"x"}, zipfile.ZIP_LZMA), "compression")


def test_zip_file_used_as_folder(tmp_path):
    with pytest.raises(TypeChanError, match="cannot unpack"):
        ssf.unpack(make_zip({"a": b"1", "a/b": b"2"}), tmp_path / "out")


def test_encrypted_zlib_bomb(tmp_path, monkeypatch):
    monkeypatch.setattr(ssf, "MAX_UNPACKED_BYTES", 1000)
    rejected(tmp_path, make_encrypted({"a": b"\0" * 5000}), "unpacks to more")


def test_encrypted_entries_sharing_content(tmp_path, monkeypatch):
    """Many table entries may point at the same large block."""
    monkeypatch.setattr(ssf, "MAX_UNPACKED_BYTES", 5000)
    plain = bytearray(8 + 4 * 2)
    struct.pack_into("<II", plain, 0, 0, 8)
    # The second entry starts inside the first one's content.
    big = b"\0" * 2000
    second = struct.pack("<I", 2) + b"b\0" + struct.pack("<I", 1900) + big
    first = struct.pack("<I", 2) + b"a\0" + struct.pack("<I", len(second)) + second
    struct.pack_into("<II", plain, 8, 16, 16 + 10)
    data = encrypt(bytes(plain) + first)
    ssf.unpack(data, tmp_path / "ok")
    monkeypatch.setattr(ssf, "MAX_UNPACKED_BYTES", 3000)
    rejected(tmp_path, data, "unpacks to more")


def test_encrypted_entries_with_overlapping_huge_names(tmp_path):
    """Each name spans almost the whole file. Reading even one costs far more than the file."""
    count = 50
    plain = bytearray("あ".encode("utf-16-le") * 4_000_000)
    struct.pack_into("<II", plain, 0, len(plain), 4 * count)
    for i in range(count):
        offset = 8 + 4 * (count + i)
        struct.pack_into("<I", plain, 8 + 4 * i, offset)
        struct.pack_into("<I", plain, offset, len(plain) - offset - 8)
    plain[-4:] = b"\0" * 4
    data = encrypt(bytes(plain))
    tracemalloc.start()
    try:
        rejected(tmp_path, data, "name is too long")
        assert tracemalloc.get_traced_memory()[1] < 3 * len(plain)
    finally:
        tracemalloc.stop()


def test_encrypted_truncated(tmp_path):
    data = make_encrypted(skin_files())
    rejected(tmp_path, data[:-1], "size is wrong")
    rejected(tmp_path, data[:8], "size is wrong")
    rejected(tmp_path, data[:-32], "the end is missing")
    rejected(tmp_path, data[:24] + data[40:], "cannot be decompressed")


@pytest.mark.parametrize(
    "plain",
    [
        b"",
        b"\0" * 7,
        struct.pack("<II", 900, 0),  # total size
        struct.pack("<II", 8, 4),  # offset table
        struct.pack("<III", 12, 4, 2**32 - 1),  # offset
        struct.pack("<IIII", 16, 4, 12, 900) + b"a\0",  # name size
        struct.pack("<IIII", 16, 4, 12, 2**32 - 1),
        struct.pack("<IIII", 16, 4, 12, 2) + b"a\0" + struct.pack("<I", 99) + b"x",  # content size
    ],
)
def test_encrypted_lying_lengths(tmp_path, plain):
    rejected(tmp_path, encrypt(plain), "damaged")


def test_encrypted_bad_table_and_name(tmp_path):
    rejected(tmp_path, encrypt(struct.pack("<II", 8, 3) + b"abc"), "file table")
    bad = struct.pack("<IIII", 16, 4, 12, 2) + b"\0\xd8" + struct.pack("<I", 0)
    rejected(tmp_path, encrypt(bad), "unreadable")


# Conversion


def test_vertical(tmp_path):
    folder, conf = convert(tmp_path, skin_files())
    assert all((folder / name).is_file() for name in ssf.THEME_FILES)
    assert Image.open(folder / "panel.png").size == (90, 120)
    assert conf["Metadata"] == {
        "Name": '"Test skin"',
        "Author": '"Someone"',
        "Description": '"100% cute"',
    }
    assert conf["InputPanel"] == {
        "NormalColor": "#332211",
        "HighlightCandidateColor": "#ff0000",
        "HighlightColor": "#112233",
        "HighlightBackgroundColor": "#0a141e",
    }
    assert conf["InputPanel/Background/Margin"] == margin(11, 13, 50, 17)
    # The gap between input and candidates is 5 + 9.
    assert conf["InputPanel/TextMargin"] == margin(5, 5, 7, 7)
    # 8 at the bottom, and 28 more so that the image's edges, 50 + 17, fit around one character.
    assert conf["InputPanel/ContentMargin"] == margin(16, 19, 5, 36)


def test_horizontal(tmp_path):
    folder, conf = convert(tmp_path, skin_files(), "horizontal")
    assert Image.open(folder / "panel.png").size == (200, 100)
    assert conf["InputPanel/Background/Margin"] == margin(30, 40, 10, 12)
    assert conf["InputPanel/TextMargin"] == margin(5, 5, 8, 7)
    # Two lines of 18 + 15 pixels, and 2 above them, fill the image's height.
    # 17 at the right, and 11 more so that the edges, 30 + 40, fit.
    assert conf["InputPanel/ContentMargin"] == margin(20, 28, 2, 32)
    # The menu always uses the vertical window.
    assert conf["Menu/Background/Margin"] == margin(11, 13, 50, 17)


@pytest.mark.parametrize(
    "schemes, layout, size",
    [
        ([H1], "vertical", (200, 100)),
        ([V1], "horizontal", (90, 120)),
        ([H1, V1.replace("v.png", "missing.png")], "vertical", (200, 100)),
        ([H1, V1.replace("pinyin_marge", "x")], "vertical", (200, 100)),
    ],
)
def test_falls_back_to_the_other_scheme(tmp_path, schemes, layout, size):
    folder, conf = convert(tmp_path, skin_files(*schemes), layout)
    assert Image.open(folder / "panel.png").size == size
    # zhongwen_marge bottom minus the text margin, and room for the edges, whatever the image's height.
    assert conf["InputPanel/ContentMargin"]["Bottom"] == ("7" if size[0] == 200 else "36")


def test_room_goes_where_the_image_grows(tmp_path):
    h1 = H1.replace("layout_vertical=0,10,12", "layout_vertical=0,0,95")
    _, conf = convert(tmp_path, skin_files(h1), "horizontal")
    # 2 and 34 more above the text, so that it stays on the lower edge.
    assert conf["InputPanel/ContentMargin"] == margin(20, 28, 36, 32)


def test_only_keys_the_classic_ui_knows(tmp_path):
    """From src/ui/classic/theme.h in Fcitx 5.1.25."""
    sides = {"Left", "Right", "Top", "Bottom"}
    background = {"Image", "Color"}
    known = {
        "Metadata": {"Name", "Author", "Description"},
        "InputPanel": {
            "NormalColor",
            "HighlightColor",
            "HighlightBackgroundColor",
            "HighlightCandidateColor",
        },
        "InputPanel/PrevPage": {"Image"},
        "InputPanel/NextPage": {"Image"},
        "InputPanel/PrevPage/ClickMargin": sides,
        "InputPanel/NextPage/ClickMargin": sides,
        "Menu": {"NormalColor", "HighlightCandidateColor"},
        "Menu/Separator": background,
        "Menu/CheckBox": background,
        "Menu/SubMenu": background,
    }
    for panel in ("InputPanel", "Menu"):
        known |= {f"{panel}/{m}": sides for m in ("ContentMargin", "TextMargin")}
        for part in ("Background", "Highlight"):
            known |= {f"{panel}/{part}": background, f"{panel}/{part}/Margin": sides}
    for schemes in ([H1], [V1]):
        folder, conf = convert(tmp_path / schemes[0][8:10], skin_files(*schemes))
        for section, values in conf.items():
            assert values.keys() <= known[section]
            assert values.get("Image", "panel.png") in ssf.THEME_FILES
            if known[section] == sides:
                assert values.keys() == sides and all(int(v) >= 0 for v in values.values())


def test_selection_is_visible_with_one_text_colour(tmp_path):
    folder, _ = convert(tmp_path, skin_files(first="0x112233"))
    assert Image.open(folder / "highlight.png").getpixel((0, 0)) == (0x33, 0x22, 0x11, 64)


def test_margins_are_kept_inside_the_image(tmp_path):
    scheme = V1.replace("0,11,13", "0,500,-3").replace("0,50,17", "0,100,99999999")
    _, conf = convert(tmp_path, skin_files(scheme))
    assert conf["InputPanel/Background/Margin"] == margin(89, 0, 100, 19)


@pytest.mark.parametrize("layout", ["vertical", "horizontal"])
def test_margins_cannot_make_the_window_cover_the_screen(tmp_path, layout):
    huge = "4096,4096,4096,4096"
    schemes = [s.replace("12,5,16,16", huge).replace("9,15,21,24", huge) for s in (H1, V1)]
    _, conf = convert(tmp_path, skin_files(*schemes) | {"h.PNG": png((100, 4000))}, layout)
    for section in ("InputPanel", "Menu"):
        margins = conf[f"{section}/ContentMargin"].values()
        assert max(map(int, margins)) == ssf.MAX_CONTENT_MARGIN


def test_animated_and_bmp_images_become_png(tmp_path):
    gif = io.BytesIO()
    frames = [Image.new("RGB", (90, 120), c) for c in ("red", "blue")]
    frames[0].save(gif, "GIF", save_all=True, append_images=frames[1:])
    bmp = io.BytesIO()
    Image.new("RGB", (200, 100), "green").save(bmp, "BMP")
    folder, _ = convert(tmp_path, skin_files() | {"v.png": gif.getvalue(), "h.PNG": bmp.getvalue()})
    with Image.open(folder / "panel.png") as image:
        assert image.format == "PNG" and image.getpixel((5, 5)) == (255, 0, 0, 255)


def failed_conversion(tmp_path, files, message):
    ssf.unpack(make_zip(files), tmp_path / "skin")
    with pytest.raises(TypeChanError, match=message):
        ssf.convert(tmp_path / "skin", "vertical")


@pytest.mark.parametrize("name", ["../../secret.png", "/{tmp}/secret.png", "..\\..\\secret.png"])
def test_image_outside_the_skin(tmp_path, name):
    (tmp_path / "secret.png").write_bytes(png())
    name = name.replace("/{tmp}", str(tmp_path))
    failed_conversion(tmp_path, skin_files(V1.replace("v.png", name)), "unsafe")


def test_image_that_is_a_link(tmp_path):
    (tmp_path / "secret.png").write_bytes(png())
    folder = tmp_path / "skin"
    ssf.unpack(make_zip({"skin.ini": ini(V1)}), folder)
    (folder / "v.png").symlink_to(tmp_path / "secret.png")
    with pytest.raises(TypeChanError, match="no usable candidate window"):
        ssf.convert(folder, "vertical")


def test_values_cannot_add_lines_to_theme_conf(tmp_path):
    name = 'x"\\\n  [InputPanel/Background]\n  Image=/etc/passwd\n\t\u2028[Menu]\x85\x00\x1b[31m'
    _, conf = convert(tmp_path, skin_files(name=name))
    assert conf["InputPanel/Background"] == {"Image": "panel.png"}
    text = (tmp_path / "skin-vertical/theme.conf").read_text("utf-8")
    assert text.split("\n")[1] == (
        r'Name="x\"\\ [InputPanel/Background] Image=/etc/passwd [Menu] [31m"'
    )


def test_huge_images(tmp_path, monkeypatch):
    side = ssf.MAX_IMAGE_SIDE + 1
    failed_conversion(tmp_path / "a", skin_files() | {"v.png": png((side, 1))}, "too large")
    monkeypatch.setattr(ssf, "MAX_IMAGE_PIXELS", 90 * 120 - 1)
    failed_conversion(tmp_path / "b", skin_files(), "too large")
    # Only the header claims this size, so decoding it would be the bomb.
    data = bytearray(png())
    data[16:24] = struct.pack(">II", 60000, 60000)
    data[29:33] = struct.pack(">I", zlib.crc32(data[12:29]))
    failed_conversion(tmp_path / "c", skin_files() | {"v.png": bytes(data)}, "too large")


def test_damaged_images(tmp_path):
    for i, data in enumerate((b"", b"not an image", png()[:-40], b"%!PS-Adobe-3.0 EPSF-3.0\n")):
        failed_conversion(tmp_path / str(i), skin_files() | {"v.png": data}, "damaged")


@pytest.mark.parametrize(
    "files, message",
    [
        ({"v.png": b""}, "no skin.ini"),
        ({"skin.ini": b"\xff\xfe\x00\xd8"}, "unreadable"),
        ({"skin.ini": "no section".encode("utf-16")}, "unreadable"),
        ({"skin.ini": ini(info="x=1\n" * 200_000)}, "too large"),
        ({"skin.ini": ini()}, "no usable candidate window"),
        (skin_files(V1.replace("12,5,16,16", "12,5")), "pinyin_marge in .* 4 numbers"),
        (skin_files(V1.replace("12,5,16,16", "a,b,c,d")), "pinyin_marge in .* 4 numbers"),
        (skin_files(first="red"), "zhongwen_first_color .* not a colour"),
    ],
)
def test_unusable_skin_ini(tmp_path, files, message):
    failed_conversion(tmp_path, files, message)


def test_unknown_layout(tmp_path):
    with pytest.raises(TypeChanError, match="unknown layout"):
        ssf.convert(tmp_path, "diagonal")
