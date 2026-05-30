"""
Main application window for Smart Terminal.

This is "Konsole on steroids":
- Real PTY terminals in tabs (started from the GUI)
- Powerful smart command library as a first-class sidebar
- LLM-powered auto grouping (via small local model)
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QSize, QEvent, QPoint
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import QToolButton  # for future icon-only tweaks if needed
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QSplitter,
    QTabWidget,
    QLabel,
    QMessageBox,
    QPushButton,
    QMenu,
)

from smart_terminal.terminal.widget import TerminalWidget
from smart_terminal.library.panel import LibraryPanel
from smart_terminal.library.store import CommandStore
from smart_terminal.library.categorizer import CommandCategorizer
from smart_terminal.settings import SettingsManager
from smart_terminal.ui.settings_dialog import SettingsDialog


class TitleBar(QWidget):
    """Minimal custom title bar for the borderless window. Handles dragging."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parent = parent
        self.setFixedHeight(32)
        self.setObjectName("titleBar")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(4)

        # 3-dot menu button (replaces traditional menu bar)
        self.menu_btn = QPushButton("⋮")
        self.menu_btn.setFixedSize(28, 24)
        self.menu_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                font-size: 16px;
                color: #888;
                padding: 0;
                border-radius: 4px;
            }
            QPushButton:hover {
                background: #2a2a2a;
                color: #ccc;
            }
        """)
        self.menu_btn.clicked.connect(self._show_menu)
        layout.addWidget(self.menu_btn)

        # App title - very minimal
        self.title_label = QLabel("Smart Terminal")
        self.title_label.setStyleSheet("font-size: 12px; font-weight: 500; color: #aaaaaa; padding-left: 6px;")
        layout.addWidget(self.title_label)

        layout.addStretch()

        # Window controls - flat modern style
        btn_style = """
            QPushButton {
                background: transparent;
                border: none;
                font-size: 13px;
                color: #888;
                padding: 2px 8px;
                border-radius: 3px;
            }
            QPushButton:hover {
                background: #2a2a2a;
                color: #cccccc;
            }
            QPushButton#closeBtn:hover {
                background: #c42b1c;
                color: white;
            }
        """

        self.min_btn = QPushButton("–")
        self.min_btn.setFixedSize(32, 24)
        self.min_btn.clicked.connect(self._minimize)

        self.max_btn = QPushButton("□")
        self.max_btn.setFixedSize(32, 24)
        self.max_btn.clicked.connect(self._toggle_maximize)

        self.close_btn = QPushButton("✕")
        self.close_btn.setFixedSize(32, 24)
        self.close_btn.setObjectName("closeBtn")
        self.close_btn.clicked.connect(self._close)

        for btn in (self.min_btn, self.max_btn, self.close_btn):
            btn.setStyleSheet(btn_style)

        layout.addWidget(self.min_btn)
        layout.addWidget(self.max_btn)
        layout.addWidget(self.close_btn)

        # Dragging support
        self._drag_position = None

        # Make clicking the title text also allow dragging
        self.title_label.installEventFilter(self)
        self.setMouseTracking(True)

    def eventFilter(self, obj, event):
        if obj is self.title_label:
            if event.type() == QEvent.Type.MouseButtonPress:
                self.mousePressEvent(event)
                return True
            elif event.type() == QEvent.Type.MouseMove:
                self.mouseMoveEvent(event)
                return True
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self.mouseReleaseEvent(event)
                return True
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_position = event.globalPosition().toPoint() - self._parent.pos()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_position is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._parent.move(event.globalPosition().toPoint() - self._drag_position)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_position = None

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximize()

    def _minimize(self):
        self._parent.showMinimized()

    def _toggle_maximize(self):
        if self._parent.isMaximized():
            self._parent.showNormal()
            self.max_btn.setText("□")
        else:
            self._parent.showMaximized()
            self.max_btn.setText("❐")

    def _close(self):
        self._parent.close()

    def _show_menu(self):
        """Show the 3-dot context menu (replaces the old menu bar)."""
        menu = QMenu(self)

        # Rebuild menu from actions stored on the parent app
        if hasattr(self._parent, 'new_terminal_action'):
            menu.addAction(self._parent.new_terminal_action)
        if hasattr(self._parent, 'close_terminal_action'):
            menu.addAction(self._parent.close_terminal_action)

        menu.addSeparator()

        if hasattr(self._parent, 'toggle_library_action'):
            menu.addAction(self._parent.toggle_library_action)

        menu.addSeparator()

        if hasattr(self._parent, 'settings_action'):
            menu.addAction(self._parent.settings_action)

        menu.addSeparator()

        if hasattr(self._parent, 'quit_action'):
            menu.addAction(self._parent.quit_action)

        # Show menu below the button
        menu.exec(self.menu_btn.mapToGlobal(self.menu_btn.rect().bottomLeft()))


class SmartTerminalApp(QMainWindow):
    """The main Konsole-like window with smart library + real terminals."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Smart Terminal")
        self.resize(1400, 900)

        # Borderless modern look with rounded corners
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        # Frameless resize support
        self._resize_margin = 8
        self._resize_direction = None
        self._drag_position = None

        self._terminals: list[TerminalWidget] = []

        # Settings & Data
        self.settings_manager = SettingsManager()
        self.command_store = CommandStore()

        # LLM Categorizer (loaded asynchronously to avoid freezing UI)
        self.categorizer = CommandCategorizer()
        self._last_model_path = ""

        # Load model asynchronously on startup if configured
        initial_model = self.settings_manager.get_effective_llm_model_path()
        if initial_model:
            self._load_llm_model_async(initial_model)

        self._setup_ui()
        self._setup_actions()

        # Apply modern minimal dark theme (the big UI improvement)
        self._apply_modern_dark_theme()

        # Start with one terminal tab
        self._new_terminal()

    def _setup_ui(self) -> None:
        # Main container with rounded corners (for borderless window)
        container = QWidget()
        container.setObjectName("mainContainer")
        self.setCentralWidget(container)

        # Vertical layout inside the rounded container
        outer_layout = QVBoxLayout(container)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # Borderless title bar (modern minimal)
        self.title_bar = TitleBar(self)
        outer_layout.addWidget(self.title_bar)

        # Horizontal content area (library + terminals)
        content_widget = QWidget()
        main_layout = QHBoxLayout(content_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Main horizontal splitter: Library | Terminals
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        main_layout.addWidget(self.splitter)

        outer_layout.addWidget(content_widget)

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

        # "+" button next to tabs (replaces the old New Terminal toolbar button)
        self.new_tab_btn = QPushButton("+")
        self.new_tab_btn.setFixedSize(28, 22)
        self.new_tab_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: 1px solid #3c3c3c;
                color: #aaaaaa;
                font-size: 16px;
                font-weight: 300;
                border-radius: 4px;
                margin-right: 4px;
            }
            QPushButton:hover {
                background: #2a2a2a;
                color: #ffffff;
                border-color: #4a9eff;
            }
        """)
        self.new_tab_btn.clicked.connect(self._new_terminal)
        self.terminal_tabs.setCornerWidget(self.new_tab_btn, Qt.Corner.TopRightCorner)

        terminal_layout.addWidget(self.terminal_tabs)

        self.splitter.addWidget(terminal_container)
        self.splitter.setStretchFactor(1, 3)  # Give terminals more space

        # No bottom status bar in the minimal design
        self.setStatusBar(None)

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

    def _show_status(self, message: str, timeout: int = 2000):
        """Safe way to show temporary messages.
        Does nothing (or prints) when the bottom status bar has been removed.
        """
        try:
            sb = self.statusBar()
            if sb:
                sb.showMessage(message, timeout)
            else:
                # Minimal design: no bottom bar, so we just print
                print(f"[Smart Terminal] {message}")
        except Exception:
            pass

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

        # Update status (safe, no bottom bar in minimal mode)
        self._show_status(f"New terminal started (tab {index + 1})", 2000)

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

        self._show_status(f"Theme changed to: {new_theme.name}", 2500)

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

        self._show_status(f"Re-categorizing {len(uncategorized)} commands...", 2000)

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
        self._show_status("Re-categorization complete", 2500)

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
            self._show_status("Command re-categorized", 2000)
        else:
            self._show_status("Re-categorization failed", 2000)

    def _re_categorize_category(self, category_name: str):
        """Re-categorize all commands that currently belong to a specific category."""
        if not self.categorizer.is_available():
            QMessageBox.information(self, "LLM Not Available", "Please configure a model in Settings first.")
            return

        commands = self.command_store.get_by_category(category_name)
        if not commands:
            self._show_status(f"No commands found in category '{category_name}'", 2000)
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

        self._show_status(f"Re-categorizing {len(commands)} commands in '{category_name}'...", 0)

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
        self._show_status(f"Finished re-categorizing '{category_name}'", 3000)

    def _force_re_categorize_all(self):
        """Force re-categorization of ALL commands in the library (can be very slow)."""
        if not self.categorizer.is_available():
            QMessageBox.information(self, "LLM Not Available", "Please configure a model in Settings first.")
            return

        all_commands = self.command_store.get_recent(10000)
        if not all_commands:
            self._show_status("No commands in library", 2000)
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

        self._show_status(f"Re-categorizing all {len(all_commands)} commands...", 0)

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
        self._show_status("Finished re-categorizing all commands", 4000)

    def _on_model_loaded(self, success: bool, path: str):
        try:
            if success:
                # LLM is ready — we removed the bottom status label for minimalism
                self._show_status(f"LLM loaded: {Path(path).name}", 3000)

                # Auto re-categorize uncategorized commands
                self._auto_re_categorize_uncategorized()
            else:
                print(f"[Categorizer] Failed to load model: {path}")
        except RuntimeError:
            # UI objects may have been deleted
            pass

    def _update_llm_status(self, text: str, success: bool | None = None):
        # No longer used — bottom status bar was removed for minimal UI.
        # Keeping the method as a no-op to avoid breaking any remaining calls.
        pass

    def _insert_into_active_terminal(self, text: str) -> None:
        """Insert text into the currently focused terminal (without executing)."""
        current = self.terminal_tabs.currentWidget()
        if isinstance(current, TerminalWidget):
            current.send_text(text)
            current.setFocus()
            self._show_status(f"Inserted: {text[:50]}", 2000)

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

            self._show_status(f"Ran & captured: {command[:50]}", 2000)
        except Exception as e:
            print(f"[Library Run] Failed to persist command: {e}")
            self._show_status(f"Ran: {command[:50]}", 2000)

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
            self._show_status(f"Captured: {command_text[:60]}", 1500)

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

    def _apply_modern_dark_theme(self) -> None:
        """Apply a clean, minimalistic, modern dark theme across the entire app."""
        dark_stylesheet = """
            /* === Global === */
            QMainWindow, QWidget {
                background-color: #1e1e1e;
                color: #cccccc;
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
            }

            /* Rounded container for the entire borderless window */
            #mainContainer {
                background-color: #1e1e1e;
                border-radius: 10px;
                border: 1px solid #333333;
            }

            /* Custom borderless title bar */
            #titleBar {
                background-color: #252526;
                border-bottom: 1px solid #2d2d30;
                border-top-left-radius: 10px;
                border-top-right-radius: 10px;
            }

            /* Ensure bottom corners are also rounded */
            QSplitter {
                border-bottom-left-radius: 10px;
                border-bottom-right-radius: 10px;
            }

            /* === Menu Bar (blends under custom title bar) === */
            QMenuBar {
                background-color: #252526;
                border: none;
                border-bottom: 1px solid #2d2d30;
                padding: 2px 4px;
            }
            QMenuBar::item {
                padding: 5px 10px;
                background: transparent;
            }
            QMenuBar::item:selected {
                background: #2a2a2a;
            }

            /* === Menus === */
            QMenu {
                background-color: #252526;
                border: 1px solid #3c3c3c;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 24px 6px 12px;
            }
            QMenu::item:selected {
                background-color: #264f78;
                color: white;
            }

            /* === Toolbar - minimal and flat === */
            QToolBar {
                background-color: #252526;
                border: none;
                border-bottom: 1px solid #2d2d30;
                spacing: 2px;
                padding: 3px 8px;
            }
            QToolBar QToolButton {
                padding: 4px 8px;
                border-radius: 3px;
            }
            QToolBar QToolButton:hover {
                background-color: #2a2a2a;
            }

            /* === Splitter === */
            QSplitter::handle {
                background-color: #2d2d30;
                width: 1px;
            }
            QSplitter::handle:hover {
                background-color: #3c3c3c;
            }

            /* === Tabs - modern flat look === */
            QTabWidget::pane {
                border: 1px solid #2d2d30;
                background: #1e1e1e;
                top: -1px;
            }
            QTabBar {
                background: #252526;
            }
            QTabBar::tab {
                background: #252526;
                color: #aaaaaa;
                padding: 7px 16px;
                border: none;
                border-bottom: 3px solid transparent;
                margin-right: 1px;
                font-size: 12px;
            }
            QTabBar::tab:selected {
                background: #1e1e1e;
                color: #ffffff;
                border-bottom: 3px solid #4a9eff;
            }
            QTabBar::tab:hover:!selected {
                background: #2a2a2a;
                color: #cccccc;
            }
            QTabBar::close-button {
                image: none;
                subcontrol-position: right;
            }

            /* === Status Bar === */
            QStatusBar {
                background-color: #252526;
                border-top: 1px solid #2d2d30;
                color: #888888;
            }

            /* === Line Edit (search etc) - modern === */
            QLineEdit {
                background-color: #2d2d30;
                border: 1px solid #3c3c3c;
                border-radius: 5px;
                padding: 6px 10px;
                color: #e0e0e0;
                selection-background-color: #264f78;
            }
            QLineEdit:focus {
                border: 1px solid #4a9eff;
                background-color: #2a2a2a;
            }

            /* === Tree Widget (Command Library) === */
            QTreeWidget {
                background-color: #212121;
                border: none;
                outline: 0;
                font-size: 12.5px;
            }
            QTreeWidget::item {
                padding: 5px 8px;
                border-radius: 3px;
            }
            QTreeWidget::item:hover {
                background-color: #2a2a2a;
            }
            QTreeWidget::item:selected {
                background-color: #264f78;
                color: #ffffff;
            }
            QTreeWidget::item:selected:active {
                background-color: #264f78;
            }

            /* === Buttons - clean and minimal === */
            QPushButton {
                background-color: #2d2d30;
                border: 1px solid #3c3c3c;
                border-radius: 4px;
                padding: 5px 11px;
                color: #cccccc;
            }
            QPushButton:hover {
                background-color: #353538;
                border-color: #4a4a4d;
            }
            QPushButton:pressed {
                background-color: #1f1f1f;
            }

            /* Small icon buttons (refresh etc) */
            QPushButton#small {
                padding: 2px 6px;
                font-size: 13px;
            }

            /* === Labels === */
            QLabel {
                color: #cccccc;
            }

            /* === Scrollbars - thin and modern === */
            QScrollBar:vertical {
                background: #212121;
                width: 8px;
                margin: 0;
            }
            QScrollBar::handle:vertical {
                background: #4a4a4d;
                border-radius: 4px;
                min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #5a5a5d;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """
        self.setStyleSheet(dark_stylesheet)

    # ==================================================================
    # Frameless window resizing (makes all sides scalable)
    # ==================================================================

    def _get_resize_direction(self, pos: QPoint):
        """Determine which edge/corner the mouse is on for resizing."""
        rect = self.rect()
        margin = self._resize_margin

        left = pos.x() <= margin
        right = pos.x() >= rect.width() - margin
        top = pos.y() <= margin
        bottom = pos.y() >= rect.height() - margin

        if left and top:     return "top_left"
        if right and top:    return "top_right"
        if left and bottom:  return "bottom_left"
        if right and bottom: return "bottom_right"
        if left:   return "left"
        if right:  return "right"
        if top:    return "top"
        if bottom: return "bottom"
        return None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._resize_direction = self._get_resize_direction(event.pos())
            if self._resize_direction:
                self._drag_position = event.globalPosition().toPoint()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._resize_direction:
            # Perform resize
            global_pos = event.globalPosition().toPoint()
            diff = global_pos - self._drag_position
            geo = self.geometry()

            if "left" in self._resize_direction:
                geo.setLeft(geo.left() + diff.x())
            if "right" in self._resize_direction:
                geo.setRight(geo.right() + diff.x())
            if "top" in self._resize_direction:
                geo.setTop(geo.top() + diff.y())
            if "bottom" in self._resize_direction:
                geo.setBottom(geo.bottom() + diff.y())

            self.setGeometry(geo)
            self._drag_position = global_pos
            event.accept()
            return

        # Update cursor based on position
        direction = self._get_resize_direction(event.pos())
        self._update_resize_cursor(direction)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._resize_direction:
            self._resize_direction = None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _update_resize_cursor(self, direction):
        if not direction:
            self.unsetCursor()
            return

        cursors = {
            "left": Qt.CursorShape.SizeHorCursor,
            "right": Qt.CursorShape.SizeHorCursor,
            "top": Qt.CursorShape.SizeVerCursor,
            "bottom": Qt.CursorShape.SizeVerCursor,
            "top_left": Qt.CursorShape.SizeFDiagCursor,
            "bottom_right": Qt.CursorShape.SizeFDiagCursor,
            "top_right": Qt.CursorShape.SizeBDiagCursor,
            "bottom_left": Qt.CursorShape.SizeBDiagCursor,
        }
        self.setCursor(cursors.get(direction, Qt.CursorShape.ArrowCursor))

    def closeEvent(self, event) -> None:  # type: ignore[override]
        # Clean up all PTY sessions
        for term in self._terminals:
            term.cleanup()
        event.accept()
