"""
LLM-powered command categorizer using llama-cpp-python.

This module is responsible for taking a raw shell command + context
and returning structured categorization + a human-readable description.

Design goals:
- Fully local (no Ollama, no cloud)
- Graceful degradation if model is not available
- Fast enough for background use (small models recommended: 1.5B–3B)
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Optional

from smart_terminal.library.models import CategorizationResult, Command


class CommandCategorizer:
    """
    Wrapper around a local LLM for command understanding.

    Currently supports llama-cpp-python GGUF models.
    """

    def __init__(self, model_path: Optional[str] = None):
        self.model_path = model_path
        self._model = None
        self._model_lock = threading.Lock()
        self._available = False
        self._loading = False

        # Do not load synchronously in __init__ to avoid freezing the UI.
        # Call load_model() or load_model_async() explicitly.

    def is_available(self) -> bool:
        return self._available and self._model is not None

    def is_loading(self) -> bool:
        return self._loading

    def load_model(self, path: Optional[str] = None) -> bool:
        """Synchronously load the model. Should be called from a background thread."""
        if path:
            self.model_path = path

        if not self.model_path or not Path(self.model_path).exists():
            self._available = False
            return False

        self._loading = True
        success = self._try_load_model(self.model_path)
        self._loading = False
        return success

    def _try_load_model(self, path: str) -> bool:
        """Attempt to load the model. Returns True on success."""
        try:
            from llama_cpp import Llama

            print(f"[Categorizer] Loading LLM model: {path}")
            self._model = Llama(
                model_path=path,
                n_ctx=2048,
                n_threads=4,
                verbose=False,
            )
            self._available = True
            print("[Categorizer] Model loaded successfully.")
            return True
        except ImportError:
            print(
                "[Categorizer] ERROR: llama-cpp-python is not installed.\n"
                "Install it with:\n"
                "    uv pip install -e '.[llm]'\n"
                "or\n"
                "    uv sync --extra llm"
            )
            self._available = False
            self._model = None
            return False
        except Exception as e:
            print(f"[Categorizer] Failed to load model: {e}")
            self._available = False
            self._model = None
            return False

    def categorize(self, command: Command) -> Optional[CategorizationResult]:
        """
        Categorize a command and return structured result.
        Returns None if LLM is not available or fails.
        """
        if not self.is_available():
            return None

        prompt = self._build_prompt(command)

        try:
            with self._model_lock:
                output = self._model(
                    prompt,
                    max_tokens=256,
                    temperature=0.2,
                    stop=["</s>", "```"],
                )

            text = output["choices"][0]["text"].strip()
            return self._parse_response(text)

        except Exception as e:
            print(f"[Categorizer] Categorization failed: {e}")
            return None

    def _build_prompt(self, command: Command) -> str:
        """Construct a good prompt for command understanding."""
        return f"""You are an expert Linux shell command analyzer.

Analyze the following command and respond ONLY with a valid JSON object.

Command: {command.command}
Working directory: {command.cwd}

Respond with this exact JSON structure (no extra text):
{{
  "category": "short category like git, docker, system, python, network, file, etc.",
  "subcategory": "more specific action (optional)",
  "tags": ["tag1", "tag2"],
  "description": "One short sentence explaining what this command does in plain English."
}}
"""

    def _parse_response(self, text: str) -> Optional[CategorizationResult]:
        """Try to parse JSON from the model output."""
        try:
            # Sometimes models wrap JSON in ```json ... ```
            if "```" in text:
                text = text.split("```")[1].replace("json", "").strip()

            data = json.loads(text)

            return CategorizationResult(
                category=data.get("category", "uncategorized"),
                subcategory=data.get("subcategory"),
                tags=data.get("tags", []),
                confidence=0.75,
                reasoning=data.get("description"),
            )
        except Exception as e:
            print(f"[Categorizer] Failed to parse model output: {e}")
            print(f"Raw output: {text}")
            return None

    def generate_description(self, command: Command) -> Optional[str]:
        """Generate only a description (lighter than full categorization)."""
        if not self.is_available():
            return None

        prompt = f"""Explain what this shell command does in one short, clear sentence.

Command: {command.command}
Working directory: {command.cwd}

Answer with only the sentence, no JSON, no extra text.
"""

        try:
            with self._model_lock:
                output = self._model(
                    prompt,
                    max_tokens=80,
                    temperature=0.3,
                    stop=["\n", "."],
                )
            desc = output["choices"][0]["text"].strip()
            # Clean up
            if len(desc) > 180:
                desc = desc[:177] + "..."
            return desc
        except Exception as e:
            print(f"[Categorizer] Description generation failed: {e}")
            return None
