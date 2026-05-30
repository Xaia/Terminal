# Smart Terminal — Konsole on Steroids

A powerful Linux desktop terminal application with a first-class **smart command library** that automatically saves and intelligently groups every command you run, powered by a small local open-source LLM.

## Design Philosophy

This is **not** another terminal emulator inside a TUI.

It is a real, full-featured terminal experience (using actual PTY) started from a modern desktop GUI, with the smartest command library possible as a core part of the interface — like Konsole / GNOME Terminal / Alacritty, but massively enhanced.

### Core Principles

- **Real terminals**: Every terminal tab runs a genuine shell via PTY. Full support for interactive programs, colors, cursor movement, etc.
- **Started from the GUI**: You launch and manage terminals from the application. One cohesive "Konsole on steroids" window.
- **Smart Library as first-class citizen**: The left sidebar is not an afterthought. It automatically captures, categorizes, and groups your commands using a small local LLM.
- **No cloud, no Ollama dependency**: Uses a small, fully open-source local model via `llama-cpp-python` (you download one ~2GB GGUF file once).

## Current Status

Early development. Core architecture chosen:

- **GUI**: PyQt6 (best for a polished, native-feeling Linux desktop app like Konsole)
- **Terminals**: Real PTY-based sessions (using `ptyprocess` + `pyte` for emulation + Qt rendering)
- **Library**: SQLite-backed with automatic LLM categorization + grouping
- **LLM**: `llama-cpp-python` + a small efficient GGUF model (Gemma-2-2B or Phi-3.5-mini recommended)

## Why This Stack?

- **PyQt6**: Allows building a professional, keyboard-driven, highly customizable desktop app that feels like a power-user terminal (tabs, split views, native menus, excellent theming).
- **Real PTY**: The shells are real. No "terminal in a terminal" compromise.
- **Small local LLM**: Private, fast enough for categorization, no external services. The model only needs to be good at understanding shell commands for grouping — very small models excel at this.

## Planned Features

- Tabbed real terminals (multiple shells)
- Powerful searchable command library in a sidebar
- Automatic save + LLM categorization on every command
- Smart groups (git, docker, k8s, system, python, etc.) — both auto and user-managed
- One-click insert or "run in current terminal" from the library
- Usage stats, favorites, manual overrides
- Command search with fuzzy matching
- Export/import of your personal command knowledge base
- Configurable terminal profiles (shell, font, colors)

## Installation (Development)

```bash
cd ~/code/Terminal
uv sync

# Run the app
uv run smart-terminal
```

### LLM Setup (for smart grouping)

The smart categorization is optional at first. To enable full auto-grouping:

1. Install the optional LLM backend:

```bash
# On Linux, for best CPU performance:
CMAKE_ARGS="-DGGML_BLAS=ON -DGGML_BLAS_VENDOR=OpenBLAS" \
uv pip install llama-cpp-python --no-build-isolation
```

2. Download a small model (example):

```bash
# Recommended starting point (small + excellent at this task)
# Download from Hugging Face (e.g. bartowski or TheBloke quantizations)
mkdir -p ~/.config/smart-terminal/models
# Then place a .gguf file there, e.g. gemma-2-2b-it.Q4_K_M.gguf
```

The app will detect available models in settings.

## Roadmap

See issues / future work.

## License

MIT

---

Built for people who run hundreds of commands a day and are tired of losing the good ones.
