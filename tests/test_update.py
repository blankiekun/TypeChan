import hashlib
import io
import json
import os

import pytest

from typechan import TypeChanError, __version__, update
from typechan.cli import main

NEW = b"new AppImage" * 1000


def answer(tag="v999.0", data=NEW, **changes):
    asset = {
        "name": update.ASSET, "size": len(data),
        "digest": f"sha256:{hashlib.sha256(data).hexdigest()}",
    }  # fmt: skip
    return json.dumps({"tag_name": tag, "assets": [{"name": "other"}, asset | changes]}).encode()


@pytest.fixture
def github(monkeypatch):
    files = {"latest": answer(), update.ASSET: NEW}
    monkeypatch.setattr(update, "_open", lambda url: io.BytesIO(files[url.rsplit("/", 1)[1]]))
    return files


@pytest.fixture
def app(tmp_path, monkeypatch):
    file = tmp_path / "apps/My TypeChan.AppImage"
    file.parent.mkdir()
    file.write_bytes(b"old")
    file.chmod(0o755)
    monkeypatch.setenv("APPIMAGE", str(file))
    return file


def test_updates_itself(github, app, capsys):
    with app.open("rb") as running:
        assert main(["update"]) == 0
        assert running.read() == b"old"
    assert app.read_bytes() == NEW and os.access(app, os.X_OK)
    assert os.listdir(app.parent) == [app.name]
    assert "999.0" in capsys.readouterr().out


def test_progress(github, app):
    seen = []
    update.install(update.check(), seen.append)
    assert seen[-1] == 100


@pytest.mark.parametrize("tag", [f"v{__version__}", "v0.0.9"])
def test_only_newer_releases(github, tag):
    github["latest"] = answer(tag)
    assert update.check() is None


def test_versions_are_numbers(github, monkeypatch):
    monkeypatch.setattr(update, "__version__", "0.9.0")
    github["latest"] = answer("v0.10.0")
    assert update.check().version == "0.10.0"


@pytest.mark.parametrize("data", [NEW[:-1], NEW + b"x", NEW[:-1] + b"x", b""])
def test_a_damaged_download_changes_nothing(github, app, data):
    github[update.ASSET] = data
    with pytest.raises(TypeChanError, match="damaged"):
        update.install(update.check())
    assert app.read_bytes() == b"old" and os.listdir(app.parent) == [app.name]


@pytest.mark.parametrize(
    "data", [b"<html>", b"[]", b"{}", answer("../../x"), answer(digest=None), answer(name="x")]
)
def test_a_bad_answer(github, data):
    github["latest"] = data
    with pytest.raises(TypeChanError, match="incomplete"):
        update.check()


def test_other_copies_do_not_update(github, monkeypatch, capsys):
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert main(["update"]) == 1
    assert "only the AppImage" in capsys.readouterr().err
