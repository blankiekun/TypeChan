import pytest

from typechan import TypeChanError, paths, userdict
from typechan.cli import main
from typechan.userdict import Word


def test_add_edit_remove():
    userdict.add("かるかん", "karukan", "固有名詞", "IME")
    userdict.add("カルカン", "軽羹")
    assert userdict.load() == [
        Word("かるかん", "karukan", "固有名詞", "IME"),
        Word("かるかん", "軽羹", "名詞", ""),
    ]
    userdict.edit("かるかん", "karukan", Word("かるかん", "Karukan"))
    assert [w.word for w in userdict.load()] == ["Karukan", "軽羹"]
    userdict.remove([("かるかん", "Karukan")])
    userdict.remove([("カルカン", "軽羹")])
    assert userdict.load() == []
    assert not userdict.dict_file().exists()


def test_remove_many_at_once_or_none():
    for reading in "あいう":
        userdict.add(reading, "x")
    with pytest.raises(TypeChanError, match="え → x is not"):
        userdict.remove([("あ", "x"), ("え", "x")])
    assert len(userdict.load()) == 3
    userdict.remove([("う", "x"), ("ア", "x")])
    assert [w.reading for w in userdict.load()] == ["い"]


def test_file_is_what_karukan_parses():
    userdict.add("かるかん", "karukan")
    lines = userdict.dict_file().read_text().split("\n")
    assert lines[0].startswith("#")
    assert lines[1:] == ["かるかん\tkarukan\t名詞\t", ""]


def test_duplicates_and_missing_words():
    userdict.add("あ", "亜")
    userdict.add("い", "井")
    with pytest.raises(TypeChanError):
        userdict.add("あ", "亜")
    with pytest.raises(TypeChanError):
        userdict.edit("い", "井", Word("あ", "亜"))
    with pytest.raises(TypeChanError):
        userdict.remove([("う", "鵜")])
    assert len(userdict.load()) == 2


@pytest.mark.parametrize(
    "fields",
    [
        ("", "x"),
        ("あ", " "),
        ("#あ", "x"),
        ("あ\tい", "x"),
        ("あ", "x\ny"),
        ("あ", "x", "名\t詞"),
        ("あ", "x", "名詞", "a\rb"),
        ("あ", "x\udcff"),
    ],
)
def test_bad_fields(fields):
    with pytest.raises(TypeChanError):
        userdict.add(*fields)
    assert not userdict.dict_file().exists()


def test_unreadable_line_is_not_lost():
    path = userdict.dict_file()
    path.parent.mkdir(parents=True)
    path.write_text("あ\t亜\nbroken\n")
    with pytest.raises(TypeChanError, match="line 2"):
        userdict.add("い", "井")
    assert path.read_text() == "あ\t亜\nbroken\n"


def test_other_files_are_left_alone():
    folder = paths.karukan_user_dicts_dir()
    folder.mkdir(parents=True)
    (folder / "mine.txt").write_text("う\t鵜\n")
    userdict.add("あ", "亜")
    userdict.remove([("あ", "亜")])
    assert [p.name for p in folder.iterdir()] == ["mine.txt"]
    assert (folder / "mine.txt").read_text() == "う\t鵜\n"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_import(tmp_path, encoding):
    source = tmp_path / "export.txt"
    text = "# comment\r\nあ\t亜\t名詞\t\r\n\r\nイ\t井\tひらがな\tx\r\nbad\r\nう\t鵜\r\nう\t鵜\r\n"
    source.write_bytes(text.encode(encoding))
    userdict.add("あ", "亜", "人名")
    assert userdict.import_file(source) == (2, 2, [(5, "expected 2 to 4 columns separated by tabs")])
    assert userdict.load() == [
        Word("あ", "亜", "人名"),
        Word("い", "井", "ひらがな", "x"),
        Word("う", "鵜"),
    ]


def test_import_of_a_binary_file(tmp_path):
    source = tmp_path / "dict.bin"
    source.write_bytes(b"KRKN\x01\0\0\0\xff\xff")
    with pytest.raises(TypeChanError):
        userdict.import_file(source)


def test_export_does_not_overwrite(tmp_path):
    userdict.add("あ", "亜")
    target = tmp_path / "out.txt"
    assert userdict.export_file(target) == 1
    assert target.read_text() == "あ\t亜\t名詞\t\n"
    with pytest.raises(TypeChanError):
        userdict.export_file(target)
    assert userdict.export_file(target, overwrite=True) == 1


def test_cli(tmp_path, capsys):
    out = tmp_path / "out.tsv"
    assert main(["dict", "add", "かるかん", "karukan", "--comment", "IME"]) == 0
    assert main(["dict", "edit", "かるかん", "karukan", "--word", "Karukan"]) == 0
    assert main(["dict", "export", str(out)]) == 0
    assert main(["dict", "remove", "かるかん", "Karukan"]) == 0
    assert main(["dict", "remove", "かるかん", "Karukan"]) == 1
    assert main(["dict", "import", str(out)]) == 0
    capsys.readouterr()
    assert main(["dict", "list"]) == 0
    assert capsys.readouterr().out == "かるかん\tKarukan\t名詞\tIME\n"
