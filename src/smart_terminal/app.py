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

        # LLM Categorizer (loaded asynchronously to avoid freezing UI)
        self.categorizer = CommandCategorizer()
        self._last_model_path = ""
        self._llm_status_label = QLabel("LLM: Not loaded")
        self._llm_status_label.setStyleSheet("color: gray; padding: 0 8px;")
        self.statusBar().addPermanentWidget(self._llm_status_label)

        # Load model asynchronously on startup if configured
        initial_model = self.settings_manager.get_effective_llm_model_path()
        if initial_model:
            self._load_llm_model_async(initial_model)
        else:
            self._llm_status_label.setText("LLM: No model")
            self._llm_status_label.setStyleSheet("color: #FF9800; padding: 0 8px;")
            self._llm_status_label.setToolTip(
                "Open Settings (Ctrl+,) → AI / LLM tab to download a small model"
            )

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
        self.library_panel = LibraryPanel(self.command_store, categorizer=self.categorizer)
        self.library_panel.setMinimumWidth(280)
        self.library_panel.setMaximumWidth(420)
        self.library_panel.command_insert_requested.connect(self._insert_into_active_terminal)
        self.library_panel.command_run_requested.connect(self._run_in_active_terminal)
        self.library_panel.re_categorize_requested.connect(self._re_categorize_single)
        self.library_panel.re_categorize_all_requested.connect(self._auto_re_categorize_uncategorized)
        self.library_panel.re_categorize_category_requested.connect(self._re_categorize_category)
        self.library_panel.force_re_categorize_all_requested.connect(self._force_re_categorize_all)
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

        # Reload LLM model asynchronously if path changed
        new_model_path = self.settings_manager.get_effective_llm_model_path()
        if new_model_path != self._last_model_path:
            self._last_model_path = new_model_path
            try:
                self._update_llm_status("Loading...")
            except RuntimeError:
                pass  # Label may have been deleted
            self._load_llm_model_async(new_model_path)

        self.statusBar().showMessage(
            f"Theme changed to: {new_theme.name}", 2500
        )

    def _load_llm_model_async(self, model_path: str):
        """Load the LLM model in a background thread to prevent UI freeze."""
        from PyQt6.QtCore import QThread, pyqtSignal

        class ModelLoader(QThread):
            finished = pyqtSignal(bool, str)

            def __init__(self, categorizer, path):
                super().__init__()
                self.categorizer = categorizer
                self.path = path

            def run(self):
                success = self.categorizer.load_model(self.path)
                self.finished.emit(success, self.path)

        loader = ModelLoader(self.categorizer, model_path)
        loader.finished.connect(self._on_model_loaded)
        loader.start()

        # Keep reference
        if not hasattr(self, "_model_loaders"):
            self._model_loaders = []
        self._model_loaders.append(loader)
        self._model_loaders = [l for l in self._model_loaders if l.isRunning()]

    def _auto_re_categorize_uncategorized(self):
        """Re-categorize all currently uncategorized commands using the new model."""
        if not self.categorizer.is_available():
            return

        uncategorized = [c for c in self.command_store.get_recent(1000) if c.category == "uncategorized"]
        if not uncategorized:
            return

        self.statusBar().showMessage(f"Re-categorizing {len(uncategorized)} commands...", 2000)

        # Simple sequential background categorization
        for cmd in uncategorized:
            if cmd.id:
                result = self.categorizer.categorize(cmd)
                if result:
                    self.command_store.update_category(
                        cmd.id,
                        category=result.category,
                        subcategory=result.subcategory,
                        tags=result.tags,
                        description=result.reasoning
                    )
        self.library_panel.refresh()
        self.statusBar().showMessage("Re-categorization complete", 2500)

    def _ensure_llm_package_available(self) -> bool:
        """Check if llama-cpp-python is importable."""
        try:
            import llama_cpp  # noqa: F401
            return True
        except ImportError:
            print(
                "\n[Smart Terminal] llama-cpp-python is missing.\n"
                "This usually means the installation didn't complete successfully.\n"
                "Try running: uv sync\n"
            )
            return False

    def _re_categorize_single(self, command_id: int):
        """Re-categorize one specific command from the library."""
        if not self.categorizer.is_available():
            QMessageBox.information(self, "LLM Not Available", "Please configure a model in Settings first.")
            return

        cmd = self.command_store.get_command(command_id)
        if not cmd:
            return

        result = self.categorizer.categorize(cmd)
        if result:
            self.command_store.update_category(
                command_id,
                category=result.category,
                subcategory=result.subcategory,
                tags=result.tags,
                description=result.reasoning
            )
            self.library_panel.refresh()
            self.statusBar().showMessage("Command re-categorized", 2000)
        else:
            self.statusBar().showMessage("Re-categorization failed", 2000)

    def _re_categorize_category(self, category_name: str):
        """Re-categorize all commands that currently belong to a specific category."""
        if not self.categorizer.is_available():
            QMessageBox.information(self, "LLM Not Available", "Please configure a model in Settings first.")
            return

        commands = self.command_store.get_by_category(category_name)
        if not commands:
            self.statusBar().showMessage(f"No commands found in category '{category_name}'", 2000)
            return

        reply = QMessageBox.question(
            self,
            "Re-categorize Category",
            f"Re-categorize all {len(commands)} commands currently in '{category_name}' using the LLM?\n\nThis may take a while.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.statusBar().showMessage(f"Re-categorizing {len(commands)} commands in '{category_name}'...", 0)

        for cmd in commands:
            if cmd.id:
                result = self.categorizer.categorize(cmd)
                if result:
                    self.command_store.update_category(
                        cmd.id,
                        category=result.category,
                        subcategory=result.subcategory,
                        tags=result.tags,
                        description=result.reasoning,
                    )
        self.library_panel.refresh()
        self.statusBar().showMessage(f"Finished re-categorizing '{category_name}'", 3000)

    def _force_re_categorize_all(self):
        """Force re-categorization of ALL commands in the library (can be very slow)."""
        if not self.categorizer.is_available():
            QMessageBox.information(self, "LLM Not Available", "Please configure a model in Settings first.")
            return

        all_commands = self.command_store.get_recent(10000)
        if not all_commands:
            self.statusBar().showMessage("No commands in library", 2000)
            return

        reply = QMessageBox.question(
            self,
            "Re-categorize Everything",
            f"This will re-run the LLM on ALL {len(all_commands)} commands in your library.\n\n"
            "This can take a long time. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.statusBar().showMessage(f"Re-categorizing all {len(all_commands)} commands...", 0)

        for cmd in all_commands:
            if cmd.id:
                result = self.categorizer.categorize(cmd)
                if result:
                    self.command_store.update_category(
                        cmd.id,
                        category=result.category,
                        subcategory=result.subcategory,
                        tags=result.tags,
                        description=result.reasoning,
                    )
        self.library_panel.refresh()
        self.statusBar().showMessage("Finished re-categorizing all commands", 4000)

    def _on_model_loaded(self, success: bool, path: str):
        try:
            if success:
                self._update_llm_status("Ready", success=True)
                self.statusBar().showMessage(f"LLM loaded: {Path(path).name}", 3000)

                # Auto re-categorize uncategorized commands
                self._auto_re_categorize_uncategorized()
            else:
                self._update_llm_status("Failed", success=False)
        except RuntimeError:
            # UI objects may have been deleted
            pass

    def _update_llm_status(self, text: str, success: bool | None = None):
        try:
            if self._llm_status_label is None:
                return
            # Safe access in case the label was deleted during shutdown
            self._llm_status_label.setText(f"LLM: {text}")
            if success is True:
                self._llm_status_label.setStyleSheet("color: #4CAF50; padding: 0 8px;")
            elif success is False:
                self._llm_status_label.setStyleSheet("color: #f44336; padding: 0 8px;")
            else:
                self._llm_status_label.setStyleSheet("color: #FF9800; padding: 0 8px;")
        except RuntimeError:
            # The QLabel C++ object has been deleted (e.g. during app shutdown)
            pass

    def _insert_into_active_terminal(self, text: str) -> None:
        """Insert text into the currently focused terminal (without executing)."""
        current = self.terminal_tabs.currentWidget()
        if isinstance(current, TerminalWidget):
            current.send_text(text)
            current.setFocus()
            self.statusBar().showMessage(f"Inserted: {text[:50]}", 2000)

    def _run_in_active_terminal(self, command: str) -> None:
        """Run a command in the active terminal.
        Also persist the command to the library so it gets categorized.
        """
        current = self.terminal_tabs.currentWidget()
        if not isinstance(current, TerminalWidget):
            return

        cwd = getattr(current, 'current_cwd', '~')
        current.run_command(command)
        current.setFocus()

        # Persist the executed command so it lands in the library with proper categorization
        from smart_terminal.library.models import Command
        cmd = Command(command=command, cwd=cwd)

        try:
            saved = self.command_store.save_or_increment(cmd)
            self.library_panel.refresh()

            # Trigger categorization in background if we have an LLM
            if saved and saved.category == "uncategorized" and self.categorizer.is_available():
                self._categorize_in_background(saved.id)

            self.statusBar().showMessage(f"Ran & captured: {command[:50]}", 2000)
        except Exception as e:
            print(f"[Library Run] Failed to persist command: {e}")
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
                    description = result.reasoning
                    # If the categorization didn't give a good description, generate one separately
                    if not description or len(description) < 10:
                        cmd_for_desc = self.store.get_command(self.cmd_id)
                        if cmd_for_desc:
                            description = self.categorizer.generate_description(cmd_for_desc)

                    self.store.update_category(
                        self.cmd_id,
                        category=result.category,
                        subcategory=result.subcategory,
                        tags=result.tags,
                        description=description,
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
