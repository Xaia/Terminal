"""Main Smart Terminal application (Textual TUI)."""

from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.widgets import (
    Footer,
    Header,
    Input,
    Label,
    ListView,
    ListItem,
    RichLog,
    Static,
    Tree,
)
from textual.widgets.tree import TreeNode

from terminal.categorizer import CommandCategorizer
from terminal.models import Command, CommandGroup
from terminal.store import CommandStore


class LibraryPanel(Static):
    """Left sidebar showing command groups and search."""

    def __init__(self, store: CommandStore, **kwargs) -> None:
        super().__init__(**kwargs)
        self.store = store
        self.search_query = ""

    def compose(self) -> ComposeResult:
        yield Label("📚 Command Library", classes="panel-title")
        yield Input(placeholder="Search commands...", id="library-search")
        yield Tree("Groups", id="group-tree", classes="library-tree")

    def on_mount(self) -> None:
        self.refresh_groups()

    def refresh_groups(self, commands: list[Command] | None = None) -> None:
        tree = self.query_one("#group-tree", Tree)
        tree.clear()

        groups = self.store.get_all_groups()

        # Root nodes for each group
        for group in sorted(groups, key=lambda g: (-g.command_count, g.name)):
            label = f"{group.icon} {group.name} ({group.command_count})"
            node = tree.root.add(label, data=group, expand=False)

            # Load some recent commands under the group (lazy)
            group_cmds = self.store.get_commands_by_category(group.name)[:8]
            for cmd in group_cmds:
                short = cmd.command[:60] + ("..." if len(cmd.command) > 60 else "")
                node.add_leaf(short, data=cmd)

        tree.root.expand()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "library-search":
            self.search_query = event.value.strip()
            # For v1 we do simple client-side filtering on refresh
            self.refresh_groups()


class TerminalView(Vertical):
    """Main terminal-like area with scrollback and command input."""

    current_cwd: reactive[str] = reactive("")

    def __init__(self, store: CommandStore, categorizer: CommandCategorizer, **kwargs) -> None:
        super().__init__(**kwargs)
        self.store = store
        self.categorizer = categorizer
        self.command_history: list[str] = []
        self.history_index = 0

    def compose(self) -> ComposeResult:
        yield Label("🖥️  Smart Terminal", classes="panel-title")
        yield RichLog(id="output", wrap=True, highlight=True, markup=True, classes="terminal-output")
        yield Input(placeholder="Type command and press Enter...", id="command-input")

    def on_mount(self) -> None:
        self.current_cwd = os.getcwd()
        output = self.query_one("#output", RichLog)
        output.write(Text.from_markup("[dim]Smart Terminal ready. Commands are automatically saved and categorized.[/dim]"))
        output.write("")

        # Focus the input
        self.query_one("#command-input", Input).focus()

    def update_cwd(self, new_cwd: str) -> None:
        self.current_cwd = new_cwd
        self.query_one("#command-input", Input).placeholder = f"{Path(new_cwd).name} $ "

    def add_output(self, text: str | Text, style: str | None = None) -> None:
        output = self.query_one("#output", RichLog)
        if isinstance(text, str):
            output.write(Text.from_markup(text) if "[/" in text else text)
        else:
            output.write(text)

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "command-input":
            return

        cmd_text = event.value.strip()
        if not cmd_text:
            return

        # Echo the command
        self.add_output(Text.from_markup(f"[bold green]➜[/bold green] [bold]{cmd_text}[/bold]"))

        # Save to history
        self.command_history.append(cmd_text)
        self.history_index = len(self.command_history)

        # Clear input
        event.input.value = ""

        # Execute (simulated for v1)
        start = time.time()
        await self._execute_command(cmd_text, start)

    async def _execute_command(self, cmd: str, start_time: float) -> None:
        """Execute the command (v1 = simulation + real cd support)."""
        output = self.query_one("#output", RichLog)

        # Very basic built-in handling for demo
        if cmd.startswith("cd "):
            target = cmd[3:].strip()
            try:
                os.chdir(target)
                self.current_cwd = os.getcwd()
                self.add_output(f"[dim]Changed directory to {self.current_cwd}[/dim]")
            except FileNotFoundError:
                self.add_output(f"[red]cd: no such directory: {target}[/red]")
            duration = int((time.time() - start_time) * 1000)

            command_obj = Command(
                command=cmd,
                cwd=self.current_cwd,
                exit_code=0,
                duration_ms=duration,
                status="success",
            )
            self._save_and_categorize(command_obj)
            return

        # Simulate running a command
        self.add_output(Text.from_markup("[dim italic]Running...[/dim italic]"))

        # In real version this will be a worker + PTY / subprocess
        # For now we fake a successful execution
        time.sleep(0.15)  # tiny delay so it feels real
        duration = int((time.time() - start_time) * 1000)

        fake_output = f"Command '{cmd}' executed successfully (demo mode)"
        self.add_output(f"[green]{fake_output}[/green]")

        command_obj = Command(
            command=cmd,
            cwd=self.current_cwd,
            exit_code=0,
            duration_ms=duration,
            status="success",
            output_preview=fake_output[:200],
        )

        self._save_and_categorize(command_obj)

    @work(thread=True)
    def _save_and_categorize(self, command: Command) -> None:
        """Save command and ask LLM to categorize it (runs in background thread)."""
        # First save with a temporary category
        saved = self.store.save_command(command)

        # Categorize with LLM
        result = self.categorizer.categorize(
            command=command.command,
            cwd=command.cwd,
            output=command.output_preview,
        )

        # Update with LLM results
        self.store.update_command_category(
            saved.id,  # type: ignore[arg-type]
            category=result.category,
            subcategory=result.subcategory,
            tags=result.tags,
        )

        # Refresh the library panel (must be done on main thread)
        self.call_from_thread(self.app.refresh_library)  # type: ignore[attr-defined]

    def on_key(self, event) -> None:  # type: ignore[override]
        """Basic history navigation with up/down arrows."""
        if event.key == "up":
            if self.command_history and self.history_index > 0:
                self.history_index -= 1
                inp = self.query_one("#command-input", Input)
                inp.value = self.command_history[self.history_index]
                inp.cursor_position = len(inp.value)
            event.prevent_default()
        elif event.key == "down":
            inp = self.query_one("#command-input", Input)
            if self.history_index < len(self.command_history) - 1:
                self.history_index += 1
                inp.value = self.command_history[self.history_index]
            else:
                self.history_index = len(self.command_history)
                inp.value = ""
            inp.cursor_position = len(inp.value)
            event.prevent_default()


class SmartTerminalApp(App):
    """The main Smart Terminal application."""

    CSS = """
    Screen {
        layout: grid;
        grid-size: 3 1;
        grid-columns: 28 1fr 32;
    }

    .panel-title {
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }

    LibraryPanel {
        border-right: thick $surface;
        padding: 1;
        background: $surface;
    }

    TerminalView {
        padding: 1;
    }

    .terminal-output {
        height: 1fr;
        border: round $primary;
        background: #0a0a0a;
    }

    #command-input {
        margin-top: 1;
        border: tall $accent;
    }

    .library-tree {
        height: 1fr;
        border: round $surface-lighten-1;
    }

    ListView {
        height: 1fr;
    }
    """

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+l", "focus_library", "Library"),
        Binding("ctrl+t", "focus_terminal", "Terminal"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.store = CommandStore()
        self.categorizer = CommandCategorizer()
        self.title = "Smart Terminal"
        self.sub_title = "Commands that remember themselves"

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Horizontal(
            LibraryPanel(self.store, id="library"),
            TerminalView(self.store, self.categorizer, id="terminal"),
            Vertical(
                Label("📖 Command Details", classes="panel-title"),
                Static("Select a command in the library →", id="detail-text"),
                classes="detail-panel",
            ),
            id="main-layout",
        )
        yield Footer()

    def on_mount(self) -> None:
        # Seed some example commands on first run if DB is empty
        if not self.store.get_recent_commands(1):
            self._seed_demo_data()

        self.refresh_library()

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        """When user selects a command in the library tree, show details."""
        if not event.node.data or not isinstance(event.node.data, Command):
            return

        cmd: Command = event.node.data
        detail = self.query_one("#detail-text", Static)

        content = f"""[bold]{cmd.command}[/bold]

[dim]Category:[/dim] [cyan]{cmd.category}[/cyan]
[dim]Used:[/dim] {cmd.times_used}×   [dim]Last:[/dim] {cmd.timestamp.strftime('%Y-%m-%d %H:%M')}

[dim]Working dir:[/dim]
{Path(cmd.cwd).name}

[dim]Tags:[/dim] {', '.join(cmd.tags) if cmd.tags else '—'}
"""
        if cmd.notes:
            content += f"\n[dim]Notes:[/dim]\n{cmd.notes}"

        detail.update(Text.from_markup(content))

    def _seed_demo_data(self) -> None:
        examples = [
            "git status",
            "docker ps",
            "kubectl get nodes",
            "ls -la",
            "python -m pip list",
            "git commit -am 'wip'",
        ]
        for ex in examples:
            cmd = Command(command=ex, cwd=os.getcwd(), exit_code=0)
            self.store.save_command(cmd)

    def refresh_library(self) -> None:
        library = self.query_one("#library", LibraryPanel)
        library.refresh_groups()

    def action_focus_library(self) -> None:
        self.query_one("#library", LibraryPanel).focus()

    def action_focus_terminal(self) -> None:
        self.query_one("#terminal", TerminalView).query_one("#command-input", Input).focus()

    def action_quit(self) -> None:
        self.store.close()
        self.exit()


def run_app() -> None:
    """Entry point for the `smart-terminal` command."""
    SmartTerminalApp().run()


if __name__ == "__main__":
    run_app()
