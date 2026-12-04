import html
import re
from itertools import pairwise
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from typechan import doctor, paths, setup
from typechan.doctor import Result
from typechan.ui.common import MARGIN, UNIT, Disclosure, run, sentence

_VOICE_URL = "https://github.com/fcitx5-vinput/fcitx5-vinput#installation"


class SetupPage(QWidget):
    def __init__(self):
        super().__init__()
        self.check_button = QPushButton(self.tr("Check again"))
        self.check_button.clicked.connect(self.refresh)
        self.setup_button = QPushButton(self.tr("Set up"))
        self.setup_button.clicked.connect(self._set_up)
        self.setup_button.hide()
        self.summary = QLabel(self.tr("Everything works"))
        self.show_all = Disclosure(self.tr("Show all checks"))
        self.show_all.opened.connect(lambda on: self.rest.setVisible(on))
        self.problems, self.rest = QWidget(), QWidget()
        self.rest.hide()
        for part in (self.problems, self.rest):
            rows = QVBoxLayout(part)
            rows.setSpacing(3 * UNIT)
            rows.setContentsMargins(0, 0, 0, 0)

        content = QWidget()
        inner = QVBoxLayout(content)
        inner.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        inner.setSpacing(MARGIN)
        inner.addWidget(self.summary)
        inner.addWidget(self.problems)
        inner.addWidget(self.setup_button, alignment=Qt.AlignmentFlag.AlignLeft)
        inner.addWidget(self.show_all)
        inner.addWidget(self.rest)
        inner.addStretch()
        scroll = QScrollArea()
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.viewport().setAutoFillBackground(False)
        content.setAutoFillBackground(False)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(MARGIN, UNIT, MARGIN, MARGIN)
        bottom.addWidget(self.check_button)
        bottom.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(scroll, 1)
        layout.addLayout(bottom)
        self._results: list[Result] = []
        self._checking = False
        self._fill()

    def refresh(self) -> None:
        if self._checking:
            return
        self._checking = True

        def done(results: list[Result]) -> None:
            self._checking = False
            self._results = results
            self._fill()

        def failed(error) -> None:
            self._checking = False
            self.window().show_error(error)

        busy = self.tr("Checking…")
        run(self, doctor.run, done, failed, self.check_button, busy, read_only=True)

    def _fill(self) -> None:
        for part in (self.problems, self.rest):
            while item := part.layout().takeAt(0):
                item.widget().deleteLater()
        problems = [r for r in self._results if r.status in ("warn", "fail")]
        # One problem often makes other checks impossible, so those only count on their own.
        problems = problems or [r for r in self._results if r.status == "unknown"]
        self.summary.setVisible(bool(self._results) and not problems)
        self.problems.setVisible(bool(problems))
        self.check_button.setVisible(bool(problems) or not self._results)
        self.setup_button.setVisible(any(r.fix == doctor.SETUP for r in problems))
        self.show_all.setVisible(bool(self._results))
        for result in self._results:
            self._add_row(self.problems if result in problems else self.rest, result)
        self._add_voice()
        # Rows are newer than the buttons, so Tab would reach them last.
        order = [*_stops(self.problems), self.setup_button, self.show_all]
        order += [*_stops(self.rest), self.check_button]
        for before, after in pairwise(order):
            self.setTabOrder(before, after)

    def _add_row(self, part: QWidget, result: Result) -> None:
        fix = "" if result.fix == doctor.SETUP else result.fix
        if "typechan engine set" in fix:
            fix = self.tr("Choose a model under Engine")
        self._add(part, result.name, result.detail, fix)

    def _add_voice(self) -> None:
        # The addon file that fcitx5-vinput installs.
        if any((d / "addon/vinput.conf").is_file() for d in paths.fcitx_data_dirs()):
            self._add(self.rest, self.tr("Voice input"), self.tr("installed"))
        else:
            fix = self.tr("Install it: {0}").format(_VOICE_URL)
            self._add(self.rest, self.tr("Voice input"), self.tr("not installed, optional"), fix)

    def _add(self, part, name, detail, fix="") -> None:
        row = QWidget()
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(UNIT // 2)
        layout.addWidget(_text(detail, name))
        if fix:
            layout.addWidget(_text(sentence(fix)))
        part.layout().addWidget(row)

    def _set_up(self) -> None:
        def failed(error) -> None:
            self.window().show_error(error)
            self.refresh()  # some of it may have worked

        run(self, setup.set_up, lambda _: self.refresh(), failed, self.setup_button, self.tr("Setting up…"))


def _stops(part: QWidget) -> list[QWidget]:
    rows = (part.layout().itemAt(i).widget() for i in range(part.layout().count()))
    tab = Qt.FocusPolicy.TabFocus
    return [w for row in rows for w in row.findChildren(QWidget) if w.focusPolicy() & tab]


def _link(match: re.Match) -> str:
    url = match[0]
    label = url.split("#")[0].rstrip("/").rsplit("/", 1)[-1].replace("_", " ")
    return f'<a href="{url}" title="{url}">{label}</a>'


def _text(text: str, title: str = "") -> QLabel:
    """Wrapped text that can be copied, with short links and home folder paths."""
    text = text.replace(f"{Path.home()}/", "~/")
    linked = re.sub(r"https://[^\s&<>]*[^\s&<>.,;]", _link, html.escape(text))
    if title:
        linked = f"<b>{html.escape(title)}</b>&nbsp;&nbsp;{linked}"
        text = f"{title}: {text}"
    label = QLabel(linked)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setWordWrap(True)
    label.setOpenExternalLinks(True)
    label.setAccessibleName(text)
    flags = Qt.TextInteractionFlag
    links = flags.LinksAccessibleByMouse | flags.LinksAccessibleByKeyboard
    label.setTextInteractionFlags(flags.TextSelectableByMouse | links)
    if "<a " not in linked:
        label.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
    return label
