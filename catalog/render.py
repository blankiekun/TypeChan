"""Import a skin and draw its preview. build.py runs this in a throwaway home.

    python catalog/render.py SKIN.ssf PREVIEW.png
"""

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QGuiApplication, QImage, QPainter

from typechan import TypeChanError, catalog, paths, skins
from typechan.ui.preview import ThemePreview


def render(skin: Path, out: Path) -> None:
    if not QFontDatabase.families(QFontDatabase.WritingSystem.Japanese):
        raise TypeChanError("previews need a Japanese font, and none is installed")
    theme = ThemePreview(paths.fcitx_themes_dir() / skins.install(skin), vertical=True)
    side = max(theme.size.width(), theme.size.height())
    # Twice the size looks sharp on high-DPI screens. A large photo may then be too many bytes.
    for wanted in (2, 1):
        scale = min(wanted, catalog.MAX_PREVIEW_SIDE / side)
        image = QImage((theme.size * scale).toSize(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.scale(scale, scale)
        theme.paint(p)
        p.end()
        if not image.save(str(out), "PNG"):
            raise TypeChanError("the preview cannot be written")
        if out.stat().st_size <= catalog.MAX_PREVIEW_BYTES:
            return
    raise TypeChanError("its preview is too large")


if __name__ == "__main__":
    app = QGuiApplication(sys.argv[:1])
    try:
        render(Path(sys.argv[1]), Path(sys.argv[2]))
    except TypeChanError as e:
        sys.exit(str(e))
