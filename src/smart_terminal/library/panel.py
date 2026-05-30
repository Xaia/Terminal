"""
Command Library sidebar — the "smart" part of Konsole on steroids.

This panel shows:
- Auto-generated groups via LLM (git, docker, system, etc.)
- Search
- Ability to insert/run commands into the active terminal
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu
)
from PyQt6.QtCore import Qt, pyqtSignal

from smart_terminal.library.store import CommandStore
from smart_terminal.library.models import CommandGroup


class LibraryPanel(QWidget):
    """Sidebar containing the smart command library with grouping."""

    # Signals for the main app to react to
    command_insert_requested = pyqtSignal(str)   # User wants to insert this command
    command_run_requested = pyqtSignal(str)      # User wants to run this command

    def __init__(self, store: CommandStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self._setup_ui()
        self.refresh()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        title = QLabel("📚 Command Library")
        title.setStyleSheet("font-weight: bold; font-size: 13px; color: #569cd6;")
        layout.addWidget(title)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search commands...")
        self.search_box.textChanged.connect(self._on_search_changed)
        layout.addWidget(self.search_box)

        self.group_list = QListWidget()
        self.group_list.setAlternatingRowColors(True)
        self.group_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.group_list.customContextMenuRequested.connect(self._show_context_menu)
        self.group_list.itemDoubleClicked.connect(self._on_item_double_clicked)

        layout.addWidget(self.group_list, stretch=1)

        self.status_label = QLabel("Loading...")
        self.status_label.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(self.status_label)

    def refresh(self) -> None:
        """Reload groups from the store."""
        self.group_list.clear()

        groups = self.store.get_all_groups()
        total_commands = sum(g.command_count for g in groups)

        for group in groups:
            item = QListWidgetItem(str(group))
            item.setData(Qt.ItemDataRole.UserRole, group)
            self.group_list.addItem(item)

        self.status_label.setText(f"{total_commands} commands across {len(groups)} groups")

    def _on_search_changed(self, text: str) -> None:
        """Simple live search - for now just filter the list."""
        text = text.lower().strip()
        for i in range(self.group_list.count()):
            item = self.group_list.item(i)
            group: CommandGroup = item.data(Qt.ItemDataRole.UserRole)
            match = text in group.name.lower() or text in (group.description or "").lower()
            item.setHidden(not match)

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        group: CommandGroup = item.data(Qt.ItemDataRole.UserRole)
        # For now, just insert the group name as placeholder.
        # Later this will open the list of commands in that group.
        self.command_insert_requested.emit(f"# Group: {group.name}")

    def _show_context_menu(self, pos) -> None:
        item = self.group_list.itemAt(pos)
        if not item:
            return

        menu = QMenu(self)
        group: CommandGroup = item.data(Qt.ItemDataRole.UserRole)

        insert_action = menu.addAction(f"Insert commands from '{group.name}'")
        run_action = menu.addAction(f"Run last command from '{group.name}'")

        action = menu.exec(self.group_list.mapToGlobal(pos))

        if action == insert_action:
            self.command_insert_requested.emit(f"# TODO: insert from {group.name}")
        elif action == run_action:
            self.command_run_requested.emit(f"echo 'Would run command from {group.name}'")

    def add_command(self, command: str, category: str) -> None:
        """Called externally when a new command is captured."""
        # For MVP we just refresh the whole list
        self.refresh()
