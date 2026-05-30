"""
Command Library sidebar — the "smart" part of Konsole on steroids.

Shows an expandable tree of categories → subcategories → actual commands.
Hover over commands to see details (cwd, exit code, notes, etc).
"""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem, QMenu, QMessageBox, QPushButton
)
from PyQt6.QtCore import Qt, pyqtSignal

from smart_terminal.library.store import CommandStore
from smart_terminal.library.models import Command, CommandGroup
from smart_terminal.library.categorizer import CommandCategorizer


class LibraryPanel(QWidget):
    """Sidebar containing the smart command library with grouping."""

    # Signals for the main app
    command_insert_requested = pyqtSignal(str)
    command_run_requested = pyqtSignal(str)
    re_categorize_requested = pyqtSignal(int)           # single command_id
    re_categorize_all_requested = pyqtSignal()          # re-categorize uncategorized
    re_categorize_category_requested = pyqtSignal(str)  # re-categorize all in a specific category
    force_re_categorize_all_requested = pyqtSignal()    # force re-categorize everything

    def __init__(self, store: CommandStore, categorizer: CommandCategorizer | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.categorizer = categorizer
        self._all_commands: list[Command] = []
        self._current_search_query: str | None = None
        self._setup_ui()
        self.refresh()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Clean minimal header
        header_layout = QHBoxLayout()
        header_layout.setSpacing(6)

        title = QLabel("Command Library")
        title.setStyleSheet("font-weight: 600; font-size: 12.5px; color: #4a9eff;")

        self.refresh_btn = QPushButton("⟳")
        self.refresh_btn.setFixedSize(26, 26)
        self.refresh_btn.setToolTip("Refresh / re-categorize with LLM")
        self.refresh_btn.setObjectName("small")
        self.refresh_btn.clicked.connect(self._on_refresh_clicked)

        self.recat_all_btn = QPushButton("Re-categorize All")
        self.recat_all_btn.setToolTip("Force full LLM re-categorization")
        self.recat_all_btn.setObjectName("small")
        self.recat_all_btn.clicked.connect(self._on_recat_all_clicked)

        header_layout.addWidget(title)
        header_layout.addStretch()
        header_layout.addWidget(self.refresh_btn)
        header_layout.addWidget(self.recat_all_btn)

        layout.addLayout(header_layout)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search or describe what you want (e.g. nvidia drivers)")
        self.search_box.textChanged.connect(self._on_search_changed)
        layout.addWidget(self.search_box)

        # Back button (search mode)
        self.back_btn = QPushButton("← Back to full library")
        self.back_btn.setVisible(False)
        self.back_btn.clicked.connect(self.show_library_view)
        layout.addWidget(self.back_btn)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAlternatingRowColors(False)  # Cleaner with the new dark theme
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.setToolTipDuration(8000)
        self.tree.setIndentation(12)

        layout.addWidget(self.tree, stretch=1)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #777; font-size: 10.5px;")
        layout.addWidget(self.status_label)

    def refresh(self) -> None:
        """Rebuild the entire category tree from the database."""
        self.show_library_view()

    def show_library_view(self):
        """Show the normal category tree (exit search mode)."""
        self.back_btn.setVisible(False)
        if hasattr(self, 'refresh_btn'):
            self.refresh_btn.setVisible(True)
        self._current_search_query = None
        self.tree.clear()
        self._all_commands = []

        groups = self.store.get_all_groups()
        total = 0

        for group in groups:
            commands = self.store.get_by_category(group.name)
            if not commands:
                continue

            self._all_commands.extend(commands)
            total += len(commands)

            cat_item = QTreeWidgetItem([f"{group.icon} {group.name} ({len(commands)})"])
            cat_item.setData(0, Qt.ItemDataRole.UserRole, group)
            cat_item.setExpanded(True)
            self.tree.addTopLevelItem(cat_item)

            by_sub: dict[str, list[Command]] = {}
            for cmd in commands:
                sub = cmd.subcategory or "general"
                by_sub.setdefault(sub, []).append(cmd)

            for sub_name, cmds in sorted(by_sub.items()):
                if sub_name == "general" and len(by_sub) == 1:
                    parent = cat_item
                else:
                    sub_item = QTreeWidgetItem([f"  {sub_name} ({len(cmds)})"])
                    sub_item.setData(0, Qt.ItemDataRole.UserRole, sub_name)
                    cat_item.addChild(sub_item)
                    parent = sub_item

                # Sort commands newest first (stable and useful for history-style library)
                for cmd in sorted(cmds, key=lambda c: c.timestamp, reverse=True):
                    cmd_text = cmd.command[:70] + ("…" if len(cmd.command) > 70 else "")
                    cmd_item = QTreeWidgetItem([cmd_text])
                    cmd_item.setData(0, Qt.ItemDataRole.UserRole, cmd)
                    tooltip = self._build_tooltip(cmd)
                    cmd_item.setToolTip(0, tooltip)
                    parent.addChild(cmd_item)

        self.status_label.setText(f"{total} commands across {len(groups)} categories")

    def _build_tooltip(self, cmd: Command) -> str:
        lines = [f"<b>{cmd.command}</b>"]

        # LLM description gets prominent treatment
        if cmd.description:
            lines.append("")
            lines.append(f"<b>What it does:</b> {cmd.description}")

        if cmd.notes:
            lines.append(f"<b>Notes:</b> {cmd.notes}")

        meta = []
        if cmd.cwd:
            meta.append(f"<b>cwd:</b> {cmd.cwd}")
        if cmd.exit_code is not None:
            status = "success" if cmd.exit_code == 0 else f"failed ({cmd.exit_code})"
            meta.append(f"<b>status:</b> {status}")
        if cmd.tags:
            meta.append(f"<b>tags:</b> {', '.join(cmd.tags)}")
        meta.append(f"<b>used:</b> {cmd.times_used}×")

        if meta:
            lines.append("")
            lines.extend(meta)

        return "<br>".join(lines)

    def _on_search_changed(self, text: str) -> None:
        text = text.strip()
        if not text:
            self.show_library_view()
            return

        # Natural language search using LLM if available and query looks like human intent
        if self.categorizer and self.categorizer.is_available() and self._looks_like_natural_language(text):
            self._do_semantic_search(text)
        else:
            self._filter_tree(self.tree.invisibleRootItem(), text.lower())

    def _filter_tree(self, item: QTreeWidgetItem, text: str) -> bool:
        """Recursively hide items that don't match the search."""
        visible = False

        for i in range(item.childCount()):
            child = item.child(i)
            if self._filter_tree(child, text):
                visible = True

        # Check this item itself
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(data, Command):
            match = text in data.command.lower() or \
                    text in (data.notes or "").lower() or \
                    text in (data.cwd or "").lower() or \
                    any(text in t for t in data.tags)
            item.setHidden(not match)
            if match:
                visible = True
        elif isinstance(data, (CommandGroup, str)):
            # Category or subcategory headers stay visible if any child matches
            item.setHidden(not visible)

        return visible

    def _looks_like_natural_language(self, text: str) -> bool:
        """Heuristic: if it doesn't look like a shell command, treat as natural language."""
        text = text.lower()
        shell_chars = ["|", ">", "<", "&", ";", "`", "$", "(", ")", "{", "}", "&&", "||"]
        if any(c in text for c in shell_chars):
            return False
        # Short and command-like words → probably a command
        words = text.split()
        if len(words) <= 2 and any(w in ["ls", "cd", "git", "docker", "cat", "rm", "cp"] for w in words):
            return False
        return len(text) > 4 or " " in text

    def _do_semantic_search(self, query: str) -> None:
        """Perform natural language search with two sections:
        1. From your library (existing commands)
        2. AI Suggestions (new commands the LLM recommends)
        """
        is_new_search = self._current_search_query != query

        self._current_search_query = query
        self.back_btn.setVisible(True)
        if hasattr(self, 'refresh_btn'):
            self.refresh_btn.setVisible(False)

        if is_new_search:
            self.tree.clear()
            loading = QTreeWidgetItem([f"🔍 Searching for: {query} ..."])
            self.tree.addTopLevelItem(loading)

        from PyQt6.QtCore import QThread, pyqtSignal

        class SemanticSearchWorker(QThread):
            results_ready = pyqtSignal(dict)

            def __init__(self, categorizer, store, query):
                super().__init__()
                self.categorizer = categorizer
                self.store = store
                self.query = query

            def run(self):
                candidates = self.store.get_recent(60)

                library_results = []
                ai_suggestions = []

                try:
                    library_results = self.categorizer.semantic_search(self.query, candidates, max_results=8)
                except Exception as e:
                    print(f"[Library] Semantic search failed: {e}")

                try:
                    if self.categorizer.is_available():
                        ai_suggestions = self.categorizer.suggest_new_commands(self.query, max_results=6)
                except Exception as e:
                    print(f"[Library] AI suggestions failed: {e}")

                self.results_ready.emit({
                    "library": library_results,
                    "ai": ai_suggestions,
                    "query": self.query
                })

        worker = SemanticSearchWorker(self.categorizer, self.store, query)
        worker.results_ready.connect(self._on_semantic_results)
        worker.start()

        if not hasattr(self, "_search_workers"):
            self._search_workers = []
        self._search_workers.append(worker)
        self._search_workers = [w for w in self._search_workers if w.isRunning()]

    def _on_semantic_results(self, data: dict):
        query = data.get("query", "")

        # Ignore stale results from previous searches
        if self._current_search_query != query:
            return

        library_results = data.get("library", [])
        ai_results = data.get("ai", [])

        # First time we get results for this query → build the two-section structure
        is_first_batch = self.tree.topLevelItemCount() == 0 or \
                         (self.tree.topLevelItemCount() > 0 and 
                          "Searching for" in self.tree.topLevelItem(0).text(0) or
                          "Thinking about" in self.tree.topLevelItem(0).text(0))

        if is_first_batch:
            self.tree.clear()

            # Library section
            if library_results:
                lib_root = QTreeWidgetItem([f"📚 From your library"])
                self.tree.addTopLevelItem(lib_root)
                lib_root.setExpanded(True)
                for item in library_results:
                    cmd: Command = item["command"]
                    why = item.get("why", "")
                    label = f"{cmd.command[:60]}{'…' if len(cmd.command) > 60 else ''}"
                    tree_item = QTreeWidgetItem([label])
                    tree_item.setData(0, Qt.ItemDataRole.UserRole, cmd)
                    tooltip = f"<b>Why relevant:</b> {why}<br><br>" + self._build_tooltip(cmd)
                    tree_item.setToolTip(0, tooltip)
                    lib_root.addChild(tree_item)
            else:
                no_lib = QTreeWidgetItem([f"📚 From your library — no strong matches for '{query}'"])
                self.tree.addTopLevelItem(no_lib)

            # AI Suggestions root (we will append to this later)
            ai_root = QTreeWidgetItem([f"🤖 AI Suggestions (new)"])
            self.tree.addTopLevelItem(ai_root)
            ai_root.setExpanded(True)
            ai_root.setData(0, Qt.ItemDataRole.UserRole, "ai_suggestions_root")

            # Add initial AI suggestions
            for suggestion in ai_results:
                self._add_ai_suggestion_to_tree(suggestion)
        else:
            # Subsequent batches → only append new AI suggestions
            for suggestion in ai_results:
                self._add_ai_suggestion_to_tree(suggestion)

        self.status_label.setText(f"Search results for: {query}")

    def _add_ai_suggestion_to_tree(self, suggestion: dict):
        """Append a new AI suggestion to the existing AI Suggestions branch without clearing other content."""
        ai_root = None
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.data(0, Qt.ItemDataRole.UserRole) == "ai_suggestions_root":
                ai_root = item
                break

        if ai_root is None:
            ai_root = QTreeWidgetItem([f"🤖 AI Suggestions (new)"])
            self.tree.addTopLevelItem(ai_root)
            ai_root.setExpanded(True)
            ai_root.setData(0, Qt.ItemDataRole.UserRole, "ai_suggestions_root")

        cmd_text = suggestion.get("command", "")
        desc = suggestion.get("description", "")
        why = suggestion.get("why", "")

        # Prevent exact duplicates
        for i in range(ai_root.childCount()):
            child = ai_root.child(i)
            existing = child.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(existing, dict) and existing.get("command") == cmd_text:
                return

        label = f"{cmd_text[:60]}{'…' if len(cmd_text) > 60 else ''}"
        tree_item = QTreeWidgetItem([label])
        tree_item.setData(0, Qt.ItemDataRole.UserRole, {
            "is_suggestion": True,
            "command": cmd_text,
            "description": desc,
            "why": why
        })
        tooltip = f"<b>Why relevant:</b> {why}<br><br><b>Description:</b> {desc}"
        tree_item.setToolTip(0, tooltip)
        ai_root.addChild(tree_item)

    def _on_item_double_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(data, Command):
            self.command_run_requested.emit(data.command)
        elif isinstance(data, dict) and data.get("is_suggestion"):
            # AI suggestion
            self.command_run_requested.emit(data.get("command", ""))

    def _show_context_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if not item:
            return

        data = item.data(0, Qt.ItemDataRole.UserRole)

        # AI Suggestion
        if isinstance(data, dict) and data.get("is_suggestion"):
            menu = QMenu(self)
            insert_action = menu.addAction("Insert into terminal")
            run_action = menu.addAction("Run in terminal")
            menu.addSeparator()
            copy_action = menu.addAction("Copy to clipboard")
            save_action = menu.addAction("Save to library")

            action = menu.exec(self.tree.mapToGlobal(pos))
            if not action:
                return

            cmd_text = data.get("command", "")
            if action == insert_action:
                self.command_insert_requested.emit(cmd_text)
            elif action == run_action:
                self.command_run_requested.emit(cmd_text)
            elif action == copy_action:
                from PyQt6.QtWidgets import QApplication
                QApplication.clipboard().setText(cmd_text)
            elif action == save_action:
                new_cmd = Command(command=cmd_text, cwd="~", description=data.get("description"))
                self.store.save_command(new_cmd)
                self.refresh()
            return

        # Category or Subcategory node
        if isinstance(data, CommandGroup) or isinstance(data, str):
            category_name = data.name if isinstance(data, CommandGroup) else data
            menu = QMenu(self)
            recat_action = menu.addAction(f"Re-categorize all in '{category_name}'")
            action = menu.exec(self.tree.mapToGlobal(pos))
            if action == recat_action:
                self.re_categorize_category_requested.emit(category_name)
            return

        # Normal Command
        if not isinstance(data, Command):
            return

        menu = QMenu(self)
        insert_action = menu.addAction("Insert into terminal")
        run_action = menu.addAction("Run in terminal")
        menu.addSeparator()
        copy_action = menu.addAction("Copy to clipboard")
        fav_text = "★ Remove from favorites" if data.is_favorite else "★ Add to favorites"
        fav_action = menu.addAction(fav_text)
        menu.addSeparator()
        re_categorize_action = menu.addAction("Re-categorize with LLM")
        edit_action = menu.addAction("Edit notes / tags...")
        hide_action = menu.addAction("Hide this command")
        delete_action = menu.addAction("Delete permanently")

        action = menu.exec(self.tree.mapToGlobal(pos))
        if not action:
            return

        if action == insert_action:
            self.command_insert_requested.emit(data.command)
        elif action == run_action:
            self.command_run_requested.emit(data.command)
        elif action == copy_action:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(data.command)
        elif action == fav_action:
            self.store.set_favorite(data.id, not data.is_favorite)
            self.refresh()
        elif action == re_categorize_action:
            if data.id is not None:
                self.re_categorize_requested.emit(data.id)
        elif action == edit_action:
            print(f"[TODO] Open edit dialog for command #{data.id}")
        elif action == hide_action:
            self.store.set_favorite(data.id, True)
            self.refresh()
        elif action == delete_action:
            if data.id is not None:
                reply = QMessageBox.question(
                    self,
                    "Delete Command",
                    f"Delete this command permanently?\n\n{data.command}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No
                )
                if reply == QMessageBox.StandardButton.Yes:
                    self.store.delete_command(data.id)
                    self.refresh()

        action = menu.exec(self.tree.mapToGlobal(pos))
        if not action:
            return

        if action == insert_action:
            self.command_insert_requested.emit(data.command)
        elif action == run_action:
            self.command_run_requested.emit(data.command)
        elif action == copy_action:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(data.command)
        elif action == fav_action:
            self.store.set_favorite(data.id, not data.is_favorite)
            self.refresh()
        elif action == re_categorize_action:
            if data.id is not None:
                self.re_categorize_requested.emit(data.id)
        elif action == edit_action:
            print(f"[TODO] Open edit dialog for command #{data.id}")
        elif action == hide_action:
            self.store.set_favorite(data.id, True)  # reuse for now as hidden
            self.refresh()
        elif action == delete_action:
            if data.id is not None:
                reply = QMessageBox.question(
                    self,
                    "Delete Command",
                    f"Delete this command permanently?\n\n{data.command}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No
                )
                if reply == QMessageBox.StandardButton.Yes:
                    self.store.delete_command(data.id)
                    self.refresh()

    def add_command(self, command: str, category: str) -> None:
        """External hook when a command is captured."""
        self.refresh()

    def _on_refresh_clicked(self):
        """Re-categorize only currently uncategorized commands (fast)."""
        self.re_categorize_all_requested.emit()

    def _on_recat_all_clicked(self):
        """Force re-categorize ALL commands using the LLM (can be slow)."""
        self.force_re_categorize_all_requested.emit()

    # New signal for bulk re-categorization
    re_categorize_all_requested = pyqtSignal()
