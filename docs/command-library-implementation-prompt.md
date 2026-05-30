# Smart Terminal — Command Library Implementation Prompt

## 1. Project Context & Vision

**Smart Terminal** is a modern, native Linux desktop application (PyQt6) that aims to be "Konsole on steroids". It provides real PTY-based terminal sessions inside a rich GUI, combined with a powerful, always-available **Command Library** that automatically learns from the user's workflow.

The Command Library is the core "smart" differentiator of the product. The goal is:

> Every command the user runs in any terminal session is automatically captured, intelligently categorized, and made easily discoverable and reusable — without the user having to think about it.

Key principles:
- **Real terminals first**: The app launches and hosts genuine shell sessions (via PTY + pyte). It is not a TUI or web-based terminal.
- **Privacy-first & local-only**: All command history and categorization must work completely offline using a small local LLM.
- **Low friction**: The user should not have to manually save commands. Capture should be automatic and reliable.
- **High signal, low noise**: Commands are grouped intelligently rather than shown as one giant flat history list.

## 2. Current Architecture Snapshot (as of late 2026)

- **Main application**: `SmartTerminalApp` (`src/smart_terminal/app.py`)
  - Manages tabbed `TerminalWidget` instances.
  - Has a left sidebar area reserved for the library (`LibraryPanel`).
  - Recently gained a `SettingsManager` + theme system.

- **TerminalWidget** (`src/smart_terminal/terminal/widget.py`)
  - Real PTY + pyte emulation.
  - Rich text rendering (ANSI colors via HTML in `QTextEdit`).
  - Currently has basic input/output but no command detection logic.

- **LibraryPanel** (`src/smart_terminal/library/panel.py`)
  - Currently a placeholder with hardcoded groups.
  - Needs to become the primary UI for browsing, searching, and acting on saved commands.

- **Settings** (`src/smart_terminal/settings.py`)
  - Persisted user preferences (JSON).
  - Already supports theme switching; designed to be extended.

- **LLM direction**:
  - `llama-cpp-python` + small GGUF model (e.g. Gemma-2-2B, Phi-3.5-mini, Qwen2.5-3B).
  - No Ollama. Fully local and offline.
  - Categorization must be fast enough to feel instantaneous for the user.

- **Persistence**:
  - SQLite is the expected choice for the command store (simple, reliable, zero-config, good performance for this workload).

## 3. Functional Requirements

### 3.1 Automatic Command Capture
- Every time the user executes a command in any open terminal tab, it should be captured.
- Capture must include at minimum:
  - The exact command string
  - Working directory (`cwd`) at time of execution
  - Timestamp
  - Exit code (if available)
  - Optional: duration, output preview (first N lines), shell (bash/zsh/fish)

**Important challenge**: Because we have real PTY sessions, we cannot rely on simple `PROMPT_COMMAND` hacks easily. We need a reliable way to detect "a command was submitted and finished".

Recommended approaches to evaluate (in order of preference):
1. Parse the PTY output stream intelligently (detect prompt → command → next prompt pattern).
2. Hook into the shell at a higher level (e.g., ship a small wrapper or use `script` + parsing).
3. Use `readline` / `bind` tricks or `preexec` / `precmd` hooks injected into common shells.
4. Hybrid approach.

Capture should be **best-effort but robust** — missing a few edge-case commands (multiline, complex quoting, etc.) is acceptable if the common case works very well.

### 3.2 Storage & Metadata
Commands should be stored with rich metadata:
- `id`
- `command` (normalized? original?)
- `cwd`
- `timestamp`
- `exit_code`
- `duration_ms` (if measurable)
- `category` (primary group, e.g. `git`, `docker`, `system`)
- `subcategory` (optional, e.g. `commit`, `status`)
- `tags` (list)
- `frequency` / `last_used`
- `user_notes` (free text)
- `is_favorite`
- `is_hidden` (user can hide noisy commands)
- `source_terminal` or session info (optional)

Support for:
- Search across command text, cwd, notes, tags.
- Filtering by category, recency, favorites, exit status.
- Manual editing / correction of category and tags.

### 3.3 LLM-Powered Auto-Categorization & Grouping
- On capture (or shortly after), the command + context (cwd, previous commands in session?) is sent to a small local LLM.
- The LLM returns structured output: `category`, `subcategory`, `tags`, optional `confidence` or `reasoning`.
- Categorization must be **fast** (ideally < 300-500ms on typical hardware for a 2-3B model).
- The system must gracefully degrade if the LLM is slow or unavailable (use heuristic fallback).
- Users must be able to override the LLM's decision manually.
- Over time, the system should learn from user corrections (future phase).

Prompt engineering and few-shot examples are critical. The model only needs to be good at understanding shell commands, not general reasoning.

### 3.4 Library UI (Left Sidebar)
The LibraryPanel must support:

**Primary Views**:
- Tree or grouped list by category (collapsible)
- "Recent", "Frequent", "Favorites" smart sections
- Full-text search (fuzzy recommended)

**Per-Command Actions** (right-click or buttons):
- Copy command to clipboard
- Insert command into the currently focused terminal (at cursor)
- Run command in the current terminal (with optional confirmation for dangerous commands)
- Edit metadata (category, tags, notes)
- Toggle favorite
- Hide / delete

**Additional UX**:
- Drag-and-drop of commands into terminals (nice-to-have)
- Keyboard navigation (very important for power users)
- Quick filter / command palette style search (e.g. `Ctrl+K` or similar)
- Visual indication of command age / frequency / success rate

The library must remain responsive even with 10,000+ saved commands.

## 4. Non-Functional Requirements

- **Performance**: Categorization and UI updates must not block the terminal or make the app feel laggy.
- **Privacy**: No data ever leaves the machine. No telemetry.
- **Reliability**: Command capture should not break the user's shell experience.
- **Extensibility**: The architecture must support future features such as:
  - Command templates with variables
  - Snippets / multi-command workflows
  - Sharing / syncing libraries (opt-in)
  - Integration with external tools (e.g. Atuin, fzf, etc.)
  - Usage analytics and "command health" insights

## 5. Technical Constraints & Preferences

- Language / UI: Python + PyQt6 (already chosen).
- Database: SQLite (via `sqlite3` or SQLAlchemy — keep it simple unless complexity demands otherwise).
- LLM: `llama-cpp-python`. Model loading should be lazy and configurable (user can choose model path and parameters).
- Settings integration: Theme, preferred LLM model, capture behavior, etc. should live in the existing `SettingsManager`.
- Async: Use `QThread`, `QRunnable`, or `asyncio` + `QEventLoop` for LLM calls and heavy work. Never block the GUI thread.
- Testing: At minimum, unit tests for the storage layer and categorization logic (even if mocked).

## 6. Recommended Phased Implementation

**Phase 0 — Foundations (do this first)**
- Define the full data model and SQLite schema.
- Create `CommandStore` class with CRUD + search.
- Create `Command` and `CommandGroup` models (Pydantic or dataclasses).

**Phase 1 — Basic Capture**
- Reliable mechanism to detect executed commands from `TerminalWidget`.
- Store commands with basic metadata (no LLM yet).
- Display captured commands in the library (even if ungrouped).

**Phase 2 — LLM Categorization**
- Integrate `llama-cpp-python`.
- Design good system prompt + few-shot examples.
- Background categorization pipeline.
- Fallback heuristic when LLM is slow/unavailable.
- Manual override UI.

**Phase 3 — Rich Library Experience**
- Proper grouped tree view + search.
- Insert / run / copy actions wired to active terminal.
- Favorites, notes, hiding.
- Frequency and recency smart sections.

**Phase 4 — Polish & Extensibility**
- Settings UI for LLM model, capture sensitivity, etc.
- Performance tuning (incremental updates, virtualized list if needed).
- Export / import.
- Keyboard shortcuts for library actions.

## 7. Open Questions (must be answered during implementation)

1. **Command detection strategy** — What is the most reliable and maintainable way to detect command submission and completion from the PTY stream? Should we also support shell hooks as an opt-in enhancement?
2. **Normalization** — Should we normalize commands (e.g. strip leading/trailing whitespace, collapse multiple spaces)? How do we handle multi-line commands and heredocs?
3. **Context for LLM** — How much context should we give the categorizer (just the command + cwd, or recent commands in the session, or last few commands in that directory)?
4. **Deduplication** — How aggressively do we deduplicate? (e.g. same command run 50 times in the same directory).
5. **Dangerous commands** — Should there be special handling / warnings for commands like `rm -rf`, `dd`, database drops, etc. when inserting/running from the library?
6. **Performance target** — What is the maximum number of commands we optimize for in the first version (1k? 10k? 100k?)?
7. **Model requirements** — What is the minimum recommended model size/speed for acceptable categorization experience?

## 8. Success Criteria

A successful implementation will feel like:

- The user runs commands normally for a few days.
- They open the library and are genuinely surprised and delighted by how well it has organized their personal workflow.
- They start using the library as a memory aid ("I know I've done this before...") instead of relying on shell history or notes.
- Categorization is accurate enough that manual corrections are rare.
- The feature adds almost zero cognitive load or performance cost.

## 9. Deliverables

When complete, the following should exist:

- Working end-to-end flow: Run command → captured → categorized → visible in grouped library → insertable/runnable.
- Clean, well-documented code in `smart_terminal/library/` and related modules.
- Basic settings for the feature (enable/disable capture, model selection, etc.).
- Reasonable test coverage for the core logic.
- Clear extension points for future work (shortcuts, templates, etc.).

---

**This document is the authoritative prompt for implementing the Command Library feature.**

Before any significant code is written, review and discuss the open questions above. Once the approach for command detection and LLM usage is agreed upon, implementation can begin (preferably in the phased order outlined in section 6).

---

*Document created as the official implementation prompt for the core smart feature of Smart Terminal.*