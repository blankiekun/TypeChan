"""The grid of skin previews."""

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QFrame,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionFocusRect,
    QStyleOptionViewItem,
)

from typechan.ui.common import UNIT
from typechan.ui.preview import Picture, ThemePreview

_MIN_WIDTH = 232
_PICTURE_HEIGHT = 208


@dataclass
class Tile:
    name: str
    data: object
    preview: ThemePreview | Picture | None = None
    author: str = ""
    active: bool = False


class Grid(QListWidget):
    used = Signal(object)  # the Tile that was double-clicked or had Enter pressed on it
    wanted = Signal(object)  # a Tile without a preview came into view

    def __init__(self, name: str, footer: int = 0):
        """footer is the height of a free strip under each name."""
        super().__init__()
        self._footer = footer
        self.setAccessibleName(name)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.viewport().setAutoFillBackground(False)
        self.setMouseTracking(True)
        self.setItemDelegate(_Delegate(self))
        self.itemDoubleClicked.connect(lambda item: self.used.emit(self.tile(item)))

    def show_tiles(self, tiles: list[Tile], select: object = None) -> None:
        """Replace everything. Keeps the selected one selected, or selects the one with this data."""
        old = self.selected()
        select = select or (old and old.data)
        scroll = self.verticalScrollBar().value()
        self.clear()
        for tile in tiles:
            item = QListWidgetItem(tile.name, self)
            item.setData(Qt.ItemDataRole.UserRole, tile)
            item.setToolTip(self.tr("Approximate preview"))
            if tile.active:
                item.setData(
                    Qt.ItemDataRole.AccessibleTextRole, self.tr("{0}, in use").format(tile.name)
                )
        self.doItemsLayout()
        self.verticalScrollBar().setValue(scroll)
        for i, tile in enumerate(tiles):
            if tile.data == select:
                self.setCurrentRow(i)

    def tile(self, item: QListWidgetItem) -> Tile:
        return item.data(Qt.ItemDataRole.UserRole)

    def selected(self) -> Tile | None:
        items = self.selectedItems()
        return self.tile(items[0]) if items else None

    def cell(self) -> QSize:
        # As if the scroll bar were always there, or showing it could change the layout.
        bar = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, self)
        width = max(self.width() - bar - UNIT, _MIN_WIDTH)
        lines = 2 if self._footer else 1
        height = _PICTURE_HEIGHT + lines * self.fontMetrics().height() + self._footer + 4 * UNIT
        return QSize(width // (width // _MIN_WIDTH), height)

    def resizeEvent(self, event) -> None:
        self.setGridSize(self.cell())
        super().resizeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        tile = self.selected()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and tile:
            self.used.emit(tile)
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        # Otherwise reaching the grid with Tab shows no focus.
        if self.count() and not self.selectedItems() and event.reason() != Qt.FocusReason.MouseFocusReason:
            self.setCurrentRow(max(self.currentRow(), 0))


class _Delegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:
        return self.parent().cell()

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index) -> None:
        grid: Grid = self.parent()
        tile: Tile = index.data(Qt.ItemDataRole.UserRole)
        palette, style = option.palette, grid.style()
        cell = option.rect.adjusted(UNIT, UNIT, -UNIT, -UNIT)
        picture = QRect(cell.left(), cell.top(), cell.width(), _PICTURE_HEIGHT)
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)

        if tile.preview is None:
            grid.wanted.emit(tile)
        elif not tile.preview.size.isEmpty():
            self._preview(p, tile, QRectF(picture).adjusted(UNIT, UNIT, -UNIT, -UNIT), palette)

        line = option.fontMetrics.height()
        name = option.fontMetrics.elidedText(tile.name, Qt.TextElideMode.ElideRight, cell.width() - 2 * UNIT)
        width = option.fontMetrics.horizontalAdvance(name) + 2 * UNIT
        label = QRect(cell.center().x() - width // 2, picture.bottom() + 1, width, line + UNIT // 2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            # Only behind the name, so the skin keeps its own surroundings.
            panel = QStyleOptionViewItem(option)
            panel.rect = label
            panel.state &= ~QStyle.StateFlag.State_MouseOver
            style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, panel, p, grid)
            if option.state & QStyle.StateFlag.State_HasFocus:
                focus = QStyleOptionFocusRect()
                focus.rect, focus.palette, focus.state = label, palette, option.state
                style.drawPrimitive(QStyle.PrimitiveElement.PE_FrameFocusRect, focus, p, grid)
        center = Qt.AlignmentFlag.AlignCenter
        p.setFont(option.font)
        group = palette.currentColorGroup()
        if not grid.hasFocus():
            group = QPalette.ColorGroup.Inactive
        role = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.WindowText
        p.setPen(palette.color(group, role))
        p.drawText(label, center, name)
        if tile.author:
            p.setPen(palette.color(QPalette.ColorRole.PlaceholderText))
            below = QRect(cell.left(), label.bottom() + 1, cell.width(), line)
            author = option.fontMetrics.elidedText(
                tile.author, Qt.TextElideMode.ElideRight, cell.width()
            )
            p.drawText(below, center, author)
        p.restore()

    def _preview(self, p: QPainter, tile: Tile, area: QRectF, palette: QPalette) -> None:
        size = tile.preview.size
        scale = min(1.0, area.width() / size.width(), area.height() / size.height())
        box = QRectF(0, 0, size.width() * scale, size.height() * scale)
        box.moveCenter(area.center())
        p.save()
        p.translate(box.topLeft())
        p.scale(scale, scale)
        tile.preview.paint(p)
        p.restore()
        if not tile.active:
            return
        accent = palette.color(QPalette.ColorRole.Accent)
        p.setPen(QPen(accent, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        outline = box.adjusted(-4, -4, 4, 4)
        p.drawRoundedRect(outline, 4, 4)
        corner = outline.topRight()
        p.setBrush(accent)
        p.drawEllipse(corner, 8, 8)
        mark = QPen(palette.color(QPalette.ColorRole.HighlightedText), 2)
        mark.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(mark)
        p.drawPolyline([corner + QPointF(x, y) for x, y in ((-4, 0), (-1, 3), (4, -3))])
