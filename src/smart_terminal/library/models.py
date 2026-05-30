"""
Data models for the Command Library.

These are the core domain objects for the smart command feature.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator


class Command(BaseModel):
    """A single executed command with rich metadata."""

    id: int | None = None

    # Core command data
    command: str
    cwd: str
    timestamp: datetime = Field(default_factory=datetime.now)

    # Execution metadata
    exit_code: int | None = None
    duration_ms: int | None = None

    # LLM + user categorization
    category: str = "uncategorized"
    subcategory: str | None = None
    tags: list[str] = Field(default_factory=list)

    # User enrichment
    notes: str | None = None
    description: str | None = None   # LLM-generated plain English description
    is_favorite: bool = False
    is_hidden: bool = False

    # Usage stats
    times_used: int = 1

    # Optional rich data
    output_preview: str | None = None  # First ~300 chars of output

    @field_validator("command")
    @classmethod
    def normalize_command(cls, v: str) -> str:
        """Basic normalization of the command string."""
        return v.strip()

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, v: list[str]) -> list[str]:
        """Deduplicate and clean tags."""
        seen = set()
        cleaned = []
        for tag in v:
            t = tag.strip().lower()
            if t and t not in seen:
                seen.add(t)
                cleaned.append(t)
        return cleaned

    def to_dict(self) -> dict[str, Any]:
        """Convert to dict suitable for SQLite storage."""
        data = self.model_dump()
        data["tags"] = ",".join(self.tags) if self.tags else ""
        data["timestamp"] = self.timestamp.isoformat()
        return data

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Command:
        """Create Command from a database row."""
        data = dict(row)
        if isinstance(data.get("tags"), str):
            data["tags"] = [t for t in data["tags"].split(",") if t] if data["tags"] else []
        if isinstance(data.get("timestamp"), str):
            data["timestamp"] = datetime.fromisoformat(data["timestamp"])
        return cls(**data)


class CommandGroup(BaseModel):
    """A logical grouping of commands (usually auto-created by LLM)."""

    name: str
    description: str | None = None
    icon: str = "📦"
    command_count: int = 0
    is_user_created: bool = False

    def __str__(self) -> str:
        return f"{self.icon} {self.name} ({self.command_count})"


class CategorizationResult(BaseModel):
    """Result returned by the LLM categorizer."""

    category: str
    subcategory: str | None = None
    tags: list[str] = Field(default_factory=list)
    confidence: float = 0.7
    reasoning: str | None = None
