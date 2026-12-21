"""Packages page: read-only listing of installed packages."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...backends.base import Capability, PackageBackend
from ...core.errors import BackendError


class PackagesPage(QWidget):
    """Lists installed packages reported by the available backends.

    Installation, upgrades and removal are intentionally not offered here.
    """

    def __init__(self, backends: Sequence[PackageBackend], parent=None) -> None:
        super().__init__(parent)
        self._backends = list(backends)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        title = QLabel("Installed packages", self)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        note = QLabel(
            "Read-only view. Installing, upgrading and removing packages is not implemented yet.",
            self,
        )
        note.setObjectName("Hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        controls = QHBoxLayout()
        self._refresh_button = QPushButton("Load installed packages", self)
        self._refresh_button.clicked.connect(self.refresh)
        controls.addWidget(self._refresh_button)
        self._summary = QLabel("", self)
        self._summary.setObjectName("Hint")
        controls.addWidget(self._summary)
        controls.addStretch(1)
        layout.addLayout(controls)

        self._table = QTableWidget(0, 3, self)
        self._table.setHorizontalHeaderLabels(["Source", "Package", "Version"])
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._table, 1)

    def refresh(self) -> None:
        """Query every available backend. Only read-only commands are used."""
        packages = []
        problems: list[str] = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for backend in self._backends:
                if not backend.is_available() or not backend.supports(Capability.QUERY):
                    continue
                try:
                    packages.extend(backend.list_installed())
                except BackendError as exc:
                    problems.append(str(exc))
        finally:
            QApplication.restoreOverrideCursor()

        self._table.setRowCount(len(packages))
        for row, package in enumerate(packages):
            self._table.setItem(row, 0, QTableWidgetItem(package.backend.value))
            self._table.setItem(row, 1, QTableWidgetItem(package.name))
            self._table.setItem(row, 2, QTableWidgetItem(package.version))

        summary = f"{len(packages)} package(s) from {len(self._backends)} backend(s)"
        if problems:
            summary += " \u2014 " + "; ".join(problems)
        self._summary.setText(summary)
