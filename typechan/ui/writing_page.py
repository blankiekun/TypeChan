import shlex

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QFormLayout,
    QFrame,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpacerItem,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from typechan import TypeChanError, paths, rewrite, translate
from typechan.ui.common import MARGIN, UNIT, attempt, run

# Names that Qt and Fcitx 5 write differently.
_KEYS = {
    "Ctrl": "Control",
    "Meta": "Super",
    "Space": "space",
    "Backspace": "BackSpace",
    "Ins": "Insert",
    "Del": "Delete",
    "PgUp": "Page_Up",
    "PgDown": "Page_Down",
}


def to_fcitx(keys: QKeySequence) -> str | None:
    """The hotkey as Fcitx 5 writes it, or None if it cannot be used."""
    parts = keys.toString(QKeySequence.SequenceFormat.PortableText).split("+")
    hotkey = "+".join(_KEYS.get(p, p) for p in parts)
    return hotkey if translate.HOTKEY.fullmatch(hotkey) else None


def from_fcitx(hotkey: str) -> QKeySequence:
    names = {fcitx: qt for qt, fcitx in _KEYS.items()}
    return QKeySequence("+".join(names.get(p, p) for p in hotkey.split("+")))


_OFF, _NANOGPT, _COMMAND = range(3)


class WritingPage(QWidget):
    def __init__(self):
        super().__init__()
        self.service = QComboBox()
        self.service.addItems([self.tr("Off"), "NanoGPT", self.tr("Own command")])
        self.service.activated.connect(self._choose_service)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setMinimumWidth(400)
        self.key.editingFinished.connect(self._save_nanogpt)
        link = QLabel(f'<a href="{rewrite.KEYS_URL}">{self.tr("Get a key")}</a>')
        link.setOpenExternalLinks(True)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                     | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)  # fmt: skip
        self.model = QLineEdit()
        self.model.setMinimumWidth(400)
        self.model.editingFinished.connect(self._save_nanogpt)
        self.thinking = QComboBox()
        for name, effort in zip(
            (self.tr("Off"), self.tr("Low"), self.tr("Medium"), self.tr("High")), rewrite.THINKING
        ):
            self.thinking.addItem(name, effort)
        self.thinking.setToolTip(self.tr("Better answers, but slower and more expensive."))
        self.thinking.activated.connect(self._save_nanogpt)
        self.rewrite_command = self._command_field(
            self.tr("It reads the request from standard input and prints the answer.")
        )
        self.rewrite_privacy = QLabel()
        self.rewrite_hotkey = self._hotkey_field()

        self.command = self._command_field(
            self.tr("It reads your text from standard input and prints the translation.")
        )
        self.command.setPlaceholderText(self.tr("Off"))
        privacy = QLabel(self.tr("Your text is sent to this command."))
        privacy.setToolTip(translate.PRIVACY)
        self.hotkey = self._hotkey_field()
        self.timeout = QSpinBox()
        self.timeout.setRange(translate.MIN_TIMEOUT, translate.MAX_TIMEOUT)
        self.timeout.setSuffix(self.tr(" seconds"))
        self.timeout.setKeyboardTracking(False)
        self.timeout.valueChanged.connect(self._save)
        self.missing = QLabel(self.tr("Press Set up on the Setup page to use this."))
        self.missing.setWordWrap(True)

        self.box = QWidget()
        self.form = form = QFormLayout(self.box)
        form.setContentsMargins(0, 0, 0, 0)
        form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.setHorizontalSpacing(MARGIN)
        form.setVerticalSpacing(UNIT)
        form.addRow(_heading(self.tr("Rewrite")))
        form.addRow(self.tr("Service"), self.service)
        form.addRow(self.tr("API key"), self.key)
        form.addRow("", link)
        form.addRow(self.tr("Model"), self.model)
        form.addRow(self.tr("Thinking"), self.thinking)
        form.addRow(self.tr("Command"), self.rewrite_command)
        form.addRow("", self.rewrite_privacy)
        form.addRow(self.tr("Hotkey"), self.rewrite_hotkey)
        form.addItem(QSpacerItem(0, UNIT))
        form.addRow(_heading(self.tr("Translate")))
        form.addRow(self.tr("Command"), self.command)
        form.addRow("", privacy)
        form.addRow(self.tr("Hotkey"), self.hotkey)
        form.addItem(QSpacerItem(0, UNIT))
        form.addRow(self.tr("Time limit"), self.timeout)
        self._nanogpt_rows = (self.key, link, self.model, self.thinking)
        content = QWidget()
        scroll = QScrollArea()
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.viewport().setAutoFillBackground(False)
        content.setAutoFillBackground(False)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        layout.setSpacing(MARGIN)
        layout.addWidget(self.missing)
        layout.addWidget(self.box)
        layout.addStretch()

    def _command_field(self, tip: str) -> QLineEdit:
        field = QLineEdit()
        field.setMinimumWidth(400)
        field.setToolTip(tip)
        field.editingFinished.connect(self._save)
        return field

    def _hotkey_field(self) -> QKeySequenceEdit:
        field = QKeySequenceEdit()
        field.setMaximumSequenceLength(1)
        field.setFixedWidth(176)
        field.editingFinished.connect(self._save)
        return field

    def refresh(self) -> None:
        self.missing.setVisible(
            not any((d / "addon/typechantranslate.conf").is_file() for d in paths.fcitx_data_dirs())
        )
        try:
            self._settings = settings = translate.load()
            self._nanogpt = nanogpt = rewrite.load()
        except TypeChanError as e:
            self.box.setEnabled(False)
            self.window().show_error(e)
            return
        self.box.setEnabled(True)
        self.command.setText(shlex.join(settings.command))
        self.key.setText(nanogpt["key"])
        self.model.setText(nanogpt["model"])
        self.thinking.setCurrentIndex(max(0, self.thinking.findData(nanogpt["thinking"])))
        own = settings.rewrite_command and not rewrite.uses_nanogpt(settings)
        self.rewrite_command.setText(shlex.join(settings.rewrite_command) if own else "")
        with QSignalBlocker(self.hotkey), QSignalBlocker(self.timeout):
            self.hotkey.setKeySequence(from_fcitx(settings.hotkeys[0]))
            self.rewrite_hotkey.setKeySequence(from_fcitx(settings.rewrite_hotkeys[0]))
            self.timeout.setValue(settings.timeout)
        self._show_service(
            _COMMAND if own else _NANOGPT if settings.rewrite_command else _OFF
        )

    def _show_service(self, service: int) -> None:
        self.service.setCurrentIndex(service)
        for row in self._nanogpt_rows:
            self.form.setRowVisible(row, service == _NANOGPT)
        self.form.setRowVisible(self.rewrite_command, service == _COMMAND)
        self.form.setRowVisible(self.rewrite_privacy, service != _OFF)
        self.form.setRowVisible(self.rewrite_hotkey, service != _OFF)
        self.rewrite_privacy.setText(
            self.tr("Your text is sent to nano-gpt.com.")
            if service == _NANOGPT
            else self.tr("Your text is sent to this command.")
        )
        if service == _NANOGPT and not self.model.completer():
            # Without the list, the name can still be typed.
            run(self, rewrite.models, self._suggest, lambda _: None, read_only=True)

    def _suggest(self, models: list[str]) -> None:
        completer = QCompleter(models, self.model)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.model.setCompleter(completer)

    def _choose_service(self, service: int) -> None:
        self._show_service(service)
        if service == _NANOGPT and self._nanogpt["key"]:
            self._use_nanogpt()
        elif service == _NANOGPT:
            self.key.setFocus()
        elif service == _COMMAND:
            self.rewrite_command.setFocus()
        elif attempt(self, lambda: rewrite.use([])):
            self.refresh()

    def _save_nanogpt(self) -> None:
        new = (self.key.text().strip(), self.model.text().strip(), self.thinking.currentData())
        old = tuple(self._nanogpt[name] for name in ("key", "model", "thinking"))
        if self.service.currentIndex() == _NANOGPT and new[0] and new != old:
            self._use_nanogpt()

    def _use_nanogpt(self) -> None:
        values = self.key.text(), self.model.text(), self.thinking.currentData()
        if attempt(self, lambda: rewrite.use_nanogpt(*values)):
            self.refresh()

    def _save(self) -> None:
        old = self._settings
        commands, hotkeys = [], []
        own = self.service.currentIndex() == _COMMAND and self.rewrite_command.text()
        for field, command in (
            (self.command, old.command),
            (self.rewrite_command if own else None, old.rewrite_command),
        ):
            if field and field.text() != shlex.join(command):
                try:
                    command = shlex.split(field.text())
                except ValueError:
                    self.window().show_error(self.tr("A quote in the command is not closed"))
                    return
            commands.append(command)
        for field, keys in (
            (self.hotkey, old.hotkeys), (self.rewrite_hotkey, old.rewrite_hotkeys)
        ):  # fmt: skip
            typed = field.keySequence()
            if typed.isEmpty():
                field.setKeySequence(from_fcitx(keys[0]))
            elif typed != from_fcitx(keys[0]):
                hotkey = to_fcitx(typed)
                if hotkey is None:
                    self.window().show_error(
                        self.tr("This hotkey cannot be used. Combine Ctrl, Alt or Meta with a letter")
                    )
                    return
                keys = [hotkey, *keys[1:]]
            hotkeys.append(keys)
        new = translate.Settings(commands[0], self.timeout.value(), hotkeys[0], commands[1], hotkeys[1])
        if new == old:
            return
        if attempt(self, lambda: translate.save(new)):
            self.refresh()  # the command now has its full path
            if hotkeys != [old.hotkeys, old.rewrite_hotkeys]:
                self.window().needs_restart()


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label
