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
                n_ctx=8192,           # Match the model's training context to avoid truncation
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
        """Prompt that allows the LLM to create sensible new categories (e.g. nvidia, gpu, bluetooth) when appropriate."""
        return f"""You are an expert at understanding and organizing Linux shell commands.

Command: {command.command}
Working directory: {command.cwd}

Task:
- Choose or create a short, sensible category for this command.
- Prefer common categories when they fit well: git, docker, kubernetes, python, system, network, file, database, security, package.
- If the command relates to specific hardware, tools, or domains (e.g. nvidia, gpu, bluetooth, audio, webcam, printer, virtualization, etc.), create a clear new category like "nvidia", "gpu", "bluetooth", etc.
- Use "subcategory" when it adds useful detail (e.g. nvidia → "query" or "settings").
- Write a clear one-sentence "description".

Return ONLY valid JSON in this exact format (nothing else):
{{
  "category": "nvidia",
  "subcategory": "query",
  "tags": ["gpu", "monitoring"],
  "description": "Displays detailed information about NVIDIA GPUs, processes, and memory usage."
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
        """Generate a clear, useful description for tooltips and search."""
        if not self.is_available():
            return None

        prompt = f"""Explain in one clear, practical sentence what this command does for a Linux power user.

Command: {command.command}
Directory: {command.cwd}

Output ONLY the sentence. No JSON, no quotes, no extra text.
"""

        try:
            with self._model_lock:
                output = self._model(
                    prompt,
                    max_tokens=70,
                    temperature=0.2,
                    stop=["\n\n", "\n"],
                )
            desc = output["choices"][0]["text"].strip().strip('"').strip("'")
            if len(desc) > 180:
                desc = desc[:177] + "..."
            return desc if desc else None
        except Exception as e:
            print(f"[Categorizer] Description generation failed: {e}")
            return None

    def semantic_search(self, query: str, commands: list[Command], max_results: int = 8) -> list[dict]:
        """
        Natural language search over saved commands.
        Uses keyword pre-filter + LLM reranking.
        Very tolerant parsing because small models are bad at perfect JSON.
        """
        if not self.is_available() or not commands:
            return []

        query_lower = query.lower()

        # Fast keyword pre-filter
        scored = []
        for c in commands:
            haystack = f"{c.command} {c.description or ''} {' '.join(c.tags)}".lower()
            score = sum(1 for word in query_lower.split() if word in haystack)
            if score > 0:
                scored.append((score, c))

        if not scored:
            # No keyword overlap at all with the query.
            # Do not return random high-usage commands — this pollutes the "From your library" section.
            return []

        scored.sort(key=lambda x: (-x[0], -x[1].times_used))
        top_candidates = [c for _, c in scored[:12]]

        if not top_candidates:
            return []

        # Build a simpler, more forgiving prompt
        command_list = "\n".join(
            f"- ID:{c.id} CMD:{c.command} DESC:{c.description or 'no description'}"
            for c in top_candidates
        )

        prompt = f"""User is searching for: "{query}"

Here are saved commands from their history:
{command_list}

Return ONLY the commands that are **actually relevant** to the query. Be strict.
If almost nothing is relevant, return an empty array [].

Output format:
[
  {{"id": 123, "why": "Brief reason it helps with the query", "rank": 1}},
  ...
]

Only output the JSON array. Do not add explanations outside the array.
"""

        try:
            with self._model_lock:
                output = self._model(
                    prompt,
                    max_tokens=300,
                    temperature=0.2,
                    stop=["\n\n"],
                )
            text = output["choices"][0]["text"].strip()

            # Very tolerant extraction of JSON array
            start = text.find("[")
            end = text.rfind("]")
            if start != -1 and end != -1 and end > start:
                text = text[start:end+1]

            # Remove common junk
            text = text.replace("```json", "").replace("```", "").strip()

            # Try to fix common small-model JSON mistakes
            text = re.sub(r",\s*]", "]", text)
            text = re.sub(r",\s*}", "}", text)

            results = json.loads(text) if text else []

            id_to_cmd = {c.id: c for c in top_candidates}
            enriched = []
            for r in results:
                cid = r.get("id") or r.get("ID")
                if cid in id_to_cmd:
                    enriched.append({
                        "command": id_to_cmd[cid],
                        "why": r.get("why", r.get("reason", "Relevant match")),
                        "suggested_order": r.get("rank", r.get("order", 99))
                    })

            if not enriched:
                # Fallback: return top keyword matches
                return [{"command": c, "why": "Keyword match", "suggested_order": i}
                        for i, (_, c) in enumerate(scored[:max_results])]

            return sorted(enriched, key=lambda x: x.get("suggested_order", 99))[:max_results]

        except Exception as e:
            print(f"[Categorizer] Semantic search failed: {e}")
            # Graceful fallback
            return [{"command": c, "why": "Keyword match", "suggested_order": i}
                    for i, (_, c) in enumerate(scored[:max_results])]

    def suggest_new_commands(self, query: str, max_results: int = 6) -> list[dict]:
        """
        Ask the LLM to generate brand new useful commands for a natural language query.
        Very tolerant parsing.
        """
        if not self.is_available():
            return []

        prompt = f"""User is looking for help with: "{query}"

Suggest up to {max_results} useful, practical shell commands.
For each command provide:
- command
- description (one clear sentence)
- why (short reason it's relevant)
- category (use common ones like package, system, nvidia, gpu, etc. or create a sensible short one)

Return ONLY a JSON array:
[
  {{
    "command": "nvidia-smi -l 1",
    "description": "Continuously monitors NVIDIA GPU status every second.",
    "why": "Useful for watching GPU usage in real time.",
    "category": "nvidia"
  }},
  ...
]
"""

        try:
            with self._model_lock:
                output = self._model(
                    prompt,
                    max_tokens=350,
                    temperature=0.25,
                )
            text = output["choices"][0]["text"].strip()

            start = text.find("[")
            end = text.rfind("]")
            if start != -1 and end != -1:
                text = text[start:end+1]

            text = text.replace("```json", "").replace("```", "").strip()
            text = re.sub(r",\s*]", "]", text)
            text = re.sub(r",\s*}", "}", text)

            suggestions = json.loads(text) if text else []
            return suggestions[:max_results]
        except Exception as e:
            print(f"[Categorizer] suggest_new_commands failed: {e}")
            return []

    def _heuristic_fallback(self, command: Command) -> CategorizationResult:
        """Stronger rule-based categorization for common cases (used as fallback)."""
        cmd = command.command.lower().strip()

        # Package managers - very high priority
        package_managers = ["dnf ", "yum ", "apt ", "apt-get", "pacman", "zypper ", "apk ", "flatpak ", "snap "]
        if any(pm in cmd for pm in package_managers):
            sub = None
            if any(x in cmd for x in ["update", "upgrade", "dist-upgrade"]):
                sub = "update"
            elif any(x in cmd for x in ["install", "reinstall"]):
                sub = "install"
            elif any(x in cmd for x in ["remove", "purge", "erase", "autoremove"]):
                sub = "remove"
            elif any(x in cmd for x in ["search", "info", "show"]):
                sub = "search"
            return CategorizationResult(category="package", subcategory=sub, tags=["system", "package"])

        if any(x in cmd for x in ["git ", "git-", "git add", "git commit", "git push", "git pull", "git status"]):
            return CategorizationResult(category="git", tags=["vcs"])
        if any(x in cmd for x in ["docker", "podman", "docker-compose"]):
            return CategorizationResult(category="docker", tags=["container"])
        if any(x in cmd for x in ["kubectl", "helm", "k9s", "minikube"]):
            return CategorizationResult(category="kubernetes", tags=["k8s"])
        if any(x in cmd for x in ["python", "pip ", "uv ", "poetry", "pytest"]):
            return CategorizationResult(category="python", tags=["dev"])
        if any(x in cmd for x in ["systemctl", "journalctl", "dmesg", "lsblk", "df ", "free -", "top ", "htop", "ps "]):
            return CategorizationResult(category="system", tags=["admin"])
        if any(x in cmd for x in ["ssh ", "scp ", "rsync", "curl ", "wget ", "nmap", "ping "]):
            return CategorizationResult(category="network", tags=["net"])

        # Hardware / GPU related
        if any(x in cmd for x in ["nvidia", "nvidia-smi", "nvidia-settings", "lspci", "lshw"]):
            return CategorizationResult(category="nvidia", tags=["gpu", "hardware"])
        if any(x in cmd for x in ["ls ", "find ", "grep ", "awk ", "sed ", "cat ", "cp ", "mv ", "rm ", "mkdir", "chmod", "chown"]):
            return CategorizationResult(category="file", tags=["fs"])

        return CategorizationResult(category="other")
