"""Small read-only information card."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout

PLACEHOLDER = "\u2014"


class StatusCard(QFrame):
    """Displays a labelled value."""

    def __init__(self, title: str, value: str = PLACEHOLDER, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("StatusCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)

        self._title = QLabel(title.upper(), self)
        self._title.setObjectName("CardTitle")

        self._value = QLabel(value, self)
        self._value.setObjectName("CardValue")
        self._value.setWordWrap(True)
        self._value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        layout.addWidget(self._title)
        layout.addWidget(self._value)

    def set_value(self, value: str) -> None:
        self._value.setText(value or PLACEHOLDER)

    def value(self) -> str:
        return self._value.text()
