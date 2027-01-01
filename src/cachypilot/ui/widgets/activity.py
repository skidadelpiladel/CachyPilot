"""Bounded, read-only visualizations for the dashboard."""

from __future__ import annotations

from datetime import datetime
from math import ceil

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSizePolicy, QWidget

from ...core.models import BackendKind
from ...database.store import CheckHistoryEntry, CheckOutcome
from ...updates import UpdateCheckResult

SOURCE_COLORS = {
    BackendKind.PACMAN: "#669aff",
    BackendKind.AUR: "#b597ff",
    BackendKind.FLATPAK: "#58d9c3",
}


def source_shares(result: UpdateCheckResult | None) -> dict[BackendKind, int]:
    """Only compare a complete, consistent set of known counts."""
    if not result or not result.total:
        return {}
    counts = {}
    for kind in SOURCE_COLORS:
        status = result.status_for(kind)
        if not status or not status.ok or getattr(status, "partial", False):
            return {}
        counts[kind] = status.update_count
    return counts if sum(counts.values()) == result.total else {}


def share_ring(counts: dict[BackendKind, int]) -> QPixmap:
    ring = QPixmap(96, 96)
    ring.fill(Qt.GlobalColor.transparent)
    total = sum(counts.values())
    start = 90 * 16
    with QPainter(ring) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for count, color in zip(counts.values(), ("#163579", "#6442ad", "#087366"), strict=True):
            span = round(360 * 16 * count / total)
            painter.setPen(QPen(QColor(color), 13))
            painter.drawArc(8, 8, 80, 80, start, -span)
            start -= span
    ring.setDevicePixelRatio(2)
    return ring


class ActivityChart(QWidget):
    """Plot up to eight saved checks, never substituting zero for a missing result."""

    selected = Signal(str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.entries: tuple[CheckHistoryEntry, ...] = ()
        self.setAccessibleName("Updates found by date, oldest first")
        self.setMinimumSize(320, 142)
        self._columns = QHBoxLayout(self)
        self._columns.setContentsMargins(36, 0, 0, 20)
        self._columns.setSpacing(0)

    def set_entries(self, entries: tuple[CheckHistoryEntry, ...]) -> None:
        while self._columns.count():
            button = self._columns.takeAt(0).widget()
            button.hide()
            button.deleteLater()
        self.entries = entries[::-1]
        for entry in self.entries:
            stamp = datetime.fromisoformat(entry.started_at).astimezone()
            outcome = "incomplete" if entry.outcome is CheckOutcome.RUNNING else entry.outcome.value
            label = f"Open saved check: {stamp:%Y-%m-%d %H:%M:%S} · {outcome}"
            if entry.outcome is CheckOutcome.SUCCESS:
                label += f" · {entry.total_updates} updates found"
            button = QPushButton()
            button.setObjectName("ActivityColumn")
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            button.clicked.connect(lambda checked=False, key=entry.run_id: self.selected.emit(key))
            self._columns.addWidget(button, 1)
        self.setVisible(len(entries) >= 2)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        if not self.entries:
            return
        with QPainter(self) as p:
            font = p.font()
            font.setPixelSize(11)
            p.setFont(font)
            left, top, base = 36, 22, self.height() - 49
            pitch = (self.width() - left) / len(self.entries)
            peak = max(
                (e.total_updates for e in self.entries if e.outcome is CheckOutcome.SUCCESS),
                default=0,
            )
            step = max(1, ceil(peak / 3))
            scale = (base - top) / (3 * step)
            center = Qt.AlignmentFlag.AlignCenter
            for tick in range(4):
                y = base - tick * step * scale
                p.setPen(QColor("#a5b2cc"))
                p.drawText(QRectF(0, y - 9, left - 4, 18), center, str(tick * step))
                p.setPen(QPen(QColor("#343c50"), 1, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(left, y), QPointF(self.width(), y))

            for i, entry in enumerate(self.entries):
                x = left + (i + 0.5) * pitch
                stamp = datetime.fromisoformat(entry.started_at).astimezone()
                p.setPen(QColor("#bbc6dd"))
                p.drawText(QRectF(x - 23, base + 10, 46, 17), center, stamp.strftime("%d %b"))
                if entry.outcome is not CheckOutcome.SUCCESS:
                    partial = entry.outcome is CheckOutcome.PARTIAL
                    p.setPen(QColor("#ffc77b" if partial else "#ff949f"))
                    p.drawText(
                        QRectF(x - 10, base - 3, 20, 18), center, "●" if partial else "\u00d7"
                    )
                    continue
                # Bound tile count independently of the package count.
                rows = min(3 * step, max(1, (base - top) // 5))
                height = (base - top) / rows
                width = min(48, pitch * 0.68)
                columns = max(1, int(width / 6))
                bar_top = base - entry.total_updates * scale
                for row in range(rows):
                    y = base - (row + 1) * height
                    for col in range(columns):
                        tile = QRectF(
                            x - width / 2 + col * width / columns,
                            y,
                            width / columns - 1,
                            height - 1,
                        )
                        p.fillRect(tile, QColor("#283145"))
                        if tile.bottom() > bar_top:
                            tile.setTop(max(y, bar_top))
                            color = "#96baff" if i == len(self.entries) - 1 else "#568fff"
                            p.fillRect(tile, QColor(color))
                label = QRectF(x - 18, bar_top - 18, 36, 17)
                p.fillRect(label, QColor("#171a24"))
                p.setPen(QColor("#eef3ff"))
                p.drawText(label, center, str(entry.total_updates))
            for x, color, label in (
                (0, "#96baff", "■ Complete"),
                (90, "#ffc77b", "● Partial"),
                (160, "#ff949f", "\u00d7 Failed or incomplete"),
            ):
                p.setPen(QColor(color))
                p.drawText(x, self.height() - 3, label)
