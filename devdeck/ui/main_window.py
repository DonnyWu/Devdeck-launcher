"""DevDeck main window: project list (left) + live resource panel (right)."""
from __future__ import annotations

import json
import os

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QScrollArea, QSplitter, QVBoxLayout,
                               QWidget)

from ..config import BASE_DIR, KNOWN_PROJECTS_FILE, REFRESH_MS, log_path
from ..discovery import scan
from ..manager import LaunchError, ProcessManager
from ..monitor import ResourceSampler
from ..provision import SetupError, readiness, run_setup
from .project_card import ProjectCard
from .resource_panel import ResourcePanel
from .scan_report import ScanReportDialog, build_report


class _StartWorker(QThread):
    ok = Signal(str, object)    # name, RunningApp
    err = Signal(str, str)      # name, message

    def __init__(self, manager: ProcessManager, project) -> None:
        super().__init__()
        self.manager = manager
        self.project = project

    def run(self) -> None:
        try:
            app = self.manager.start(self.project)
            self.ok.emit(self.project.name, app)
        except LaunchError as e:
            self.err.emit(self.project.name, str(e))
        except Exception as e:  # noqa: BLE001
            self.err.emit(self.project.name, f"Unexpected error: {e}")


class _StopWorker(QThread):
    done = Signal(str)

    def __init__(self, manager: ProcessManager, name: str) -> None:
        super().__init__()
        self.manager = manager
        self.name = name

    def run(self) -> None:
        self.manager.stop(self.name)
        self.done.emit(self.name)


class _ScanWorker(QThread):
    """Walk the base dir, adopt anything already listening, and work out which
    projects still need their dependencies installed.

    All three steps block - the filesystem walk, adopt_external's full
    net_connections() enumeration, and the per-project readiness checks - so
    none of them may run on the UI thread.
    """
    done = Signal(object, object)   # ScanResult, {name: Readiness}

    def __init__(self, manager: ProcessManager) -> None:
        super().__init__()
        self.manager = manager

    def run(self) -> None:
        result = scan()
        self.manager.adopt_external(result.projects)
        checks = {p.name: readiness(p) for p in result.projects}
        self.done.emit(result, checks)


class _SetupWorker(QThread):
    progress = Signal(str, str)   # name, current line
    ok = Signal(str)              # name
    err = Signal(str, str)        # name, message

    def __init__(self, project) -> None:
        super().__init__()
        self.project = project

    def run(self) -> None:
        name = self.project.name
        try:
            run_setup(self.project,
                      on_line=lambda line: self.progress.emit(name, line))
            self.ok.emit(name)
        except SetupError as e:
            self.err.emit(name, str(e))
        except Exception as e:  # noqa: BLE001
            self.err.emit(name, f"Unexpected error: {e}")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DevDeck")
        self.resize(880, 600)

        self.manager = ProcessManager()
        self.manager.reattach()

        self._cards: dict[str, ProjectCard] = {}
        self._workers: set[QThread] = set()
        self._placeholder: QLabel | None = None
        self._readiness: dict = {}
        self._scanning = False
        # Setups in flight, by project name. A scan rebuilds every card, so
        # without this the new card would offer Set up again and a second
        # pip/npm install would run into the same venv.
        self._setting_up: set[str] = set()

        # ---- layout ----
        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(10, 10, 10, 10)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.cards_container)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self._build_toolbar())
        left_layout.addWidget(scroll, 1)

        self.resource_panel = ResourcePanel()

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(self.resource_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        self.setCentralWidget(splitter)

        # First scan runs in the background so the window paints immediately;
        # no report dialog on startup, only for scans you asked for.
        self._start_scan(show_report=False)

        # ---- background sampler + liveness reconcile ----
        self.sampler = ResourceSampler(self.manager, REFRESH_MS)
        self.sampler.sampled.connect(self.resource_panel.update_data)
        self.sampler.start()

        self._reconcile_timer = QTimer(self)
        self._reconcile_timer.timeout.connect(self._reconcile)
        self._reconcile_timer.start(REFRESH_MS)

    # ---- UI construction --------------------------------------------------
    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 10, 10, 0)
        title = QLabel("Projects")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        row.addWidget(title)
        row.addStretch(1)
        self.scan_btn = QPushButton("Scan")
        self.scan_btn.setToolTip(
            f"Look for projects in {BASE_DIR} and check their dependencies")
        self.scan_btn.clicked.connect(lambda: self._start_scan(show_report=True))
        stop_all = QPushButton("Stop all")
        stop_all.clicked.connect(self._stop_all)
        row.addWidget(self.scan_btn)
        row.addWidget(stop_all)
        return bar

    # ---- scanning ---------------------------------------------------------
    def _start_scan(self, show_report: bool) -> None:
        if self._scanning:
            return
        self._scanning = True
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Scanning…")
        worker = _ScanWorker(self.manager)
        worker.done.connect(
            lambda result, checks: self._on_scan_done(result, checks, show_report))
        self._run_worker(worker)

    def _on_scan_done(self, result, checks, show_report: bool) -> None:
        self._scanning = False
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("Scan")
        self._readiness = checks

        known = self._load_known()
        found = {p.name for p in result.projects}
        new_names = found - known
        self._save_known(known | found)

        self._populate_cards(result, checks)
        if show_report:
            text = build_report(BASE_DIR, result, checks, new_names)
            ScanReportDialog(text, self).exec()

    def _load_known(self) -> set[str]:
        try:
            data = json.loads(KNOWN_PROJECTS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return set()
        return set(data) if isinstance(data, list) else set()

    def _save_known(self, names: set[str]) -> None:
        try:
            KNOWN_PROJECTS_FILE.write_text(
                json.dumps(sorted(names), indent=2), encoding="utf-8")
        except OSError:
            pass

    def _populate_cards(self, result, checks) -> None:
        # Clear existing cards (keep the trailing stretch).
        for card in self._cards.values():
            self.cards_layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()
        # The placeholder is not a card, so it has to be cleared separately -
        # otherwise every scan stacks another copy.
        if self._placeholder is not None:
            self.cards_layout.removeWidget(self._placeholder)
            self._placeholder.deleteLater()
            self._placeholder = None

        running = self.manager.snapshot()
        for project in result.projects:
            card = ProjectCard(project, checks.get(project.name))
            card.toggled.connect(self._on_card_toggled)
            card.open_log.connect(self._open_log)
            card.setup_requested.connect(self._on_setup_requested)
            if project.name in running:
                card.set_state("running", url=running[project.name].url)
            elif project.name in self._setting_up:
                card.set_state("setup_running", message="installing dependencies…")
            self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
            self._cards[project.name] = card

        if not result.projects:
            self._placeholder = QLabel("No runnable web projects found.")
            self._placeholder.setAlignment(Qt.AlignCenter)
            self._placeholder.setStyleSheet("color:#7f8c8d; padding:20px;")
            self.cards_layout.insertWidget(0, self._placeholder)

    # ---- card actions -----------------------------------------------------
    def _on_card_toggled(self, project, want_on: bool) -> None:
        card = self._cards[project.name]
        if want_on:
            card.set_state("starting")
            worker = _StartWorker(self.manager, project)
            worker.ok.connect(self._on_started)
            worker.err.connect(self._on_start_failed)
            self._run_worker(worker)
        else:
            card.set_state("stopping")
            worker = _StopWorker(self.manager, project.name)
            worker.done.connect(self._on_stopped)
            self._run_worker(worker)

    # ---- dependency setup -------------------------------------------------
    def _on_setup_requested(self, project) -> None:
        if project.name in self._setting_up:
            return
        self._setting_up.add(project.name)
        card = self._cards.get(project.name)
        if card:
            card.set_state("setup_running", message="installing dependencies…")
        worker = _SetupWorker(project)
        worker.progress.connect(self._on_setup_progress)
        worker.ok.connect(self._on_setup_done)
        worker.err.connect(self._on_setup_failed)
        self._run_worker(worker)

    def _on_setup_progress(self, name: str, line: str) -> None:
        card = self._cards.get(name)
        if card and card.state == "setup_running":
            # Long pip/npm output lines would stretch the card; clip them.
            card.info.setText(line[:70])

    def _on_setup_done(self, name: str) -> None:
        self._setting_up.discard(name)
        card = self._cards.get(name)
        if not card:
            return
        fresh = readiness(card.project)
        self._readiness[name] = fresh
        card.set_readiness(fresh)
        card.set_state("stopped")

    def _on_setup_failed(self, name: str, message: str) -> None:
        self._setting_up.discard(name)
        card = self._cards.get(name)
        if card:
            card.setup_btn.setEnabled(True)
            card.log_btn.setEnabled(True)
            card.set_state("error", message=message)

    def _run_worker(self, worker: QThread) -> None:
        self._workers.add(worker)
        worker.finished.connect(lambda w=worker: self._workers.discard(w))
        worker.start()

    def _on_started(self, name: str, app) -> None:
        card = self._cards.get(name)
        if card:
            card.set_state("running", url=app.url)

    def _on_start_failed(self, name: str, message: str) -> None:
        card = self._cards.get(name)
        if card:
            card.set_state("error", message=message)

    def _on_stopped(self, name: str) -> None:
        card = self._cards.get(name)
        if card:
            card.set_state("stopped")

    def _open_log(self, project) -> None:
        path = log_path(project.name)
        if path.exists():
            os.startfile(str(path))  # noqa: S606 - intentional, user-driven
        else:
            QMessageBox.information(
                self, "No log yet",
                f"No log for {project.name} yet - start it first.")

    def _stop_all(self) -> None:
        for name in list(self.manager.snapshot()):
            card = self._cards.get(name)
            if card:
                card.set_state("stopping")
            worker = _StopWorker(self.manager, name)
            worker.done.connect(self._on_stopped)
            self._run_worker(worker)

    def _reconcile(self) -> None:
        """Reflect servers that died on their own as stopped."""
        for name in self.manager.prune():
            card = self._cards.get(name)
            if card and card.state == "running":
                card.set_state("stopped")

    # ---- shutdown ---------------------------------------------------------
    def closeEvent(self, event) -> None:
        # Leave servers running so they survive a DevDeck restart (reattach).
        self._reconcile_timer.stop()
        self.sampler.stop()
        self.sampler.wait(2000)
        for worker in list(self._workers):
            worker.wait(3000)
        super().closeEvent(event)
