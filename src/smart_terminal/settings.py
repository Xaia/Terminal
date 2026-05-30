"""
Settings management for Smart Terminal.

This module provides:
- TerminalSettings dataclass
- SettingsManager for persistence
- Registry of available themes

Designed to be easily extended with new sections (shortcuts, behavior, etc.).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from smart_terminal.terminal.widget import (
    DARK_THEME,
    LIGHT_THEME,
    TerminalTheme,
)


# ---------------------------------------------------------------------------
# Theme Registry
# ---------------------------------------------------------------------------

AVAILABLE_THEMES: dict[str, TerminalTheme] = {
    "Dark": DARK_THEME,
    "Light": LIGHT_THEME,
    # Future themes can be added here easily:
    # "Solarized Dark": SOLARIZED_DARK,
    # "Gruvbox Dark": GRUVBOX_DARK,
}


def get_theme(name: str) -> TerminalTheme:
    """Get a theme by name, falling back to Dark."""
    return AVAILABLE_THEMES.get(name, DARK_THEME)


def get_theme_names() -> list[str]:
    """Return list of available theme names."""
    return list(AVAILABLE_THEMES.keys())


# ---------------------------------------------------------------------------
# Settings Dataclass
# ---------------------------------------------------------------------------

@dataclass
class TerminalSettings:
    """User preferences for Smart Terminal."""

    # Appearance
    theme_name: str = "Dark"

    # AI / LLM
    llm_model_path: str = ""   # Path to a .gguf file for command categorization

    # Future sections (placeholders for now)
    # shortcuts: dict[str, str] = field(default_factory=dict)
    # behavior: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TerminalSettings:
        # Only take known fields to stay forward-compatible
        known_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known_fields}
        return cls(**filtered)


# ---------------------------------------------------------------------------
# Settings Manager
# ---------------------------------------------------------------------------

class SettingsManager:
    """Handles loading, saving, and accessing user settings."""

    def __init__(self, config_dir: Path | None = None) -> None:
        if config_dir is None:
            config_dir = Path.home() / ".config" / "smart-terminal"

        self.config_dir = config_dir
        self.config_dir.mkdir(parents=True, exist_ok=True)

        self.settings_file = self.config_dir / "settings.json"
        self.settings = TerminalSettings()

        self.load()

    def load(self) -> None:
        """Load settings from disk."""
        if not self.settings_file.exists():
            self.settings = TerminalSettings()
            return

        try:
            data = json.loads(self.settings_file.read_text(encoding="utf-8"))
            self.settings = TerminalSettings.from_dict(data)
        except Exception:
            # If file is corrupt, fall back to defaults
            self.settings = TerminalSettings()

    def save(self) -> None:
        """Save current settings to disk."""
        try:
            data = self.settings.to_dict()
            self.settings_file.write_text(
                json.dumps(data, indent=2), encoding="utf-8"
            )
        except Exception as e:
            print(f"Warning: Failed to save settings: {e}")

    # --- Convenience accessors ---

    @property
    def current_theme(self) -> TerminalTheme:
        return get_theme(self.settings.theme_name)

    def set_theme(self, theme_name: str) -> None:
        """Set theme and persist immediately."""
        if theme_name in AVAILABLE_THEMES:
            self.settings.theme_name = theme_name
            self.save()

    # --- LLM / AI helpers ---

    @property
    def llm_model_path(self) -> str:
        return self.settings.llm_model_path or ""

    def set_llm_model_path(self, path: str) -> None:
        """Set the path to the LLM model and save."""
        self.settings.llm_model_path = path or ""
        self.save()

    def get_effective_llm_model_path(self) -> str:
        """Returns the configured model path, or falls back to common locations."""
        path = self.llm_model_path
        if path and Path(path).exists():
            return path

        # Fallback search
        candidates = [
            self.config_dir / "models" / "gemma-2-2b-it.Q4_K_M.gguf",
            self.config_dir / "models" / "phi-3.5-mini-instruct.Q4_K_M.gguf",
            self.config_dir / "models" / "qwen2.5-3b-instruct.Q4_K_M.gguf",
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)

        return ""

    # Future-friendly placeholders
    def get_setting(self, key: str, default: Any = None) -> Any:
        """Generic getter (useful for future nested settings)."""
        return getattr(self.settings, key, default)

    def set_setting(self, key: str, value: Any) -> None:
        """Generic setter + save."""
        if hasattr(self.settings, key):
            setattr(self.settings, key, value)
            self.save()
