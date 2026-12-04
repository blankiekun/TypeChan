from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLineEdit,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from typechan import TypeChanError, engine
from typechan.ui.common import MARGIN, UNIT, Disclosure, attempt


class EnginePage(QWidget):
    def __init__(self):
        super().__init__()
        self._widgets = {
            "live_conversion": QCheckBox(self.tr("Convert while typing")),
            "persona": QLineEdit(),
            "punctuation": QComboBox(),
            "use_context": QCheckBox(self.tr("Use nearby text")),
            "context_chars": QSpinBox(),
            "strategy": QComboBox(),
            "model": QComboBox(),
            "light_model": QComboBox(),
        }
        w = self._widgets
        w["persona"].setMinimumWidth(320)
        w["persona"].setToolTip(self.tr("What you write about. Only the last 25 characters are used."))
        w["context_chars"].setRange(0, 1000)
        w["context_chars"].setSuffix(self.tr(" characters"))
        w["context_chars"].setKeyboardTracking(False)
        w["context_chars"].setToolTip(self.tr("Text before the cursor that guides the conversion"))
        for choice in engine.SETTINGS["punctuation"].choices:
            w["punctuation"].addItem("  ".join(choice), choice)
        for choice, text in (
            ("adaptive", self.tr("Automatic")),
            ("light", self.tr("Fast")),
            ("main", self.tr("Accurate")),
        ):
            w["strategy"].addItem(text, choice)

        self.advanced = Disclosure(self.tr("Advanced"))
        self.form = QFormLayout()
        self.form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        self.form.setHorizontalSpacing(MARGIN)
        self.form.setVerticalSpacing(UNIT)
        self.form.addRow(w["live_conversion"])
        self.form.addRow(self.tr("Punctuation"), w["punctuation"])
        self.form.addRow(self.tr("Your topics"), w["persona"])
        self.form.addRow(self.advanced)
        self.form.addRow(w["use_context"])
        self.form.addRow(self.tr("Text length"), w["context_chars"])
        self.form.addRow(self.tr("Conversion"), w["strategy"])
        self.form.addRow(self.tr("Accurate model"), w["model"])
        self.form.addRow(self.tr("Fast model"), w["light_model"])
        self.advanced.opened.connect(self._show_advanced)
        self._show_advanced(False)
        self.box = QWidget()
        self.box.setLayout(self.form)
        self.form.setContentsMargins(0, 0, 0, 0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        layout.addWidget(self.box)
        layout.addStretch()

        # Signals that only the user causes, except for the spin box.
        for name, widget in w.items():
            if isinstance(widget, QCheckBox):
                widget.clicked.connect(lambda on, n=name: self._set(n, on))
            elif isinstance(widget, QComboBox):
                widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
                widget.activated.connect(lambda _, n=name, b=widget: self._set(n, b.currentData()))
            elif isinstance(widget, QSpinBox):
                widget.valueChanged.connect(lambda value, n=name: self._set(n, value))
            else:
                widget.editingFinished.connect(lambda n=name, e=widget: self._set(n, e.text()))

    def _show_advanced(self, shown: bool) -> None:
        row, _ = self.form.getWidgetPosition(self.advanced)
        for i in range(row + 1, self.form.rowCount()):
            self.form.setRowVisible(i, shown)

    def refresh(self) -> None:
        try:
            self._values = engine.get_all()
            models = engine.models()
        except TypeChanError as e:
            self.box.setEnabled(False)
            self.window().show_error(e)
            return
        self.box.setEnabled(True)
        for name in ("model", "light_model"):
            self._widgets[name].clear()
            for model in models:
                self._widgets[name].addItem(model, model)
        for name, widget in self._widgets.items():
            value = self._values[name]
            if type(value) is not type(engine.SETTINGS[name].default):
                # Setup reports it. Choosing anything here corrects it.
                value = engine.SETTINGS[name].default
            with QSignalBlocker(widget):
                if isinstance(widget, QCheckBox):
                    widget.setChecked(value)
                elif isinstance(widget, QSpinBox):
                    widget.setRange(0, max(1000, min(value, 2**31 - 1)))
                    widget.setValue(min(max(value, 0), 2**31 - 1))
                elif isinstance(widget, QComboBox):
                    widget.setCurrentIndex(widget.findData(value))
                else:
                    widget.setText(value)
        self._widgets["context_chars"].setEnabled(self._widgets["use_context"].isChecked())

    def _set(self, name: str, value: object) -> None:
        if value == self._values[name]:
            return
        if attempt(self, lambda: engine.set(name, value)):
            self._values[name] = value
            self._widgets["context_chars"].setEnabled(self._widgets["use_context"].isChecked())
            self.window().needs_restart()
        elif not isinstance(self._widgets[name], QLineEdit):  # keep what was typed
            error = self.window().error.text()
            self.refresh()
            self.window().show_error(error)
