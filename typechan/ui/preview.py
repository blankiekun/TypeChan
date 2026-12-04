"""Draws a theme the way Fcitx 5's classic UI lays it out (inputwindow.cpp, theme.cpp).

Only the keys ssf.py writes are read, and there are no candidate numbers or page buttons.
"""

import configparser
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSizeF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

READING = "きょう"
CANDIDATES = ("今日", "京", "教", "強")


class Picture:
    """A finished image, as catalogs have them."""

    def __init__(self, png: bytes):
        self._image = QImage.fromData(png, "PNG")
        self.size = QSizeF(self._image.size())

    def paint(self, p: QPainter) -> None:
        p.drawImage(QPointF(), self._image)


class ThemePreview:
    def __init__(self, theme: Path, vertical: bool):
        self._conf = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            self._conf.read(theme / "theme.conf", encoding="utf-8")
        except (configparser.Error, UnicodeDecodeError):
            pass  # A damaged theme must still be listed, so that it can be removed.
        self._background = QImage(str(theme / "panel.png"))
        self._highlight = QImage(str(theme / "highlight.png"))
        self._vertical = vertical

        # Fcitx 5's default font. The second one gives Japanese shapes where the first has no kanji.
        self._font = QFont(["Sans", "Noto Sans CJK JP"], 10)
        metrics = QFontMetricsF(self._font)
        self._ascent, line = metrics.ascent(), metrics.ascent() + metrics.descent()

        content, text = self._margin("ContentMargin"), self._margin("TextMargin")
        x, y = content[0] + text[0], content[1] + text[1]
        self._lines = [(READING, QRectF(x, y, metrics.horizontalAdvance(READING), line))]
        step = text[1] + line + text[3]
        y += step
        for word in CANDIDATES:
            width = metrics.horizontalAdvance(word)
            self._lines.append((word, QRectF(x, y, width, line)))
            if vertical:
                y += step
            else:
                x += width + text[2] + text[0]
        right = max(rect.right() for _, rect in self._lines) + text[2] + content[2]
        bottom = self._lines[-1][1].bottom() + text[3] + content[3]
        self.size = QSizeF(right, bottom)
        self._inner_right = right - content[2] - text[2]

    def paint(self, p: QPainter) -> None:
        margin = self._margin("Background/Margin")
        _nine_slice(p, self._background, QRectF(QPointF(), self.size), margin)
        first = QRectF(self._lines[1][1])
        if self._vertical:
            first.setRight(self._inner_right)
        margin = self._margin("Highlight/Margin")
        around = first.adjusted(-margin[0], -margin[1], margin[2], margin[3])
        _nine_slice(p, self._highlight, around, margin)

        p.setFont(self._font)
        colors = ["HighlightColor", "HighlightCandidateColor"] + ["NormalColor"] * len(CANDIDATES)
        for (text, rect), color in zip(self._lines, colors):
            p.setPen(QColor(self._conf.get("InputPanel", color, fallback="#000000")))
            p.drawText(QPointF(rect.left(), rect.top() + self._ascent), text)

    def _margin(self, name: str) -> tuple[int, ...]:
        """Left, top, right, bottom."""
        try:
            return tuple(
                max(0, self._conf.getint(f"InputPanel/{name}", side, fallback=0))
                for side in ("Left", "Top", "Right", "Bottom")
            )
        except ValueError:
            return (0, 0, 0, 0)


def _nine_slice(p: QPainter, image: QImage, target: QRectF, margin: tuple[int, ...]) -> None:
    """Keep the corners and stretch the rest."""
    left, top, right, bottom = margin
    w, h = image.width(), image.height()
    device = p.deviceTransform()

    def edges(start: float, end: float, before: int, after: int, scale: float, shift: float):
        # On whole pixels, or the parts would show gaps between them.
        for edge in (start, start + before, end - after, end):
            yield (round(edge * scale + shift) - shift) / scale

    xs = list(edges(target.left(), target.right(), left, right, device.m11(), device.dx()))
    ys = list(edges(target.top(), target.bottom(), top, bottom, device.m22(), device.dy()))
    from_x, from_y = (0, left, w - right, w), (0, top, h - bottom, h)
    for i in range(3):
        for j in range(3):
            to = QRectF(QPointF(xs[i], ys[j]), QPointF(xs[i + 1], ys[j + 1]))
            part = QRectF(QPointF(from_x[i], from_y[j]), QPointF(from_x[i + 1], from_y[j + 1]))
            if to.isValid() and part.isValid():
                p.drawImage(to, image, part)
