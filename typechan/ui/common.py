"""Small pieces every page uses."""

import contextlib
import threading
import traceback
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QLabel,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from typechan import TypeChanError

UNIT = 8
MARGIN = 2 * UNIT

# The modules read a file, change it and write it back, so only one change may run at a time.
_changing = threading.Lock()


class _Task(QObject):
    finished = Signal(object, object)

    def __init__(self, owner: QWidget, work, done, failed, button, read_only):
        super().__init__(owner)
        self._work, self._done, self._failed = work, done, failed
        self._button, self._lock = button, contextlib.nullcontext() if read_only else _changing
        # Queued, so the rest runs on the interface thread.
        self.finished.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        # Python waits for a change to finish when the app closes, but not for reading.
        threading.Thread(target=self._run, daemon=read_only).start()

    def _run(self) -> None:
        result = error = None
        try:
            with self._lock:
                result = self._work()
        except Exception as e:
            error = e
        with contextlib.suppress(RuntimeError):  # the window is gone
            self.finished.emit(result, error)

    def _finish(self, result, error) -> None:
        if self._button:
            button, text, focus = self._button
            # The page may have replaced its buttons in the meantime.
            if isValid(button):
                button.setText(text)
                button.setEnabled(True)
            if focus and isValid(focus) and isValid(button) and QApplication.focusWidget() in (None, focus):
                button.setFocus()
        self.deleteLater()
        if error and not isinstance(error, TypeChanError):
            traceback.print_exception(error)
            error = TypeChanError(f"unexpected error: {error}")
        if error:
            self._failed(error)
        elif self._done:
            self._done(result)


def run(
    owner: QWidget,
    work: Callable[[], object],
    done: Callable[[object], None] | None = None,
    failed: Callable[[TypeChanError], None] | None = None,
    button: QAbstractButton | None = None,
    busy: str = "",
    read_only: bool = False,
) -> None:
    """Do work on another thread, then call done or failed on this one.

    Until then, button is disabled and reads busy. Without failed, the window shows the error.
    """
    if not read_only:
        owner.window().clear_error()
    state = None
    if button:
        had_focus, text = button.hasFocus(), button.text()
        button.setText(busy)
        button.setEnabled(False)  # moves the focus on
        state = button, text, QApplication.focusWidget() or button if had_focus else None
    _Task(owner, work, done, failed or owner.window().show_error, state, read_only)


def attempt(owner: QWidget, work: Callable[[], object]) -> bool:
    """Do something quick here. The window shows the error if it fails."""
    owner.window().clear_error()
    try:
        with _changing:
            work()
        return True
    except TypeChanError as e:
        owner.window().show_error(e)
        return False


def sentence(text: object) -> str:
    """The modules write messages for one line of a terminal."""
    text = " ".join(str(text).split())
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".")


def confirm(owner: QWidget, question: str, consequence: str, action: str, cancel: str) -> bool:
    box = QMessageBox(QMessageBox.Icon.NoIcon, owner.window().windowTitle(), question, parent=owner)
    box.setTextFormat(Qt.TextFormat.PlainText)  # it holds names from skins
    box.setInformativeText(consequence)
    yes = box.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(box.addButton(cancel, QMessageBox.ButtonRole.RejectRole))
    box.exec()
    return box.clickedButton() is yes


def hairline(shape: QFrame.Shape = QFrame.Shape.HLine) -> QFrame:
    line = QFrame()
    line.setFrameStyle(shape | QFrame.Shadow.Sunken)
    return line


class Empty(QWidget):
    """A few words and the button that helps."""

    def __init__(self, text: str, action: str, clicked: Callable[[], object]):
        super().__init__()
        self.button = QPushButton(action)
        self.button.clicked.connect(lambda: clicked())
        layout = QVBoxLayout(self)
        layout.setSpacing(UNIT)
        layout.addStretch()
        layout.addWidget(QLabel(text), alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.button, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()


class Disclosure(QToolButton):
    """A heading that shows or hides what follows it."""

    opened = Signal(bool)

    def __init__(self, text: str):
        super().__init__()
        # Not checkable, because that looks like a pressed button.
        self.is_open = False
        self.setText(text)
        self.setAutoRaise(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setArrowType(Qt.ArrowType.RightArrow)
        self.setAccessibleDescription(self.tr("Collapsed"))
        self.clicked.connect(self._toggle)

    def _toggle(self) -> None:
        self.is_open = not self.is_open
        arrows = Qt.ArrowType
        self.setArrowType(arrows.DownArrow if self.is_open else arrows.RightArrow)
        self.setAccessibleDescription(self.tr("Expanded") if self.is_open else self.tr("Collapsed"))
        self.opened.emit(self.is_open)
