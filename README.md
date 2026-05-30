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

## Installation

The recommended (and simplest) way:

```bash
git clone https://github.com/Xaia/Terminal.git
cd Terminal
uv sync
uv run smart-terminal
```

**Important:** On the very first `uv sync`, `llama-cpp-python` (the library that powers the smart command categorization) may take a long time to compile (5–20 minutes on Linux is normal). This only happens once.

After installation, the app should "just work" — including automatic saving and AI categorization of your commands.

### First Run

1. The app will start with no AI model configured.
2. Go to **Settings → AI / LLM** (or press `Ctrl+,`).
3. Use one of the **Download** buttons to get a small recommended model (Gemma-2-2B is a great default).
4. The app will automatically start using the model for command categorization and smart descriptions.

You only need to download a model once. After that, everything (including the smart command library) works completely offline.

## Roadmap

See issues / future work.

## License

MIT

---

Built for people who run hundreds of commands a day and are tired of losing the good ones.
