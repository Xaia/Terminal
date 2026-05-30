"""
LLM-powered command categorizer.

Uses a small, fully local open-source model (via llama-cpp-python)
to automatically group and tag commands.

This is the core of the "smart" in Smart Terminal.

Model recommendation (small + excellent at this task):
- gemma-2-2b-it.Q4_K_M.gguf   (~1.6 GB)
- Phi-3.5-mini-instruct.Q4_K_M.gguf
"""

from __future__ import annotations

from typing import Optional


class CommandCategorizer:
    """
    Thin wrapper around a local LLM for command classification.

    In the final version this will use llama-cpp-python with a small GGUF.
    For now it provides a heuristic fallback + clear interface.
    """

    def __init__(self, model_path: Optional[str] = None) -> None:
        self.model_path = model_path
        self._model = None  # Will be a Llama instance when loaded

        self._heuristic_categories = {
            "git": ["git ", "git-", "git-"],
            "docker": ["docker", "podman", "docker-compose"],
            "kubernetes": ["kubectl", "helm", "k9s"],
            "python": ["python", "pip", "uv ", "poetry", "pytest"],
            "system": ["systemctl", "journalctl", "dmesg", "lsblk", "df ", "free "],
            "network": ["curl", "wget", "ssh ", "scp ", "rsync", "nmap", "ping "],
            "file": ["ls ", "find ", "grep ", "awk ", "sed ", "cat ", "cp ", "mv ", "rm "],
        }

    def categorize(self, command: str, cwd: str = "") -> dict:
        """
        Return categorization for a command.

        Returns:
            {
                "category": "git",
                "subcategory": "commit",
                "tags": ["fix", "urgent"],
                "confidence": 0.92
            }
        """
        cmd = command.strip().lower()

        # Very basic heuristic (will be replaced by real LLM call)
        for category, keywords in self._heuristic_categories.items():
            if any(kw in cmd for kw in keywords):
                return {
                    "category": category,
                    "subcategory": None,
                    "tags": [],
                    "confidence": 0.65,
                }

        return {
            "category": "misc",
            "subcategory": None,
            "tags": [],
            "confidence": 0.4,
        }

    def is_available(self) -> bool:
        """Whether a real LLM model is loaded."""
        return self._model is not None

    def load_model(self, path: str) -> bool:
        """Load a llama.cpp GGUF model. Will be implemented properly next."""
        # TODO: from llama_cpp import Llama
        self.model_path = path
        return False  # Not implemented yet
