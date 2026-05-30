"""Data models for the Smart Terminal app."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


CommandStatus = Literal["success", "error", "running"]


class Command(BaseModel):
    """A single executed command with metadata."""
    id: int | None = None
    command: str
    cwd: str
    timestamp: datetime = Field(default_factory=datetime.now)
    exit_code: int | None = None
    duration_ms: int | None = None
    status: CommandStatus = "success"

    # LLM + user categorization
    category: str = "uncategorized"
    subcategory: str | None = None
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None
    times_used: int = 1

    # Optional rich data
    output_preview: str | None = None   # first ~200 chars of output


class CommandGroup(BaseModel):
    """A logical group of commands (auto-created or user-created)."""
    name: str
    description: str | None = None
    icon: str = "📁"
    command_count: int = 0
    is_user_created: bool = False


class CategorizationResult(BaseModel):
    """Result from the LLM categorizer."""
    category: str
    subcategory: str | None = None
    tags: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str | None = None
