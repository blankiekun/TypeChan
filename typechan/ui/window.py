import os
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QSize, Qt, Signal
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QStackedWidget,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from typechan import bundle, desktop, setup, update
from typechan.ui.common import MARGIN, UNIT, hairline, run, sentence
from typechan.ui.dictionary_page import DictionaryPage
from typechan.ui.engine_page import EnginePage
from typechan.ui.setup_page import SetupPage
from typechan.ui.skins_page import SkinsPage
from typechan.ui.writing_page import WritingPage


class MainWindow(QWidget):
    updating = Signal(bool)
    downloaded = Signal(int)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("TypeChan")
        self.setAcceptDrops(True)
        self.setMinimumSize(720, 480)
        self.resize(960, 640)

        self.skins = SkinsPage()
        pages = {
            self.tr("Skins"): self.skins,
            self.tr("Dictionary"): DictionaryPage(),
            self.tr("Engine"): EnginePage(),
            self.tr("Writing"): WritingPage(),
            self.tr("Setup"): SetupPage(),
        }
        self.sidebar = QListWidget()
        self.sidebar.setAccessibleName(self.tr("Pages"))
        self.sidebar.setFixedWidth(160)
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        self.stack = QStackedWidget()
        for name, page in pages.items():
            self.sidebar.addItem(name)
            self.sidebar.item(self.sidebar.count() - 1).setSizeHint(QSize(0, 4 * UNIT))
            self.stack.addWidget(page)

        self.restart = _Notice()
        self.restart.label.setText(self.tr("Changes apply after Fcitx 5 restarts."))
        self.restart_button = QPushButton(self.tr("Restart"))
        self.restart_button.setAccessibleName(self.tr("Restart Fcitx 5"))
        self.restart_button.clicked.connect(self._restart)
        self.restart.row.addWidget(self.restart_button)
        self.release = _Notice()
        self.update_button = QPushButton(self.tr("Update"))
        self.update_button.setAccessibleName(self.tr("Update TypeChan"))
        self.update_button.clicked.connect(self._update)
        self.release.row.addWidget(self.update_button)
        self.downloaded.connect(
            lambda percent: self.update_button.setText(self.tr("Updating… {0}%").format(percent))
        )
        self._updating = _Notice()
        self._updating.label.setText(self.tr("Updating Karukan…"))
        self.updating.connect(self._updating.setVisible)
        self._error = _Notice()
        self.error = self._error.label
        close = QToolButton()
        close.setIcon(
            QIcon.fromTheme(
                "dialog-close", self.style().standardIcon(QStyle.StandardPixmap.SP_DialogCloseButton)
            )
        )
        close.setAutoRaise(True)
        close.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        close.setToolTip(self.tr("Close message"))
        close.setAccessibleName(self.tr("Close message"))
        close.clicked.connect(self.clear_error)
        self._error.row.addWidget(close)

        content = QVBoxLayout()
        content.setSpacing(0)
        content.addWidget(self.stack, 1)
        content.addWidget(self.release)
        content.addWidget(self.restart)
        content.addWidget(self._updating)
        content.addWidget(self._error)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(hairline(QFrame.Shape.VLine))
        layout.addLayout(content, 1)

        self.drop_target = QLabel(self.tr("Drop to import"), self)
        self.drop_target.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_target.setAutoFillBackground(True)
        self.drop_target.setBackgroundRole(QPalette.ColorRole.Highlight)
        self.drop_target.setForegroundRole(QPalette.ColorRole.HighlightedText)
        self.drop_target.hide()

        self.sidebar.currentRowChanged.connect(self._open)
        self.sidebar.setCurrentRow(0)

    def _open(self, row: int) -> None:
        self.stack.setCurrentIndex(row)
        self.stack.currentWidget().refresh()

    # Messages

    def show_error(self, error: object) -> None:
        self.error.setText(sentence(error))
        self._error.show()
        # Screen readers do not notice a label that appears.
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self.error, self.error.text()))

    def clear_error(self) -> None:
        self._error.hide()

    def update_karukan(self) -> None:
        """Finish an update that a newer TypeChan brings, without being asked."""

        def work() -> None:
            # Off the interface thread, because it asks Fcitx 5.
            if bundle.outdated() or setup.runs_old_karukan():
                self.updating.emit(True)
                setup.set_up()

        def done(_=None) -> None:
            self.updating.emit(False)
            self.stack.currentWidget().refresh()

        def failed(error) -> None:
            done()
            self.show_error(error)

        run(self, work, done, failed)

    def look_for_update(self) -> None:
        def done(release: update.Release | None) -> None:
            if release:
                self._release = release
                self.release.label.setText(self.tr("TypeChan {0} is out.").format(release.version))
                self.release.show()

        if update.appimage():
            # Without a network there is nothing the user should do.
            run(self, update.check, done, lambda error: None, read_only=True)

    def _update(self) -> None:
        def done(_) -> None:
            self.release.hide()
            if self.close():
                update.start_new()
            else:  # text that could not be saved is still in a field
                self.release.label.setText(self.tr("Open TypeChan again to finish the update."))
                self.update_button.hide()
                self.release.show()

        self.clear_error()
        run(
            self,
            lambda: update.install(self._release, self.downloaded.emit),
            done,
            button=self.update_button,
            busy=self.tr("Updating…"),
            read_only=True,  # it changes no settings, so they stay usable meanwhile
        )

    def needs_restart(self) -> None:
        self.restart.show()

    def _restart(self) -> None:
        run(
            self,
            setup.restart_fcitx,
            lambda _: self.restart.hide(),
            button=self.restart_button,
            busy=self.tr("Restarting…"),
        )

    # Skins

    def choose_skins(self, chosen) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, self.tr("Import skins"), filter=self.tr("Sogou skins (*.ssf)")
        )
        if names:
            chosen([Path(name) for name in names])

    def import_skins(self, files: list[Path]) -> None:
        self.sidebar.setCurrentRow(0)
        self.skins.import_files(files)

    def dragEnterEvent(self, event) -> None:
        if _skins_in(event):
            event.acceptProposedAction()
            self.drop_target.setGeometry(self.rect())
            self.drop_target.raise_()
            self.drop_target.show()

    def dragLeaveEvent(self, event) -> None:
        self.drop_target.hide()

    def dropEvent(self, event) -> None:
        self.drop_target.hide()
        event.acceptProposedAction()
        self.import_skins(_skins_in(event))

    def closeEvent(self, event) -> None:
        # Text being typed is saved when its field loses the focus.
        self.clear_error()
        if widget := QApplication.focusWidget():
            widget.clearFocus()
        # It could not be saved. Closing again leaves it.
        event.setAccepted(not self._error.isVisible())


class _Notice(QWidget):
    def __init__(self):
        super().__init__()
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.row = QHBoxLayout()
        self.row.setContentsMargins(MARGIN, UNIT, MARGIN, UNIT)
        self.row.setSpacing(UNIT)
        self.row.addWidget(self.label, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(hairline())
        layout.addLayout(self.row)
        self.hide()


def _skins_in(event) -> list[Path]:
    files = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
    return [file for file in files if file.suffix.lower() == ".ssf"]


def _use_own_input_method() -> None:
    """Qt in the AppImage lacks Fcitx 5's module, so Japanese could not be typed in this window."""
    plugins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
    if any(plugins.glob("platforminputcontexts/*fcitx*")):
        return
    # Not os.environ: doctor looks at the desktop's values there.
    os.unsetenv("QT_IM_MODULES")
    if desktop.kde_wayland() and desktop.kwin_uses_fcitx():
        os.unsetenv("QT_IM_MODULE")  # KWin offers Fcitx 5
    else:
        os.putenv("QT_IM_MODULE", "ibus")  # Fcitx 5 understands IBus apps too


def main(file: Path | None = None) -> int:
    _use_own_input_method()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("typechan")
    app.setApplicationDisplayName("TypeChan")
    app.setDesktopFileName("typechan")
    app.setWindowIcon(QIcon.fromTheme("input-keyboard"))
    window = MainWindow()
    window.show()
    window.update_karukan()
    window.look_for_update()
    if file:
        window.import_skins([file])
    return app.exec()
