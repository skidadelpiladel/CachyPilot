"""Dashboard: host identity and package source availability."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...backends.base import PackageBackend
from ...system.info import SystemInfo, detect_system_info
from ..widgets.status_card import StatusCard


class DashboardPage(QWidget):
    """Read-only overview of the system and the supported package sources."""

    def __init__(
        self,
        backends: Sequence[PackageBackend],
        *,
        system_info: SystemInfo | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._backends = list(backends)
        self._system_info = system_info

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(18)

        title = QLabel("System overview", self)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        cards = QGridLayout()
        cards.setSpacing(12)
        self._distro_card = StatusCard("Distribution", parent=self)
        self._kernel_card = StatusCard("Kernel", parent=self)
        self._host_card = StatusCard("Hostname", parent=self)
        self._arch_card = StatusCard("Architecture", parent=self)
        cards.addWidget(self._distro_card, 0, 0)
        cards.addWidget(self._kernel_card, 0, 1)
        cards.addWidget(self._host_card, 1, 0)
        cards.addWidget(self._arch_card, 1, 1)
        layout.addLayout(cards)

        sources = QGroupBox("Package sources", self)
        sources_layout = QVBoxLayout(sources)
        sources_layout.setSpacing(6)
        self._source_labels: dict[object, QLabel] = {}
        for backend in self._backends:
            label = QLabel(self)
            label.setObjectName("SourceRow")
            label.setWordWrap(True)
            self._source_labels[backend.kind] = label
            sources_layout.addWidget(label)
        layout.addWidget(sources)

        actions = QHBoxLayout()
        refresh = QPushButton("Refresh", self)
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addStretch(1)

        self.refresh()

    def refresh(self) -> None:
        self._system_info = detect_system_info()
        info = self._system_info
        self._distro_card.set_value(info.distro_label)
        self._kernel_card.set_value(info.kernel)
        self._host_card.set_value(info.hostname)
        self._arch_card.set_value(info.architecture)

        for backend in self._backends:
            label = self._source_labels[backend.kind]
            status = backend.status()
            if status.available:
                version = f" \u2014 {status.version}" if status.version else ""
                detail = f" ({status.detail})" if status.detail else ""
                label.setText(f"{backend.kind.value}: available{version}{detail}")
            else:
                detail = f" ({status.detail})" if status.detail else ""
                label.setText(f"{backend.kind.value}: not available{detail}")
