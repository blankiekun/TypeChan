import os
import stat
import sys
import types

import pytest

from typechan import TypeChanError, cli, files, paths


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_new_file_creates_folders_and_follows_umask(tmp_path):
    path = tmp_path / "a/b/c.conf"
    old = os.umask(0o027)
    try:
        files.atomic_write(path, "日本語\r\n")
    finally:
        os.umask(old)
    assert path.read_bytes() == "日本語\r\n".encode()
    assert mode(path) == 0o640


def test_keeps_permissions(tmp_path):
    path = tmp_path / "f"
    path.write_text("old")
    path.chmod(0o600)
    files.atomic_write(path, b"new")
    assert (path.read_text(), mode(path)) == ("new", 0o600)


@pytest.mark.parametrize("target_exists", [True, False])
def test_writes_through_symlink(tmp_path, target_exists):
    target = tmp_path / "dotfiles/profile"
    target.parent.mkdir()
    if target_exists:
        target.write_text("old")
    link = tmp_path / "profile"
    link.symlink_to("dotfiles/profile")
    files.write_config(link, "new")
    assert link.is_symlink()
    assert target.read_text() == "new"
    # The link and its target are one file, so they share one backup.
    backup = files.backup_once(target)
    assert backup == files.backup_once(link)
    assert (backup.read_text() if backup else None) == ("old" if target_exists else None)


def test_failed_write_keeps_old_file_and_no_temp(tmp_path, monkeypatch):
    path = tmp_path / "d/f"
    files.atomic_write(path, "old")

    def fail(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(TypeChanError, match="No space left"):
        files.atomic_write(path, "new")
    assert path.read_text() == "old"
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anything")
def test_read_only_file_is_refused(tmp_path):
    path = tmp_path / "f"
    path.write_text("old")
    path.chmod(0o444)
    with pytest.raises(TypeChanError, match="read-only"):
        files.write_config(path, "new")
    assert path.read_text() == "old"


def test_backup_is_the_original_and_made_once():
    path = paths.fcitx_profile()
    path.parent.mkdir(parents=True)
    path.write_text("original")
    path.chmod(0o600)
    files.write_config(path, "one")
    files.write_config(path, "two")
    backup = files.backup_once(path)
    assert (backup.read_text(), mode(backup)) == ("original", 0o600)
    assert backup.is_relative_to(paths.typechan_state_dir())
    assert mode(paths.typechan_state_dir() / "backups") == 0o700
    assert list(path.parent.iterdir()) == [path]


def test_file_created_by_typechan_is_never_backed_up():
    path = paths.karukan_config_file()
    files.write_config(path, "one")
    files.write_config(path, "two")
    assert files.backup_once(path) is None


def test_no_change_without_a_backup(tmp_path, monkeypatch):
    path = tmp_path / "f"
    path.write_text("old")
    blocker = tmp_path / "blocker"
    blocker.write_text("")
    monkeypatch.setenv("XDG_STATE_HOME", str(blocker))
    with pytest.raises(TypeChanError, match="cannot back up"):
        files.write_config(path, "new")
    assert path.read_text() == "old"


def test_paths_ignore_relative_and_empty_xdg(isolated_home, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    monkeypatch.setenv("XDG_DATA_HOME", "")
    assert paths.fcitx_profile() == isolated_home / ".config/fcitx5/profile"
    assert paths.karukan_dict_file() == isolated_home / ".local/share/karukan-im/dict.bin"


def test_cli_exit_codes_and_one_line_errors(monkeypatch, capsys):
    def handler(args):
        if args.fail:
            raise TypeChanError("first\nsecond")

    def register(subparsers):
        parser = subparsers.add_parser("fake")
        parser.add_argument("--fail", action="store_true")
        parser.set_defaults(func=handler)

    module = types.ModuleType("typechan.fake")
    module.register = register
    module.__spec__ = types.SimpleNamespace()
    monkeypatch.setitem(sys.modules, "typechan.fake", module)
    monkeypatch.setattr(cli, "MODULES", ("fake", "does_not_exist"))
    assert cli.main(["fake"]) == 0
    assert cli.main(["fake", "--fail"]) == 1
    assert capsys.readouterr().err == "typechan: first second\n"


def test_import_error_inside_a_module_is_not_hidden(tmp_path, monkeypatch):
    (tmp_path / "broken_feature.py").write_text("import no_such_dependency\n")
    monkeypatch.setattr("typechan.__path__", [str(tmp_path)])
    monkeypatch.setattr(cli, "MODULES", ("broken_feature",))
    with pytest.raises(ModuleNotFoundError, match="no_such_dependency"):
        cli.main([])
