"""SQLite-backed command store for the Smart Terminal."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from terminal.models import Command, CommandGroup


DB_PATH = Path.home() / ".config" / "smart-terminal" / "commands.db"


class CommandStore:
    """Persistent storage for commands and groups."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS commands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                command TEXT NOT NULL,
                cwd TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                exit_code INTEGER,
                duration_ms INTEGER,
                status TEXT NOT NULL DEFAULT 'success',
                category TEXT NOT NULL DEFAULT 'uncategorized',
                subcategory TEXT,
                tags TEXT,               -- JSON array
                notes TEXT,
                times_used INTEGER NOT NULL DEFAULT 1,
                output_preview TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_commands_category ON commands(category);
            CREATE INDEX IF NOT EXISTS idx_commands_timestamp ON commands(timestamp);
            CREATE INDEX IF NOT EXISTS idx_commands_command ON commands(command);

            CREATE TABLE IF NOT EXISTS groups (
                name TEXT PRIMARY KEY,
                description TEXT,
                icon TEXT DEFAULT '📁',
                is_user_created INTEGER DEFAULT 0
            );
        """)
        self._conn.commit()

    def save_command(self, cmd: Command) -> Command:
        """Insert or update a command. Returns the command with id populated."""
        tags_json = json.dumps(cmd.tags)

        if cmd.id is None:
            cur = self._conn.execute(
                """
                INSERT INTO commands (
                    command, cwd, timestamp, exit_code, duration_ms, status,
                    category, subcategory, tags, notes, times_used, output_preview
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cmd.command,
                    cmd.cwd,
                    cmd.timestamp.isoformat(),
                    cmd.exit_code,
                    cmd.duration_ms,
                    cmd.status,
                    cmd.category,
                    cmd.subcategory,
                    tags_json,
                    cmd.notes,
                    cmd.times_used,
                    cmd.output_preview,
                ),
            )
            cmd.id = cur.lastrowid
        else:
            self._conn.execute(
                """
                UPDATE commands SET
                    command=?, cwd=?, exit_code=?, duration_ms=?, status=?,
                    category=?, subcategory=?, tags=?, notes=?, times_used=?, output_preview=?
                WHERE id=?
                """,
                (
                    cmd.command, cmd.cwd, cmd.exit_code, cmd.duration_ms, cmd.status,
                    cmd.category, cmd.subcategory, tags_json, cmd.notes,
                    cmd.times_used, cmd.output_preview, cmd.id,
                ),
            )
        self._conn.commit()
        return cmd

    def get_recent_commands(self, limit: int = 100) -> list[Command]:
        cur = self._conn.execute(
            "SELECT * FROM commands ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
        return [self._row_to_command(row) for row in cur.fetchall()]

    def search_commands(self, query: str, limit: int = 50) -> list[Command]:
        like = f"%{query}%"
        cur = self._conn.execute(
            """
            SELECT * FROM commands
            WHERE command LIKE ? OR category LIKE ? OR notes LIKE ?
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            (like, like, like, limit),
        )
        return [self._row_to_command(row) for row in cur.fetchall()]

    def get_commands_by_category(self, category: str) -> list[Command]:
        cur = self._conn.execute(
            "SELECT * FROM commands WHERE category = ? ORDER BY timestamp DESC",
            (category,),
        )
        return [self._row_to_command(row) for row in cur.fetchall()]

    def get_all_groups(self) -> list[CommandGroup]:
        # For now we derive groups from categories + any user-created ones
        cur = self._conn.execute(
            """
            SELECT category as name, COUNT(*) as command_count
            FROM commands
            GROUP BY category
            ORDER BY command_count DESC
            """
        )
        groups: list[CommandGroup] = []
        for row in cur.fetchall():
            groups.append(CommandGroup(
                name=row["name"],
                command_count=row["command_count"],
                icon=self._icon_for_category(row["name"]),
            ))

        # Add any explicitly created user groups that have no commands yet
        cur2 = self._conn.execute(
            "SELECT name, description, icon, is_user_created FROM groups"
        )
        for row in cur2.fetchall():
            if not any(g.name == row["name"] for g in groups):
                groups.append(CommandGroup(
                    name=row["name"],
                    description=row["description"],
                    icon=row["icon"],
                    command_count=0,
                    is_user_created=bool(row["is_user_created"]),
                ))
        return groups

    def update_command_category(self, command_id: int, category: str, subcategory: str | None = None, tags: list[str] | None = None) -> None:
        if tags is None:
            tags = []
        self._conn.execute(
            "UPDATE commands SET category=?, subcategory=?, tags=? WHERE id=?",
            (category, subcategory, json.dumps(tags), command_id),
        )
        self._conn.commit()

    def increment_usage(self, command_id: int) -> None:
        self._conn.execute(
            "UPDATE commands SET times_used = times_used + 1 WHERE id = ?",
            (command_id,),
        )
        self._conn.commit()

    def _row_to_command(self, row: sqlite3.Row) -> Command:
        tags = json.loads(row["tags"]) if row["tags"] else []
        return Command(
            id=row["id"],
            command=row["command"],
            cwd=row["cwd"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            exit_code=row["exit_code"],
            duration_ms=row["duration_ms"],
            status=row["status"],
            category=row["category"],
            subcategory=row["subcategory"],
            tags=tags,
            notes=row["notes"],
            times_used=row["times_used"],
            output_preview=row["output_preview"],
        )

    def _icon_for_category(self, category: str) -> str:
        icons = {
            "git": "🌿",
            "docker": "🐳",
            "kubernetes": "☸️",
            "python": "🐍",
            "system": "⚙️",
            "network": "🌐",
            "file": "📁",
            "database": "🗄️",
            "cloud": "☁️",
            "security": "🔒",
        }
        for key, icon in icons.items():
            if key in category.lower():
                return icon
        return "📦"

    def close(self) -> None:
        self._conn.close()
