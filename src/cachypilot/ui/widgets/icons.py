"""Small native line icons shared by the rail and dashboard."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygon

_PATHS = {
    "logo": "3 12 8 3 20 3 16 10 9 10 5 18 13 18 16 13 21 13 17 21 2 21 3 12",
    "Dashboard": "3 3 10 3 10 10 3 10 3 3;14 3 21 3 21 10 14 10 14 3;"
    "3 14 10 14 10 21 3 21 3 14;14 14 21 14 21 21 14 21 14 14",
    "Packages": "3 7 12 2 21 7 21 17 12 22 3 17 3 7 12 12 21 7;12 12 12 22;7 5 16 10",
    "History": "3 10 5 6 9 3 15 3 20 7 21 13 18 19 12 21 7 20 4 17;3 4 3 10 9 10;12 7 12 12 16 14",
    "total": "12 3 12 15;6 9 12 15 18 9;3 16 3 21 21 21 21 16",
    "pacman": "2 21 12 2 22 21 15 17 12 12 9 17 2 21",
    "aur": "2 7 12 2 22 7 12 12 2 7;2 12 12 17 22 12;2 17 12 22 22 17",
    "flatpak": "12 2 22 12 12 22 2 12 12 2;7 12 12 7 17 12 12 17 7 12",
    "activity": "4 20 4 12;10 20 10 4;16 20 16 9;22 20 22 2",
    "attention": "14 2 4 14 11 14 10 22 20 9 13 9 14 2",
    "system": "2 4 22 4 22 17 2 17 2 4;12 17 12 21;7 21 17 21",
}


def line_icon(name: str, color: str = "#aac7ff", size: int = 18) -> QPixmap:
    image = QPixmap(size * 2, size * 2)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 12, size / 12)
        pen = QPen(QColor(color))
        pen.setWidthF(1.7)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        for path in _PATHS[name].split(";"):
            points = iter(map(int, path.split()))
            p.drawPolyline(QPolygon([QPoint(x, y) for x, y in zip(points, points, strict=True)]))
    image.setDevicePixelRatio(2)
    return image
