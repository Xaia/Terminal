"""
SQLite-backed persistent storage for the Command Library.

This is the single source of truth for all saved commands.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from smart_terminal.library.models import Command, CommandGroup


class CommandStore:
    """
    High-level interface for storing and querying commands.

    Designed to be fast for the common cases:
    - Insert new command
    - Search / filter
    - Update categorization or metadata
    """

    def __init__(self, db_path: Path | None = None) -> None:
        if db_path is None:
            db_path = Path.home() / ".config" / "smart-terminal" / "commands.db"

        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        """Create tables if they don't exist. Also handles basic schema upgrades."""
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS commands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                command TEXT NOT NULL,
                cwd TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                exit_code INTEGER,
                duration_ms INTEGER,
                category TEXT NOT NULL DEFAULT 'uncategorized',
                subcategory TEXT,
                tags TEXT,
                notes TEXT,
                description TEXT,
                is_favorite INTEGER NOT NULL DEFAULT 0,
                is_hidden INTEGER NOT NULL DEFAULT 0,
                times_used INTEGER NOT NULL DEFAULT 1,
                output_preview TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_commands_category ON commands(category);
            CREATE INDEX IF NOT EXISTS idx_commands_timestamp ON commands(timestamp);
            CREATE INDEX IF NOT EXISTS idx_commands_command ON commands(command);
            CREATE INDEX IF NOT EXISTS idx_commands_cwd ON commands(cwd);

            CREATE TABLE IF NOT EXISTS groups (
                name TEXT PRIMARY KEY,
                description TEXT,
                icon TEXT DEFAULT '📦',
                is_user_created INTEGER DEFAULT 0
            );
        """)

        # Lightweight migration for older dev databases
        try:
            self._conn.execute("SELECT is_favorite FROM commands LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE commands ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0")
            self._conn.execute("ALTER TABLE commands ADD COLUMN is_hidden INTEGER NOT NULL DEFAULT 0")

        try:
            self._conn.execute("SELECT description FROM commands LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE commands ADD COLUMN description TEXT")

        self._conn.commit()

    # ------------------------------------------------------------------
    # Write operations
    # ------------------------------------------------------------------

    def save_command(self, cmd: Command) -> Command:
        """Insert or update a command. Returns the command with id populated."""
        data = cmd.to_dict()

        if cmd.id is None:
            cur = self._conn.execute(
                """
                INSERT INTO commands (
                    command, cwd, timestamp, exit_code, duration_ms,
                    category, subcategory, tags, notes,
                    is_favorite, is_hidden, times_used, output_preview
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["command"],
                    data["cwd"],
                    data["timestamp"],
                    data["exit_code"],
                    data["duration_ms"],
                    data["category"],
                    data["subcategory"],
                    data["tags"],
                    data["notes"],
                    1 if data["is_favorite"] else 0,
                    1 if data["is_hidden"] else 0,
                    data["times_used"],
                    data["output_preview"],
                ),
            )
            cmd.id = cur.lastrowid
        else:
            self._conn.execute(
                """
                UPDATE commands SET
                    command=?, cwd=?, exit_code=?, duration_ms=?,
                    category=?, subcategory=?, tags=?, notes=?,
                    is_favorite=?, is_hidden=?, times_used=?, output_preview=?
                WHERE id=?
                """,
                (
                    data["command"],
                    data["cwd"],
                    data["exit_code"],
                    data["duration_ms"],
                    data["category"],
                    data["subcategory"],
                    data["tags"],
                    data["notes"],
                    1 if data["is_favorite"] else 0,
                    1 if data["is_hidden"] else 0,
                    data["times_used"],
                    data["output_preview"],
                    cmd.id,
                ),
            )

        self._conn.commit()
        return cmd

    def save_or_increment(self, cmd: Command, dedup_window_minutes: int = 120) -> Command:
        """
        Smart save:
        - If a very similar command was recently run in the same cwd, increment its usage instead of creating a duplicate.
        - Otherwise insert a new row.
        """
        # Look for an existing recent command with same text + cwd
        cutoff = (datetime.now() - __import__("datetime").timedelta(minutes=dedup_window_minutes)).isoformat()

        cur = self._conn.execute(
            """
            SELECT id, times_used FROM commands
            WHERE command = ? AND cwd = ? AND timestamp > ?
            ORDER BY timestamp DESC
            LIMIT 1
            """,
            (cmd.command, cmd.cwd, cutoff)
        )
        row = cur.fetchone()

        if row:
            # Found a recent duplicate → just bump usage and timestamp
            cmd_id = row["id"]
            self._conn.execute(
                """
                UPDATE commands
                SET times_used = times_used + 1,
                    timestamp = ?,
                    exit_code = COALESCE(?, exit_code),
                    duration_ms = COALESCE(?, duration_ms)
                WHERE id = ?
                """,
                (datetime.now().isoformat(), cmd.exit_code, cmd.duration_ms, cmd_id)
            )
            self._conn.commit()

            # Return updated command
            updated = self.get_command(cmd_id)
            return updated if updated else cmd
        else:
            # No recent duplicate → normal insert
            return self.save_command(cmd)

    def increment_usage(self, command_id: int) -> None:
        """Increment the times_used counter."""
        self._conn.execute(
            "UPDATE commands SET times_used = times_used + 1 WHERE id = ?",
            (command_id,),
        )
        self._conn.commit()

    def update_category(
        self,
        command_id: int,
        *,
        category: str | None = None,
        subcategory: str | None = None,
        tags: list[str] | None = None,
        description: str | None = None,
    ) -> None:
        """Update categorization fields for a command (including LLM description)."""
        sets = []
        params: list[Any] = []

        if category is not None:
            sets.append("category = ?")
            params.append(category)
        if subcategory is not None:
            sets.append("subcategory = ?")
            params.append(subcategory)
        if tags is not None:
            sets.append("tags = ?")
            params.append(",".join(tags))
        if description is not None:
            sets.append("description = ?")
            params.append(description)

        if not sets:
            return

        params.append(command_id)
        sql = f"UPDATE commands SET {', '.join(sets)} WHERE id = ?"
        self._conn.execute(sql, params)
        self._conn.commit()

    def set_favorite(self, command_id: int, is_favorite: bool) -> None:
        self._conn.execute(
            "UPDATE commands SET is_favorite = ? WHERE id = ?",
            (1 if is_favorite else 0, command_id),
        )
        self._conn.commit()

    # ------------------------------------------------------------------
    # Read operations
    # ------------------------------------------------------------------

    def get_recent(self, limit: int = 100) -> list[Command]:
        cur = self._conn.execute(
            "SELECT * FROM commands ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
        return [Command.from_row(row) for row in cur.fetchall()]

    def search(self, query: str, limit: int = 200) -> list[Command]:
        """Simple search across command text, cwd, and notes."""
        like = f"%{query}%"
        cur = self._conn.execute(
            """
            SELECT * FROM commands
            WHERE command LIKE ? OR cwd LIKE ? OR notes LIKE ? OR tags LIKE ?
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            (like, like, like, like, limit),
        )
        return [Command.from_row(row) for row in cur.fetchall()]

    def get_by_category(self, category: str) -> list[Command]:
        cur = self._conn.execute(
            "SELECT * FROM commands WHERE category = ? ORDER BY timestamp DESC",
            (category,),
        )
        return [Command.from_row(row) for row in cur.fetchall()]

    def get_favorites(self) -> list[Command]:
        cur = self._conn.execute(
            "SELECT * FROM commands WHERE is_favorite = 1 ORDER BY timestamp DESC"
        )
        return [Command.from_row(row) for row in cur.fetchall()]

    def get_all_groups(self) -> list[CommandGroup]:
        """Return groups based on current categories + any user-created groups.
        Always sorted alphabetically for predictable UI.
        """
        cur = self._conn.execute(
            """
            SELECT category as name, COUNT(*) as command_count
            FROM commands
            WHERE is_hidden = 0
            GROUP BY category
            ORDER BY name ASC
            """
        )

        groups: list[CommandGroup] = []
        for row in cur.fetchall():
            groups.append(
                CommandGroup(
                    name=row["name"],
                    command_count=row["command_count"],
                    icon=self._icon_for_category(row["name"]),
                )
            )

        # Add any explicitly created user groups that have no commands yet
        cur2 = self._conn.execute(
            "SELECT name, description, icon, is_user_created FROM groups"
        )
        for row in cur2.fetchall():
            if not any(g.name == row["name"] for g in groups):
                groups.append(
                    CommandGroup(
                        name=row["name"],
                        description=row["description"],
                        icon=row["icon"] or "📁",
                        command_count=0,
                        is_user_created=bool(row["is_user_created"]),
                    )
                )

        # Final alphabetic sort (in case user groups were appended)
        groups.sort(key=lambda g: g.name.lower())
        return groups

    def get_command(self, command_id: int) -> Command | None:
        cur = self._conn.execute("SELECT * FROM commands WHERE id = ?", (command_id,))
        row = cur.fetchone()
        return Command.from_row(row) if row else None

    def delete_command(self, command_id: int) -> bool:
        """Delete a command permanently. Returns True if something was deleted."""
        cur = self._conn.execute("DELETE FROM commands WHERE id = ?", (command_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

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
        cat_lower = category.lower()
        for key, icon in icons.items():
            if key in cat_lower:
                return icon
        return "📦"

    def close(self) -> None:
        self._conn.close()
