"""
Command Library sidebar — the "smart" part of Konsole on steroids.

This panel will eventually show:
- Auto-generated groups via LLM (git, docker, system, etc.)
- Search
- Recent / frequent / favorites
- One-click insert or execute in current terminal
"""

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem
from PyQt6.QtCore import Qt


class LibraryPanel(QWidget):
    """Sidebar containing the smart command library with grouping."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        title = QLabel("📚 Command Library")
        title.setStyleSheet("font-weight: bold; font-size: 13px; color: #569cd6;")
        layout.addWidget(title)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search commands...")
        layout.addWidget(self.search_box)

        self.group_list = QListWidget()
        self.group_list.setAlternatingRowColors(True)

        # Placeholder groups (will be replaced by real LLM + DB data)
        for group in [
            "🐙 git (42)",
            "🐳 docker (31)",
            "☸️  kubernetes (19)",
            "🐍 python (27)",
            "⚙️  system (64)",
            "🌐 network (15)",
            "📁 file ops (38)",
        ]:
            item = QListWidgetItem(group)
            self.group_list.addItem(item)

        layout.addWidget(self.group_list, stretch=1)

        hint = QLabel("This is currently placeholder data.\nReal auto-saving + LLM grouping coming next.")
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def add_command(self, command: str, category: str) -> None:
        """Public API to add a newly captured command (will be wired later)."""
        # For now just a stub
        pass
