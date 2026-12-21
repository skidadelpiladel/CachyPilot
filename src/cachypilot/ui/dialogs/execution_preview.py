"""GUI preview for the simulated execution backend.

This dialog is a dry-run only. It is hard-wired to
:class:`SimulatedExecutionBackend` and offers no command input; real package
execution is not implemented.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...backends.base import PackageBackend
from ...execution import (
    SIMULATION_SCENARIOS,
    ExecutionProgress,
    ExecutionRequest,
    ExecutionResult,
    ExecutionService,
    ProcessInspector,
    ProcProcessInspector,
    SimulatedExecutionBackend,
)
from ...transactions import TransactionPlan
from ...updates.manager import UpdateCheckResult
from ..workers import ExecutionWorker

SCENARIO_LABELS: tuple[tuple[str, str], ...] = (
    ("Simulated success", "success"),
    ("Simulated failure", "failure"),
    ("Simulated cancellation", "cancelled"),
)


class ExecutionPreviewDialog(QDialog):
    """Runs the simulated backend with explicit confirmation and progress UI."""

    def __init__(
        self,
        plan: TransactionPlan,
        result: UpdateCheckResult,
        backends: Sequence[PackageBackend],
        parent: QWidget | None = None,
        *,
        process_inspector: ProcessInspector | None = None,
        clock: Callable[[], datetime] | None = None,
        delay: float = 0.01,
    ) -> None:
        super().__init__(parent)
        self._plan = plan
        self._result = result
        self._backends = tuple(backends)
        self._inspector = process_inspector or ProcProcessInspector()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._delay = delay
        self._worker: ExecutionWorker | None = None
        self._service: ExecutionService | None = None
        self._result_value: ExecutionResult | None = None
        self._events: list[ExecutionProgress] = []
        self._close_when_done = False

        self.setWindowTitle("Simulated Execution Preview")
        self.setModal(True)
        self.resize(820, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        self._banner = QLabel(
            "SIMULATION ONLY \u2014 no commands are executed, no package managers are invoked, "
            "no privileges are used and no system changes are made.",
            self,
        )
        self._banner.setObjectName("SimulationBanner")
        self._banner.setWordWrap(True)
        layout.addWidget(self._banner)

        title = QLabel("Simulated execution preview", self)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        self._summary = QLabel(plan.summary, self)
        self._summary.setObjectName("Hint")
        self._summary.setWordWrap(True)
        layout.addWidget(self._summary)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Preview scenario:", self))
        self._scenario_combo = QComboBox(self)
        for label, value in SCENARIO_LABELS:
            self._scenario_combo.addItem(label, value)
        self._scenario_combo.currentIndexChanged.connect(self._update_controls)
        controls.addWidget(self._scenario_combo)
        controls.addStretch(1)
        layout.addLayout(controls)

        self._confirm_checkbox = QCheckBox(
            "I confirm I want to run this simulated preview. I understand it is a dry run "
            "and nothing will be installed, upgraded or removed.",
            self,
        )
        self._confirm_checkbox.toggled.connect(self._update_controls)
        layout.addWidget(self._confirm_checkbox)

        self._progress_bar = QProgressBar(self)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        layout.addWidget(self._progress_bar)

        self._status_label = QLabel("Simulation has not started.", self)
        self._status_label.setObjectName("Hint")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        self._log = QPlainTextEdit(self)
        self._log.setReadOnly(True)
        self._log.setPlaceholderText("Simulated execution log will appear here.")
        layout.addWidget(self._log, 1)

        buttons = QHBoxLayout()
        self._start_button = QPushButton("Start Simulated Preview", self)
        self._start_button.setEnabled(False)
        self._start_button.clicked.connect(self.start_simulation)
        buttons.addWidget(self._start_button)
        self._cancel_button = QPushButton("Cancel Simulation", self)
        self._cancel_button.setEnabled(False)
        self._cancel_button.clicked.connect(self.cancel_simulation)
        buttons.addWidget(self._cancel_button)
        buttons.addStretch(1)
        self._close_button = QPushButton("Close", self)
        self._close_button.clicked.connect(self.close)
        buttons.addWidget(self._close_button)
        layout.addLayout(buttons)

    @property
    def result(self) -> ExecutionResult | None:
        return self._result_value

    @property
    def progress_events(self) -> tuple[ExecutionProgress, ...]:
        return tuple(self._events)

    @property
    def worker(self) -> ExecutionWorker | None:
        return self._worker

    @property
    def is_running(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _update_controls(self) -> None:
        busy = self._worker is not None
        self._start_button.setEnabled(not busy and self._confirm_checkbox.isChecked())
        self._cancel_button.setEnabled(busy)
        self._scenario_combo.setEnabled(not busy)
        self._confirm_checkbox.setEnabled(not busy)

    def start_simulation(self) -> None:
        if self._worker is not None or not self._confirm_checkbox.isChecked():
            return
        scenario = self._scenario_combo.currentData() or "success"
        if scenario not in SIMULATION_SCENARIOS:
            scenario = "success"
        self._events.clear()
        self._result_value = None
        self._progress_bar.setValue(0)
        self._log.clear()
        backend = SimulatedExecutionBackend(
            scenario=scenario,
            delay=self._delay,
            clock=self._clock,
        )
        service = ExecutionService(
            backend,
            process_inspector=self._inspector,
            clock=self._clock,
        )
        # Arm cancellation before the worker starts so a Cancel click is not
        # lost while validation or conflict inspection is still pending.
        service.arm_cancellation()
        confirmed = self._confirm_checkbox.isChecked()
        request = ExecutionRequest.create(
            self._plan,
            self._result,
            self._backends,
            confirmed=confirmed,
            now=self._clock(),
        )
        # Require a fresh explicit confirmation for each simulated run.
        self._confirm_checkbox.setChecked(False)
        self._service = service
        worker = ExecutionWorker(service, request, self)
        worker.progress.connect(self._on_progress)
        worker.result_ready.connect(self._on_result_ready)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self._status_label.setText("Running simulated preview\u2026")
        self._start_button.setEnabled(False)
        self._cancel_button.setEnabled(True)
        self._scenario_combo.setEnabled(False)
        self._confirm_checkbox.setEnabled(False)
        worker.start()

    def cancel_simulation(self) -> None:
        if self._service is None:
            return
        requested = self._service.cancel()
        if requested:
            self._status_label.setText("Cancellation requested\u2026")
        else:
            self._status_label.setText(
                "Cancellation could not be requested yet; the preview is still starting."
            )
        # Keep the control available while the worker is active: cancellation is
        # cooperative and repeated requests are safe.
        self._cancel_button.setEnabled(self._worker is not None)

    def _append_log(self, line: str) -> None:
        self._log.appendPlainText(line)

    def _on_progress(self, event: ExecutionProgress) -> None:
        self._events.append(event)
        self._progress_bar.setValue(int(max(0.0, min(100.0, event.percent))))
        self._status_label.setText(event.message)
        timestamp = event.timestamp.astimezone().strftime("%H:%M:%S")
        self._append_log(f"[{timestamp}] {event.phase.value}/{event.status.value}: {event.message}")

    def _on_result_ready(self, result: ExecutionResult) -> None:
        self._result_value = result
        for line in result.log:
            self._append_log(f"[orchestration] {line}")
        if result.succeeded:
            self._progress_bar.setValue(100)
            self._status_label.setText(
                "Simulation succeeded \u2014 simulated only; no packages were changed."
            )
        elif result.cancelled:
            self._status_label.setText("Simulation cancelled \u2014 no packages were changed.")
        else:
            message = result.error.message if result.error else "unknown failure"
            self._status_label.setText(
                f"Simulation failed: {message} \u2014 no packages were changed."
            )

    def _on_failed(self, message: str) -> None:
        lowered = message.lower()
        if "inspection is incomplete" in lowered or "inspection was also incomplete" in lowered:
            self._status_label.setText(
                "Simulation could not start: package-manager inspection was incomplete, "
                f"so conflicts could not be verified. {message}"
            )
        else:
            self._status_label.setText(f"Simulation could not start: {message}")
        self._append_log(f"error: {message}")

    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if not isinstance(worker, ExecutionWorker):
            return
        if worker is self._worker:
            self._worker = None
            self._update_controls()
            if self._close_when_done:
                self._close_when_done = False
                self.close()
        worker.deleteLater()

    def closeEvent(self, event) -> None:
        if self._worker is not None:
            self._close_when_done = True
            self.cancel_simulation()
            event.ignore()
            return
        super().closeEvent(event)
