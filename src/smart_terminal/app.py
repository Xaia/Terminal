"""
Main application window for Smart Terminal.

This is "Konsole on steroids":
- Real PTY terminals in tabs (started from the GUI)
- Powerful smart command library as a first-class sidebar
- LLM-powered auto grouping (via small local model)
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QSplitter,
    QTabWidget,
    QToolBar,
    QStatusBar,
    QLabel,
    QMessageBox,
)

from smart_terminal.terminal.widget import TerminalWidget
from smart_terminal.library.panel import LibraryPanel
from smart_terminal.library.store import CommandStore
from smart_terminal.library.categorizer import CommandCategorizer
from smart_terminal.settings import SettingsManager
from smart_terminal.ui.settings_dialog import SettingsDialog


class SmartTerminalApp(QMainWindow):
    """The main Konsole-like window with smart library + real terminals."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Smart Terminal")
        self.resize(1400, 900)

        self._terminals: list[TerminalWidget] = []

        # Settings & Data
        self.settings_manager = SettingsManager()
        self.command_store = CommandStore()

        # LLM Categorizer
        model_path = self.settings_manager.get_effective_llm_model_path()
        self.categorizer = CommandCategorizer(model_path if model_path else None)
        self._last_model_path = model_path

        if self.categorizer.is_available():
            print(f"[App] LLM categorizer ready with model: {Path(model_path).name}")
        else:
            print("[App] No LLM model configured. Auto-categorization disabled.")

        self._setup_ui()
        self._setup_actions()
        self._setup_menus()
        self._setup_toolbar()

        # Start with one terminal tab
        self._new_terminal()

        self.statusBar().showMessage("Ready — Konsole on steroids")

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Main horizontal splitter: Library | Terminals
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        main_layout.addWidget(self.splitter)

        # === Left: Command Library (smart grouping) ===
        self.library_panel = LibraryPanel(self.command_store)
        self.library_panel.setMinimumWidth(280)
        self.library_panel.setMaximumWidth(420)
        self.library_panel.command_insert_requested.connect(self._insert_into_active_terminal)
        self.library_panel.command_run_requested.connect(self._run_in_active_terminal)
        self.splitter.addWidget(self.library_panel)

        # === Right: Terminal area ===
        terminal_container = QWidget()
        terminal_layout = QVBoxLayout(terminal_container)
        terminal_layout.setContentsMargins(0, 0, 0, 0)
        terminal_layout.setSpacing(0)

        self.terminal_tabs = QTabWidget()
        self.terminal_tabs.setTabsClosable(True)
        self.terminal_tabs.setMovable(True)
        self.terminal_tabs.tabCloseRequested.connect(self._close_terminal_tab)
        self.terminal_tabs.currentChanged.connect(self._on_tab_changed)

        terminal_layout.addWidget(self.terminal_tabs)

        self.splitter.addWidget(terminal_container)
        self.splitter.setStretchFactor(1, 3)  # Give terminals more space

        # Status bar
        self.setStatusBar(QStatusBar())

    def _setup_actions(self) -> None:
        self.new_terminal_action = QAction("&New Terminal", self)
        self.new_terminal_action.setShortcut(QKeySequence("Ctrl+Shift+T"))
        self.new_terminal_action.triggered.connect(self._new_terminal)

        self.close_terminal_action = QAction("&Close Terminal", self)
        self.close_terminal_action.setShortcut(QKeySequence("Ctrl+Shift+W"))
        self.close_terminal_action.triggered.connect(
            lambda: self._close_terminal_tab(self.terminal_tabs.currentIndex())
        )

        self.quit_action = QAction("&Quit", self)
        self.quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.quit_action.triggered.connect(self.close)

        self.toggle_library_action = QAction("Toggle &Library", self)
        self.toggle_library_action.setShortcut(QKeySequence("Ctrl+Shift+L"))
        self.toggle_library_action.setCheckable(True)
        self.toggle_library_action.setChecked(True)
        self.toggle_library_action.triggered.connect(self._toggle_library)

        self.settings_action = QAction("&Settings...", self)
        self.settings_action.setShortcut(QKeySequence("Ctrl+,"))
        self.settings_action.triggered.connect(self._open_settings)

    def _setup_menus(self) -> None:
        menubar = self.menuBar()

        # File menu
        file_menu = menubar.addMenu("&File")
        file_menu.addAction(self.new_terminal_action)
        file_menu.addSeparator()
        file_menu.addAction(self.settings_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        # Terminal menu
        term_menu = menubar.addMenu("&Terminal")
        term_menu.addAction(self.new_terminal_action)
        term_menu.addAction(self.close_terminal_action)

        # View menu
        view_menu = menubar.addMenu("&View")
        view_menu.addAction(self.toggle_library_action)

    def _setup_toolbar(self) -> None:
        toolbar = QToolBar("Main Toolbar")
        toolbar.setIconSize(QSize(18, 18))
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        toolbar.addAction(self.new_terminal_action)
        toolbar.addSeparator()

        # Placeholder for future actions (settings, search, etc.)
        toolbar.addWidget(QLabel("  Smart Terminal"))

    def _new_terminal(self) -> None:
        """Create a new real PTY terminal tab."""
        theme = self.settings_manager.current_theme
        term = TerminalWidget(shell="/bin/bash", theme=theme)
        term.title_changed.connect(self._update_tab_title)
        term.command_submitted.connect(self._on_command_submitted)

        index = self.terminal_tabs.addTab(term, "Terminal")
        self.terminal_tabs.setCurrentIndex(index)
        self._terminals.append(term)

        # Give the terminal focus immediately
        term.setFocus()

        # Update status
        self.statusBar().showMessage(
            f"New terminal started (tab {index + 1})", 2000
        )

    def _close_terminal_tab(self, index: int) -> None:
        if index < 0 or index >= self.terminal_tabs.count():
            return

        widget = self.terminal_tabs.widget(index)
        self.terminal_tabs.removeTab(index)

        if widget in self._terminals:
            self._terminals.remove(widget)
            widget.cleanup()

        # If no terminals left, offer to create one
        if self.terminal_tabs.count() == 0:
            self._new_terminal()

    def _update_tab_title(self, title: str) -> None:
        """Update the current tab's title when the terminal reports a new title."""
        sender = self.sender()
        for i in range(self.terminal_tabs.count()):
            if self.terminal_tabs.widget(i) is sender:
                self.terminal_tabs.setTabText(i, title[:30])  # limit length
                break

    def _on_tab_changed(self, index: int) -> None:
        if index >= 0:
            widget = self.terminal_tabs.widget(index)
            if widget:
                widget.setFocus()

    def _toggle_library(self, checked: bool) -> None:
        self.library_panel.setVisible(checked)

    def _open_settings(self) -> None:
        """Open the settings dialog."""
        dialog = SettingsDialog(self.settings_manager, self)
        dialog.settings_changed.connect(self._apply_settings_changes)
        dialog.exec()

    def _apply_settings_changes(self) -> None:
        """Apply settings changes (theme + LLM model) to the running application."""
        new_theme = self.settings_manager.current_theme

        # Apply theme to all open terminals
        for term in self._terminals:
            term.set_theme(new_theme)

        # Reload LLM categorizer if model path changed
        new_model_path = self.settings_manager.llm_model_path
        if new_model_path != getattr(self, "_last_model_path", ""):
            self.categorizer = CommandCategorizer(new_model_path if new_model_path else None)
            self._last_model_path = new_model_path

            if self.categorizer.is_available():
                self.statusBar().showMessage(
                    f"LLM model loaded: {Path(new_model_path).name}", 3000
                )
            else:
                self.statusBar().showMessage(
                    "No valid LLM model configured", 2500
                )

        self.statusBar().showMessage(
            f"Theme changed to: {new_theme.name}", 2500
        )

    def _insert_into_active_terminal(self, text: str) -> None:
        """Insert text into the currently focused terminal (without executing)."""
        current = self.terminal_tabs.currentWidget()
        if isinstance(current, TerminalWidget):
            current.send_text(text)
            current.setFocus()
            self.statusBar().showMessage(f"Inserted: {text[:50]}", 2000)

    def _run_in_active_terminal(self, command: str) -> None:
        """Run a command in the active terminal."""
        current = self.terminal_tabs.currentWidget()
        if isinstance(current, TerminalWidget):
            current.run_command(command)
            current.setFocus()
            self.statusBar().showMessage(f"Ran: {command[:50]}", 2000)

    def _on_command_submitted(self, command_text: str, cwd: str) -> None:
        """Called when a terminal detects that the user submitted a command."""
        if not command_text or command_text.startswith("#"):
            return

        # Create and save the command (basic categorization for now)
        from smart_terminal.library.models import Command

        cmd = Command(
            command=command_text,
            cwd=cwd,
            category="uncategorized",  # Will be improved when LLM is wired
        )

        try:
            # Use smart deduplication: don't spam the library with the same command
            saved = self.command_store.save_or_increment(cmd)
            self.library_panel.refresh()
            self.statusBar().showMessage(f"Captured: {command_text[:60]}", 1500)

            # Background LLM categorization (if available and still uncategorized)
            if saved and saved.category == "uncategorized" and self.categorizer.is_available():
                self._categorize_in_background(saved.id)

        except Exception as e:
            print(f"[Auto-capture] Failed to save command: {e}")

    def _categorize_in_background(self, command_id: int) -> None:
        """Run LLM categorization in a background thread."""
        from PyQt6.QtCore import QThread, pyqtSignal

        class CategorizeWorker(QThread):
            finished = pyqtSignal(int, dict)

            def __init__(self, categorizer, store, cmd_id):
                super().__init__()
                self.categorizer = categorizer
                self.store = store
                self.cmd_id = cmd_id

            def run(self):
                cmd = self.store.get_command(self.cmd_id)
                if not cmd:
                    return

                result = self.categorizer.categorize(cmd)
                if result:
                    self.store.update_category(
                        self.cmd_id,
                        category=result.category,
                        subcategory=result.subcategory,
                        tags=result.tags,
                        description=result.reasoning,
                    )
                    self.finished.emit(self.cmd_id, result.model_dump())

        worker = CategorizeWorker(self.categorizer, self.command_store, command_id)
        worker.finished.connect(lambda cmd_id, _: self.library_panel.refresh())
        worker.start()

        # Keep reference so it doesn't get garbage collected
        if not hasattr(self, "_categorize_workers"):
            self._categorize_workers = []
        self._categorize_workers.append(worker)
        # Clean up finished workers occasionally
        self._categorize_workers = [w for w in self._categorize_workers if w.isRunning()]

    def closeEvent(self, event) -> None:  # type: ignore[override]
        # Clean up all PTY sessions
        for term in self._terminals:
            term.cleanup()
        event.accept()
