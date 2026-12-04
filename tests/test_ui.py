import hashlib
import os
import threading
import time

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # conftest sets it later than some imports need
pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage, QKeySequence, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton
from test_ssf import make_zip, png, skin_files

from typechan import TypeChanError, catalog, doctor, engine, paths, rewrite, setup, skins, translate, update, userdict
from typechan.ui import skins_page, store_tab, writing_page
from typechan.ui.grid import Tile
from typechan.ui.preview import ThemePreview
from typechan.ui.window import MainWindow

SKINS, DICTIONARY, ENGINE, TRANSLATE, SETUP = range(5)


def wait_for(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        QTest.qWait(10)


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, monkeypatch):
    monkeypatch.setattr(skins, "reload_fcitx", lambda: False)
    monkeypatch.setattr(setup, "fcitx_running", lambda: False)
    window = MainWindow()
    window.show()
    yield window
    window.clear_error()
    window.close()
    for thread in threading.enumerate():
        if thread is not threading.current_thread():
            thread.join(5)
    window.deleteLater()
    app.processEvents()


@pytest.fixture
def page(window):
    def open_page(row):
        window.sidebar.setCurrentRow(row)
        return window.stack.currentWidget()

    return open_page


@pytest.fixture
def ssf_file(tmp_path):
    path = tmp_path / "skin.ssf"
    path.write_bytes(make_zip(skin_files(name="桜")))
    return path


def error(window):
    return window.error.text() if window.error.isVisible() else None


def drop(window, *files):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(f)) for f in files])
    window.dropEvent(
        QDropEvent(
            QPointF(9, 9),
            Qt.DropAction.CopyAction,
            data,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


def test_every_page_opens_on_an_empty_profile(window, page):
    for row in range(5):
        page(row)
        QTest.qWait(20)
        assert error(window) is None
    wait_for(lambda: page(SETUP).problems.isVisible())
    window.skins.setCurrentIndex(1)
    page(SKINS)
    assert window.skins.store.empty.isVisible()
    # Opening pages must not create files.
    for folder in (paths.fcitx_config_dir(), paths.karukan_config_file().parent,
                   paths.typechan_config_dir(), paths.fcitx_data_dir(), paths.typechan_state_dir()):
        assert not folder.exists()


def test_install_use_revert_and_remove_a_skin(window, page, ssf_file, monkeypatch):
    page(ENGINE)
    tab = window.skins.installed
    drop(window, ssf_file)
    assert window.stack.currentIndex() == SKINS
    assert not tab.empty.button.isEnabled()
    wait_for(lambda: tab.grid.count())
    assert error(window) is None and tab.grid.isVisible() and tab.import_button.isEnabled()
    tile = tab.grid.selected()
    assert tile.name == "桜" and not tile.active

    QTest.keyClick(tab.grid, Qt.Key.Key_Return)
    wait_for(lambda: tab.grid.selected().active)
    assert skins.list_installed()[0].active

    tab.revert_button.click()
    assert not tab.revert_button.isEnabled()
    wait_for(lambda: not tab.grid.selected().active)
    tab.revert_button.click()
    wait_for(lambda: error(window))
    assert error(window) == "There is no earlier skin to go back to."

    monkeypatch.setattr(skins_page, "confirm", lambda *_: False)
    QTest.keyClick(tab.grid, Qt.Key.Key_Delete)
    QTest.qWait(50)
    assert skins.list_installed()
    monkeypatch.setattr(skins_page, "confirm", lambda *_: True)
    QTest.keyClick(tab.grid, Qt.Key.Key_Delete)
    wait_for(lambda: tab.empty.isVisible())
    assert not skins.list_installed()


def test_layout_choice_and_bad_files(window, page, ssf_file, tmp_path):
    bad = tmp_path / "bad.ssf"
    bad.write_bytes(b"nonsense")
    tab = window.skins.installed
    tab.layout_box.setCurrentIndex(1)
    drop(window, bad, ssf_file)
    wait_for(lambda: tab.grid.count())
    assert error(window) == "Skipped bad.ssf: this is not a Sogou .ssf skin."
    assert skins.list_installed()[0].layout == "horizontal"


def test_layout_of_an_installed_skin(window, page, ssf_file):
    theme_id = skins.install(ssf_file)
    tab = window.skins.installed
    tab.refresh(theme_id)
    assert tab.layout_box.currentData() == "vertical"
    tab.layout_box.setCurrentIndex(1)
    tab.layout_box.activated.emit(1)
    wait_for(lambda: tab._layouts == {theme_id: "horizontal"})
    assert tab.layout_box.currentData() == "horizontal" and error(window) is None

    (paths.fcitx_themes_dir() / theme_id / "skin.ssf").unlink()
    tab.layout_box.setCurrentIndex(0)
    tab.layout_box.activated.emit(0)
    assert error(window) == "Import this skin again to change its direction."
    assert tab.layout_box.currentData() == "vertical"  # for that import


def test_only_one_change_at_a_time(window, ssf_file, monkeypatch):
    calls, go = [], threading.Event()
    monkeypatch.setattr(skins, "install", lambda *a: (calls.append(a), go.wait(5)) and "x")
    window.import_skins([ssf_file])
    window.import_skins([ssf_file])
    go.set()
    wait_for(window.skins.installed.import_button.isEnabled)
    assert len(calls) == 1


def test_an_unexpected_error_is_shown(window, ssf_file, monkeypatch, capsys):
    monkeypatch.setattr(skins, "install", lambda *a: 1 / 0)
    window.import_skins([ssf_file])
    wait_for(lambda: error(window))
    assert "division by zero" in error(window) and "ZeroDivisionError" in capsys.readouterr().err
    assert window.skins.installed.import_button.isEnabled()


@pytest.mark.parametrize("layout", ["vertical", "horizontal"])
def test_preview_uses_the_skins_colours(app, ssf_file, layout):
    preview = ThemePreview(
        paths.fcitx_themes_dir() / skins.install(ssf_file, layout), layout == "vertical"
    )
    image = QImage(preview.size.toSize() * 3, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.magenta)
    p = QPainter(image)
    p.scale(3, 3)
    preview.paint(p)
    p.end()
    colors = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
    background = {"vertical": "#0a141e", "horizontal": "#fffaf0"}[layout]
    # The middle is filled, with no gaps from scaling. Then: first candidate, reading, others.
    assert {background, "#ff0000", "#112233", "#332211"} <= colors
    middle = image.height() // 2
    assert all(image.pixelColor(x, middle) != QColor("magenta") for x in range(3, image.width() - 3))


def test_a_damaged_theme_is_still_listed(window, ssf_file):
    theme = paths.fcitx_themes_dir() / skins.install(ssf_file)
    (theme / "theme.conf").write_bytes(b"\xff[broken\nLeft=x")
    (theme / "panel.png").write_bytes(b"")
    window.skins.refresh()
    window.grab()
    assert window.skins.installed.grid.count() == 1


def test_store(window, ssf_file, monkeypatch):
    url = "https://example.org/catalog.json"
    data = ssf_file.read_bytes()
    entry = {
        "id": "sakura", "name": "桜", "author": "Someone", "tags": [], "animated": False,
        "preview": "https://example.org/p.png", "download": "https://example.org/s.ssf",
        "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
        "license": "CC0-1.0", "source": "https://example.org/sakura",
    }  # fmt: skip
    monkeypatch.setattr(catalog, "_get", lambda u, limit: png() if u.endswith(".png") else data)
    monkeypatch.setattr(catalog, "fetch", lambda u: {"skins": [entry], "offline": "no network"})
    catalog.add_source(url)
    tab = window.skins.store
    window.skins.setCurrentWidget(tab)
    assert not tab.refresh_button.isEnabled()
    wait_for(lambda: tab.grid.count())
    assert error(window) == "Showing saved skins: no network."
    wait_for(lambda: tab.grid.tile(tab.grid.item(0)).preview)

    tab.grid.setCurrentRow(0)
    assert tab.install_button.isVisible() and tab.install_button.text() == "Install"
    window.activateWindow()
    tab.grid.setFocus()
    QTest.keyClick(tab.grid, Qt.Key.Key_Tab)
    assert tab.install_button.hasFocus()
    tab.install_button.click()
    assert not tab.install_button.isEnabled()
    wait_for(lambda: tab.install_button.text() == "Use")
    tab.install_button.click()
    wait_for(lambda: tab.grid.selected().active)
    assert skins.list_installed()[0].active

    tab.details_button.click()
    assert any(isinstance(w, store_tab._Details) for w in QApplication.topLevelWidgets())


def test_other_changes_do_not_wait_for_a_download(window, page, monkeypatch):
    go, installed = threading.Event(), []
    entry = {"sha256": "0" * 64, "name": "n", "preview": "p", "author": "a"}
    monkeypatch.setattr(catalog, "download", lambda *_: go.wait(5) and b"skin")
    monkeypatch.setattr(catalog, "install", lambda e, data: installed.append(data))
    page(SKINS)
    store = window.skins.store
    store._installed = {}
    store._use_tile(Tile("n", ("u", entry)))
    start = time.monotonic()
    page(ENGINE)._widgets["live_conversion"].click()
    assert time.monotonic() - start < 2 and not engine.get_all()["live_conversion"]
    assert not installed
    go.set()
    wait_for(lambda: installed == [b"skin"] and not store._installing)


def test_sources_dialog(window):
    dialog = store_tab.SourcesDialog(window.skins.store)
    dialog.show()
    dialog.address.setText("http://example.org/")
    dialog.add_button.click()
    assert "https" in dialog.error.text() and dialog.error.isVisible()
    dialog.address.setText("https://example.org/c.json")
    QTest.keyClick(dialog.address, Qt.Key.Key_Return)
    assert catalog.sources() == ["https://example.org/c.json"] and not dialog.error.isVisible()
    dialog.list.setCurrentRow(0)
    dialog.remove_button.click()
    assert catalog.sources() == []
    dialog.close()


def test_add_edit_and_remove_words(window, page, monkeypatch):
    dictionary = page(DICTIONARY)
    table = dictionary.table

    def type_in(text):
        wait_for(lambda: isinstance(QApplication.focusWidget(), QLineEdit))
        editor = QApplication.focusWidget()
        editor.setText(text)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        wait_for(lambda: QApplication.focusWidget() is not editor)

    window.activateWindow()
    dictionary.empty.button.click()
    type_in("カルカン")
    assert userdict.load() == []
    type_in("karukan")
    assert userdict.load() == [userdict.Word("かるかん", "karukan")]
    assert table.model().index(0, 0).data() == "かるかん"  # as it was saved
    assert window.restart.isVisible()

    model = table.model()
    assert model.setData(model.index(0, 3), "a sweet")
    assert userdict.load()[0].comment == "a sweet"
    assert not model.setData(model.index(0, 0), "#x")
    assert error(window) == "A reading cannot start with #."
    assert model.index(0, 0).data() == "かるかん"

    userdict.add("ねこ", "猫")
    dictionary.refresh()
    dictionary.search.setText("KARU")
    assert model.rowCount() == 1
    dictionary.search.setText("猫")
    table.selectRow(0)
    monkeypatch.setattr("typechan.ui.dictionary_page.confirm", lambda *_: True)
    dictionary.remove_button.click()
    assert [w.word for w in userdict.load()] == ["karukan"]


def test_removing_many_words_is_one_change(page, monkeypatch):
    userdict._save([userdict.Word(f"よみ{i}", "x") for i in range(3000)])
    saves = []
    save = userdict._save
    monkeypatch.setattr(userdict, "_save", lambda words: (saves.append(1), save(words)))
    monkeypatch.setattr("typechan.ui.dictionary_page.confirm", lambda *_: True)
    dictionary = page(DICTIONARY)
    dictionary.table.selectAll()
    dictionary.remove_button.click()
    assert userdict.load() == [] and len(saves) == 1


def test_import_and_export_words(window, page, tmp_path, monkeypatch):
    source, target = tmp_path / "in.txt", tmp_path / "out.txt"
    source.write_text("ねこ\t猫\t名詞\t\nbroken\n")
    files = "typechan.ui.dictionary_page.QFileDialog"
    monkeypatch.setattr(f"{files}.getOpenFileName", lambda *a, **k: (str(source), ""))
    monkeypatch.setattr(f"{files}.getSaveFileName", lambda *a, **k: (str(target), ""))
    dictionary = page(DICTIONARY)
    dictionary.import_action.trigger()
    wait_for(lambda: dictionary.words.rowCount())
    assert error(window).startswith("1 lines were skipped. Line 2:")
    dictionary.export_action.trigger()
    assert "ねこ\t猫" in target.read_text()


def test_a_broken_dictionary_is_not_shown_as_empty(window, page):
    userdict.dict_file().parent.mkdir(parents=True)
    userdict.dict_file().write_text("broken\n")
    dictionary = page(DICTIONARY)
    assert "line 1" in error(window)
    assert not dictionary.empty.isVisible() and not dictionary.add_button.isEnabled()


def test_engine_settings_apply_at_once(window, page):
    paths.karukan_config_file().parent.mkdir(parents=True)
    paths.karukan_config_file().write_text("# mine\n[conversion]\npersona = 3\n")
    widgets = page(ENGINE)._widgets
    assert not widgets["strategy"].isVisible() and not window.restart.isVisible()
    page(ENGINE).advanced.click()
    assert widgets["strategy"].isVisible()
    widgets["live_conversion"].click()
    widgets["context_chars"].setValue(7)
    widgets["punctuation"].setCurrentIndex(1)
    widgets["punctuation"].activated.emit(1)
    widgets["persona"].setFocus()
    widgets["persona"].setText("games")
    QTest.keyClick(widgets["persona"], Qt.Key.Key_Return)
    values = engine.get_all()
    assert (values["live_conversion"], values["context_chars"]) == (False, 7)
    assert (values["punctuation"], values["persona"]) == ("，．", "games")
    assert "# mine" in paths.karukan_config_file().read_text() and window.restart.isVisible()


def test_engine_leaves_a_broken_file_alone(window, page):
    paths.karukan_config_file().parent.mkdir(parents=True)
    paths.karukan_config_file().write_text("[broken")
    assert not page(ENGINE).box.isEnabled()
    assert "not valid TOML" in error(window)


def test_translate(window, page):
    tab = page(TRANSLATE)
    assert tab.missing.isVisible()
    tab.command.setText("cat 'two words'")
    tab.command.editingFinished.emit()
    assert translate.load().command[1:] == ["two words"] and not window.restart.isVisible()
    tab.command.setText("no-such-program")
    tab.command.editingFinished.emit()
    assert error(window) == "Command not found: no-such-program."
    tab.command.setText("cat 'two")
    tab.command.editingFinished.emit()
    assert "quote" in error(window)
    tab.command.setText("")
    tab.hotkey.setKeySequence(QKeySequence("Ctrl+Meta+Space"))
    tab.hotkey.editingFinished.emit()
    assert translate.load() == translate.Settings([], 30, ["Super+Control+space"])
    assert window.restart.isVisible()


@pytest.mark.parametrize(
    "qt, fcitx",
    [
        ("Ctrl+Alt+J", "Control+Alt+J"),
        ("Meta+Shift+PgUp", "Super+Shift+Page_Up"),
        ("F9", "F9"),
        ("Ctrl+;", None),
        ("J", None),
        ("Ctrl++", None),
    ],
)
def test_hotkey_names(qt, fcitx):
    assert writing_page.to_fcitx(QKeySequence(qt)) == fcitx
    if fcitx:
        assert writing_page.from_fcitx(fcitx) == QKeySequence(qt)


@pytest.mark.skipif(not os.access("/usr/bin/python3", os.X_OK), reason="needs Python")
def test_rewrite_services(window, page, monkeypatch):
    monkeypatch.setattr(rewrite, "models", lambda: ["google/gemma", "some/model"])
    tab = page(TRANSLATE)
    assert not tab.key.isVisible() and not tab.rewrite_command.isVisible()
    tab.service.setCurrentIndex(1)
    tab.service.activated.emit(1)
    assert tab.key.isVisible() and not translate.load().rewrite_command
    wait_for(tab.model.completer)
    tab.key.setText("sk-nano-1")
    tab.key.editingFinished.emit()
    assert rewrite.uses_nanogpt(translate.load())
    tab.thinking.setCurrentIndex(2)
    tab.thinking.activated.emit(2)
    assert rewrite.load()["thinking"] == "medium" and tab.timeout.value() >= 90

    tab.service.activated.emit(2)
    assert not tab.key.isVisible()
    tab.rewrite_command.setText("cat -u")
    tab.rewrite_command.editingFinished.emit()
    assert translate.load().rewrite_command[1:] == ["-u"]
    tab.service.activated.emit(1)  # it still has the key
    assert rewrite.uses_nanogpt(translate.load())
    tab.service.activated.emit(0)
    assert not translate.load().rewrite_command and not error(window)


def test_text_is_saved_when_the_window_closes(window, page):
    tab = page(TRANSLATE)
    window.activateWindow()
    tab.command.setFocus()
    wait_for(tab.command.hasFocus)
    tab.command.setText("cat")
    assert window.close() and translate.load().command

    window.show()
    tab.command.setFocus()
    wait_for(tab.command.hasFocus)
    tab.command.setText("no-such-program")
    assert not window.close() and error(window)
    assert window.close()


def test_setup_is_one_click(window, page, monkeypatch):
    results = [
        doctor.Result("Fcitx 5", "ok", "running"),
        doctor.Result("Karukan", "fail", "not installed", doctor.SETUP),
        doctor.Result("Skins", "unknown", "no idea"),
    ]
    monkeypatch.setattr(doctor, "run", lambda: results)
    monkeypatch.setattr(setup, "set_up", lambda: (results.pop(1), results.pop()))
    tab = page(SETUP)
    assert not tab.check_button.isEnabled()
    wait_for(lambda: tab.problems.isVisible())
    assert not tab.problems.findChildren(QPushButton)
    assert not tab.rest.isVisible()
    tab.show_all.click()
    assert tab.rest.isVisible()

    window.activateWindow()
    tab.setup_button.setFocus()
    reached = []
    while not reached or reached[-1] is not window.sidebar:
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        reached.append(QApplication.focusWidget())
    assert reached[0] is tab.show_all and reached[-2:] == [tab.check_button, window.sidebar]

    tab.setup_button.click()
    wait_for(tab.summary.isVisible)
    assert not tab.problems.isVisible() and not tab.setup_button.isVisible()


def test_an_error_is_shown_after_leaving_the_page(window, page, monkeypatch):
    go = threading.Event()

    def add():
        go.wait(5)
        raise TypeChanError("Fcitx 5 did not accept the change")

    results = [doctor.Result("Karukan", "warn", "not added", "Run: typechan setup")]
    monkeypatch.setattr(doctor, "run", lambda: results)
    monkeypatch.setattr(setup, "set_up", add)
    tab = page(SETUP)
    wait_for(tab.setup_button.isVisible)
    tab.setup_button.click()
    page(SKINS)
    page(SETUP)
    assert not tab.setup_button.isEnabled()
    go.set()
    wait_for(lambda: error(window))
    assert error(window) == "Fcitx 5 did not accept the change."


def test_restart(window, monkeypatch):
    works = [False]

    def restart():
        if not works[0]:
            raise TypeChanError("no")

    monkeypatch.setattr(setup, "restart_fcitx", restart)
    window.needs_restart()
    window.restart_button.click()
    wait_for(lambda: error(window))
    assert window.restart.isVisible()
    works[0] = True
    window.restart_button.click()
    wait_for(lambda: not window.restart.isVisible())


def test_updates_karukan_by_itself(window, monkeypatch):
    shown, done = [], []
    window.updating.connect(shown.append)
    monkeypatch.setattr(setup, "set_up", lambda: done.append(1))
    window.update_karukan()
    wait_for(lambda: shown == [False])
    assert not done  # nothing to update

    monkeypatch.setattr(setup, "runs_old_karukan", lambda: True)
    window.update_karukan()
    wait_for(lambda: shown == [False, True, False])
    assert done and not window._updating.isVisible()


def test_updates_typechan(window, monkeypatch):
    release, started, works = update.Release("9.0", "", 1, ""), [], [False]

    def install(found, progress):
        assert found is release
        progress(50)
        if not works[0]:
            raise TypeChanError("no network")

    monkeypatch.setattr(update, "check", lambda: release)
    monkeypatch.setattr(update, "install", install)
    monkeypatch.setattr(update, "start_new", lambda: started.append(1))
    monkeypatch.setattr(update, "appimage", lambda: None)
    window.look_for_update()
    QTest.qWait(50)
    assert not window.release.isVisible()  # a package manager updates this copy

    monkeypatch.setattr(update, "appimage", lambda: "x")
    window.look_for_update()
    wait_for(window.release.isVisible)
    assert "9.0" in window.release.label.text()
    window.update_button.click()
    wait_for(lambda: error(window))
    assert window.update_button.isEnabled() and window.update_button.text() == "Update"
    works[0] = True
    window.update_button.click()
    wait_for(lambda: started)
    assert not window.isVisible()


def test_reading_errors_reach_the_user(window, page, monkeypatch):
    def broken():
        raise TypeChanError("cannot read /x: denied")

    monkeypatch.setattr(skins, "list_installed", broken)
    page(ENGINE)
    page(SKINS)
    assert error(window) == "Cannot read /x: denied."
