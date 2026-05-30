# Smart Terminal

A modern, intelligent terminal for Linux that **remembers every command you run** and automatically organizes them into a powerful, searchable command library — powered by local LLMs.

## Vision

Stop forgetting the perfect one-liner you wrote three weeks ago.

- Every command you execute is automatically saved
- An LLM (running locally via Ollama) intelligently categorizes and tags it
- Browse your entire command history by smart groups (git, docker, k8s, python, etc.)
- Click any command to insert or re-run it
- Build your own personal "cheat sheet" that grows with you

## Current Status (v0.1)

This is an early working prototype built with **Textual**.

**Working today:**
- Beautiful 3-pane TUI (Library | Terminal | Details)
- Real-feeling command input with history (↑/↓ arrows)
- Basic built-in `cd` support
- Automatic persistence to SQLite
- Background LLM categorization using your local Ollama models
- Groups auto-generated from LLM output

**Coming soon:**
- Real PTY-based command execution (full interactive programs)
- Clicking commands in the library to paste or run
- Manual override of categories + custom groups
- Better search and filtering
- Command notes / favorites / usage stats
- Settings screen (choose which Ollama model to use for categorization)

## Getting Started

### Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com) running locally with at least one model
- (Recommended) A fast model for categorization, e.g. `phi3`, `gemma2:9b`, `qwen2.5:7b`, or whatever you already have

### Installation

```bash
cd ~/code/Terminal

# Install dependencies
uv sync

# Run the app
uv run smart-terminal
# or
uv run python -m terminal.app
```

### First Run

The first time you launch it will seed a few example commands.

Start typing real commands. After each one finishes, the app will:

1. Save it to `~/.config/smart-terminal/commands.db`
2. Send it (in the background) to Ollama for categorization
3. Update the left library panel with the new group

## Architecture

- `textual` — the entire UI (no Electron nonsense)
- `ollama` — local LLM client
- `sqlite3` — zero-config local storage
- Pydantic models for everything

## Development

```bash
uv run textual run --dev src/terminal/app.py
```

## Roadmap Ideas

- [ ] Full PTY terminal emulation (vim, htop, fzf, etc. all work)
- [ ] Fuzzy search across all commands
- [ ] Command templates with variables
- [ ] Export / import libraries
- [ ] "Explain this command" button using LLM
- [ ] Integration with shell history (`~/.bash_history`)
- [ ] Remote sync of command libraries (optional)

## License

MIT — do whatever you want with it.

---

Built with ❤️ and way too many forgotten `kubectl` commands.
