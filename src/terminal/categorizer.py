"""LLM-powered command categorization using Ollama."""

import json
from typing import Any

import ollama

from terminal.models import CategorizationResult


DEFAULT_MODEL = "qwen3.5-claude-distilled:latest"   # User's current model - fast enough?

SYSTEM_PROMPT = """You are an expert Linux power user that categorizes shell commands.

Your job is to take a shell command the user just ran and return a structured categorization.

Rules:
- Use short, useful category names (e.g. "git", "docker", "system", "python", "network", "kubernetes", "file-management", "database", "security").
- Prefer existing common categories when they fit.
- If the command is very specific or one-off, you can create a reasonable new category.
- Always include 0-4 concise tags.
- Be honest with confidence (0.0–1.0).

Respond ONLY with valid JSON matching this schema:
{
  "category": "string",
  "subcategory": "string or null",
  "tags": ["string"],
  "confidence": 0.85,
  "reasoning": "short explanation"
}
"""

FEW_SHOT_EXAMPLES = [
    {
        "command": "git commit -am 'fix: handle edge case in parser'",
        "result": {
            "category": "git",
            "subcategory": "commit",
            "tags": ["commit", "fix"],
            "confidence": 0.98,
            "reasoning": "Classic git commit command"
        }
    },
    {
        "command": "docker compose up -d --build api",
        "result": {
            "category": "docker",
            "subcategory": "compose",
            "tags": ["compose", "build"],
            "confidence": 0.95,
            "reasoning": "Docker Compose operation"
        }
    },
    {
        "command": "kubectl get pods -n production -o wide",
        "result": {
            "category": "kubernetes",
            "subcategory": "get",
            "tags": ["pods", "debug"],
            "confidence": 0.97,
            "reasoning": "Standard kubectl resource listing"
        }
    },
    {
        "command": "find . -name '*.py' -exec grep -l 'TODO' {} \\;",
        "result": {
            "category": "file-management",
            "subcategory": "search",
            "tags": ["find", "grep", "todo"],
            "confidence": 0.9,
            "reasoning": "File searching and filtering"
        }
    },
]


class CommandCategorizer:
    """Uses local Ollama model to intelligently group commands."""

    def __init__(self, model: str | None = None) -> None:
        self.model = model or DEFAULT_MODEL
        self.client = ollama.Client()

    def categorize(self, command: str, cwd: str, output: str | None = None) -> CategorizationResult:
        """Classify a command using the LLM. Falls back to heuristics on error."""
        try:
            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
            ]

            # Add a few examples
            for ex in FEW_SHOT_EXAMPLES:
                messages.append({
                    "role": "user",
                    "content": f"Command: {ex['command']}"
                })
                messages.append({
                    "role": "assistant",
                    "content": json.dumps(ex["result"])
                })

            context = f"Command: {command}\nWorking directory: {cwd}"
            if output:
                context += f"\nOutput preview: {output[:300]}"

            messages.append({"role": "user", "content": context})

            response = self.client.chat(
                model=self.model,
                messages=messages,
                format="json",
                options={"temperature": 0.2},
            )

            content = response["message"]["content"]
            data = json.loads(content)

            return CategorizationResult(
                category=data.get("category", "misc"),
                subcategory=data.get("subcategory"),
                tags=data.get("tags", []),
                confidence=data.get("confidence", 0.7),
                reasoning=data.get("reasoning"),
            )

        except Exception as e:
            # Graceful fallback
            return self._heuristic_fallback(command)

    def _heuristic_fallback(self, command: str) -> CategorizationResult:
        """Very basic rule-based categorization if LLM fails."""
        cmd_lower = command.lower().strip()

        if cmd_lower.startswith("git"):
            return CategorizationResult(category="git", confidence=0.7)
        if cmd_lower.startswith(("docker", "podman")):
            return CategorizationResult(category="docker", confidence=0.7)
        if cmd_lower.startswith("kubectl"):
            return CategorizationResult(category="kubernetes", confidence=0.7)
        if cmd_lower.startswith(("python", "pip", "uv", "poetry")):
            return CategorizationResult(category="python", confidence=0.65)
        if any(x in cmd_lower for x in ["ssh", "curl", "wget", "nmap", "nc "]):
            return CategorizationResult(category="network", confidence=0.6)
        if any(x in cmd_lower for x in ["ls", "cd", "mkdir", "rm ", "cp ", "mv ", "find"]):
            return CategorizationResult(category="file-management", confidence=0.55)

        return CategorizationResult(category="misc", confidence=0.4)

    def list_available_models(self) -> list[str]:
        try:
            models = self.client.list()["models"]
            return [m["name"] for m in models]
        except Exception:
            return []
