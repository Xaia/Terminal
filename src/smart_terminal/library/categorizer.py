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
import re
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
                n_ctx=4096,           # Increased — Gemma-2-2B was trained on 8192
                n_threads=4,
                verbose=False,
            )
            self._available = True
            print("[Categorizer] Model loaded successfully.")
            return True
        except ImportError:
            print(
                "[Categorizer] llama-cpp-python is not installed.\n"
                "This usually means the installation was incomplete.\n"
                "Try running in the project folder:\n"
                "    uv sync\n"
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
        Falls back to heuristic if the model fails.
        """
        if not self.is_available():
            return self._heuristic_fallback(command)

        prompt = self._build_prompt(command)

        try:
            with self._model_lock:
                output = self._model(
                    prompt,
                    max_tokens=180,
                    temperature=0.15,
                    top_p=0.9,
                    stop=["\n\n", "</s>", "```"],
                )

            text = output["choices"][0]["text"].strip()
            result = self._parse_response(text)

            if result:
                return result
            else:
                return self._heuristic_fallback(command)

        except Exception as e:
            print(f"[Categorizer] Categorization failed: {e}")
            return self._heuristic_fallback(command)

    def _build_prompt(self, command: Command) -> str:
        """Construct a prompt that works reasonably well even with small models."""
        return f"""You are a helpful Linux command analyzer.

Given a shell command, reply with a short JSON object that categorizes it.

Command: {command.command}
Directory: {command.cwd}

Return ONLY valid JSON in this format (nothing else):
{{
  "category": "one of: git, docker, kubernetes, python, system, network, file, database, security, other",
  "subcategory": "short action name (optional)",
  "tags": ["1-3 short tags"],
  "description": "One clear sentence describing what the command does."
}}
"""

    def _parse_response(self, text: str) -> Optional[CategorizationResult]:
        """Very tolerant JSON parser for small models that often return messy output."""
        if not text or not text.strip():
            return None

        original = text

        # Try to extract the first JSON object
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]

        # Remove common junk
        text = text.replace("```json", "").replace("```", "").strip()

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            # Last-ditch attempt: try to fix common small-model mistakes
            try:
                # Remove trailing commas before }
                text = re.sub(r",\s*}", "}", text)
                # Remove trailing commas before ]
                text = re.sub(r",\s*]", "]", text)
                data = json.loads(text)
            except Exception:
                print(f"[Categorizer] Failed to parse model output.")
                print(f"Raw output: {original[:300]}")
                return None

        return CategorizationResult(
            category=data.get("category", "uncategorized").lower().strip(),
            subcategory=data.get("subcategory"),
            tags=[t.strip() for t in data.get("tags", []) if isinstance(t, str)],
            confidence=0.7,
            reasoning=data.get("description") or data.get("reasoning"),
        )

    def generate_description(self, command: Command) -> Optional[str]:
        """Generate a clean, human-friendly description for tooltips."""
        if not self.is_available():
            return None

        prompt = f"""In one short sentence, explain what this shell command does for a power user.

Command: {command.command}

Only output the sentence. Be concise and accurate.
"""

        try:
            with self._model_lock:
                output = self._model(
                    prompt,
                    max_tokens=60,
                    temperature=0.25,
                    stop=["\n\n", "\n"],
                )
            desc = output["choices"][0]["text"].strip().strip('"').strip("'")
            if len(desc) > 160:
                desc = desc[:157] + "..."
            return desc or None
        except Exception as e:
            print(f"[Categorizer] Description generation failed: {e}")
            return None

    def _heuristic_fallback(self, command: Command) -> CategorizationResult:
        """Simple rule-based categorization when the LLM fails."""
        cmd = command.command.lower().strip()

        if any(x in cmd for x in ["git ", "git-", "git add", "git commit", "git push"]):
            return CategorizationResult(category="git", tags=["vcs"])
        if any(x in cmd for x in ["docker", "podman", "docker-compose"]):
            return CategorizationResult(category="docker", tags=["container"])
        if any(x in cmd for x in ["kubectl", "helm", "k9s", "minikube"]):
            return CategorizationResult(category="kubernetes", tags=["k8s"])
        if any(x in cmd for x in ["python", "pip ", "uv ", "poetry", "pytest"]):
            return CategorizationResult(category="python", tags=["dev"])
        if any(x in cmd for x in ["systemctl", "journalctl", "dmesg", "lsblk", "df ", "free -"]):
            return CategorizationResult(category="system", tags=["admin"])
        if any(x in cmd for x in ["ssh ", "scp ", "rsync", "curl ", "wget ", "nmap"]):
            return CategorizationResult(category="network", tags=["net"])
        if any(x in cmd for x in ["ls ", "find ", "grep ", "awk ", "sed ", "cat ", "cp ", "mv ", "rm "]):
            return CategorizationResult(category="file", tags=["fs"])

        return CategorizationResult(category="other")
