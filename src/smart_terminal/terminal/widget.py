"""
Real PTY-backed terminal widget for Smart Terminal.

This is a genuine terminal:
- Uses ptyprocess to spawn a real shell attached to a PTY.
- Uses pyte for proper VT emulation (screen buffer + full character attributes).
- Renders with rich text (ANSI colors, bold, underline, etc.) via QTextEdit.

The shell running here is a real /bin/bash (or zsh, fish, etc.).
"""

from __future__ import annotations

import os
import select
import threading
from typing import Optional

from ptyprocess import PtyProcess
from pyte import HistoryScreen, Screen, Stream
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QSize, QMimeData
from PyQt6.QtGui import QClipboard, QFont, QGuiApplication, QKeyEvent, QTextCharFormat, QTextCursor, QColor, QFont as QFont2
from PyQt6.QtWidgets import QTextEdit, QWidget, QVBoxLayout
from dataclasses import dataclass, field


class TerminalTextEdit(QTextEdit):
    """Custom QTextEdit that always copies plain text (no HTML)."""

    def createMimeDataFromSelection(self) -> QMimeData:
        """Force plain text only when copying."""
        mime = QMimeData()
        text = self.textCursor().selectedText().replace('\u2029', '\n')
        mime.setText(text)
        return mime

    def copy(self) -> None:
        """Copy selection as plain text to clipboard."""
        if self.textCursor().hasSelection():
            text = self.textCursor().selectedText().replace('\u2029', '\n')
            QGuiApplication.clipboard().setText(text, QClipboard.Mode.Clipboard)

    def contextMenuEvent(self, event):
        """Add Paste action to the context menu."""
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        paste_action = menu.addAction("Paste")
        paste_action.triggered.connect(self._paste_from_clipboard)
        menu.exec(event.globalPos())

    def _paste_from_clipboard(self):
        clipboard = QGuiApplication.clipboard()
        text = clipboard.text(QClipboard.Mode.Clipboard)
        if not text:
            text = clipboard.text(QClipboard.Mode.Selection)
        if text:
            # Walk up to find TerminalWidget
            parent = self.parent()
            while parent and not hasattr(parent, 'send_text'):
                parent = parent.parent()
            if parent and hasattr(parent, 'send_text'):
                parent.send_text(text)


@dataclass
class TerminalTheme:
    """Theme definition for the terminal widget."""
    name: str
    background: str
    foreground: str
    # 16-color palette (0-7 normal, 8-15 bright)
    palette: list[str] = field(default_factory=list)
    selection_bg: str = "#264f78"
    cursor_color: str = "#aaaaaa"


# Built-in themes
DARK_THEME = TerminalTheme(
    name="Dark",
    background="#1e1e1e",
    foreground="#d4d4d4",
    palette=[
        "#000000", "#cd0000", "#00cd00", "#cdcd00",  # 0-3
        "#0000ee", "#cd00cd", "#00cdcd", "#e5e5e5",  # 4-7
        "#7f7f7f", "#ff0000", "#00ff00", "#ffff00",  # 8-11
        "#5c5cff", "#ff00ff", "#00ffff", "#ffffff",  # 12-15
    ],
    selection_bg="#264f78",
)

LIGHT_THEME = TerminalTheme(
    name="Light",
    background="#f5f5f5",
    foreground="#1e1e1e",
    palette=[
        "#000000", "#aa0000", "#00aa00", "#aa5500",
        "#0000aa", "#aa00aa", "#00aaaa", "#aaaaaa",
        "#555555", "#ff5555", "#55ff55", "#ffff55",
        "#5555ff", "#ff55ff", "#55ffff", "#ffffff",
    ],
    selection_bg="#b3d9ff",
)


class TerminalWidget(QWidget):
    """A real terminal emulator widget using PTY + pyte."""

    title_changed = pyqtSignal(str)

    # Emitted when we detect that the user submitted a command (on Enter)
    command_submitted = pyqtSignal(str, str)  # (command_text, cwd)

    def __init__(self, shell: str = "/bin/bash", theme: TerminalTheme | None = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.shell = shell
        self.theme: TerminalTheme = theme or DARK_THEME

        self._process: Optional[PtyProcess] = None
        self._screen: Optional[Screen] = None
        self._stream: Optional[Stream] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._stop_reader = threading.Event()
        self._last_html = ""  # Used to avoid redundant setHtml calls

        # Basic cwd tracking (updated when we see cd commands)
        self._current_cwd: str = os.getcwd()

        self._setup_ui()
        self._start_shell()

    def set_theme(self, theme: TerminalTheme) -> None:
        """Change the terminal theme at runtime."""
        self.theme = theme
        self.text_edit.setStyleSheet(f"""
            QTextEdit {{
                background-color: {self.theme.background};
                color: {self.theme.foreground};
                border: none;
                padding: 4px;
                selection-background-color: {self.theme.selection_bg};
            }}
        """)
        # Force the live area (and any new output) to use the new palette.
        # For a full recolor of existing history one would need to re-insert every span,
        # which is expensive and rarely needed. Next output + live refresh is sufficient.
        if self._screen:
            self._screen.dirty.update(range(self._screen.lines))
            # Also trigger one immediate render pass so the current prompt line updates
            QTimer.singleShot(1, self._render_screen)

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.text_edit = TerminalTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setFont(QFont("JetBrains Mono", 11))
        self.text_edit.setStyleSheet(f"""
            QTextEdit {{
                background-color: {self.theme.background};
                color: {self.theme.foreground};
                border: none;
                padding: 4px;
                selection-background-color: {self.theme.selection_bg};
            }}
        """)
        self.text_edit.setCursorWidth(2)

        # Improve selection/copy behavior
        self.text_edit.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse |
            Qt.TextInteractionFlag.TextSelectableByKeyboard
        )

        # Terminal-like scrolling behavior — only show scrollbar when actually needed
        self.text_edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.text_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        layout.addWidget(self.text_edit)

        # We use an event filter because QPlainTextEdit (even read-only) consumes key events.
        # All input must be intercepted and sent to the PTY instead.
        self.text_edit.installEventFilter(self)

    def eventFilter(self, obj, event):  # type: ignore[override]
        if obj is self.text_edit and event.type() == QKeyEvent.Type.KeyPress:
            self._handle_key_event(event)
            return True  # Consume so the read-only editor doesn't try to handle it
        return super().eventFilter(obj, event)

    def _start_shell(self) -> None:
        try:
            self._process = PtyProcess.spawn([self.shell], dimensions=(40, 80))

            # Use HistoryScreen so the emulator itself keeps a massive scrollback buffer.
            # This is the foundation of a real terminal: old output is never lost in the
            # emulator layer until we explicitly trim (and even then pyte can still have it).
            self._screen = HistoryScreen(80, 40, history=500000)
            self._stream = Stream(self._screen)

            # Start background reader
            self._stop_reader.clear()
            self._reader_thread = threading.Thread(target=self._read_from_pty, daemon=True)
            self._reader_thread.start()

            # Periodic render of the terminal screen (lower FPS helps performance)
            self._render_timer = QTimer(self)
            self._render_timer.timeout.connect(self._render_screen)
            self._render_timer.start(42)  # ~24 FPS is plenty for a terminal

            # Track first render so we can start with view at top instead of forced bottom
            self._first_render = True

            self.title_changed.emit(f"{os.path.basename(self.shell)}")

        except Exception as e:
            self.text_edit.appendPlainText(f"Failed to start shell: {e}")
            self.text_edit.appendPlainText("Make sure /bin/bash exists or change the shell in settings.")

    def _read_from_pty(self) -> None:
        """Background thread: read from PTY and feed into pyte emulator.
        pyte automatically tracks changed lines in screen.dirty.
        """
        assert self._process is not None
        assert self._stream is not None

        while not self._stop_reader.is_set():
            try:
                rlist, _, _ = select.select([self._process.fd], [], [], 0.1)
                if rlist:
                    data = self._process.read()
                    if data:
                        text = data.decode("utf-8", errors="replace")
                        self._stream.feed(text)
                        # We no longer set a global _dirty flag here.
                        # pyte populates self._screen.dirty with the affected rows.
            except Exception:
                break

    def _render_screen(self) -> None:
        """True terminal renderer with effectively infinite scrollback.

        pyte HistoryScreen (500k capacity) is the ground truth. We render only a large
        sliding window over the most recent output. This guarantees that the full output
        of any normal or even very long command is visible from its very first line
        (no more cutoff), while the UI stays fast and feels like a real terminal.
        """
        if not self._screen:
            return

        dirty_rows = self._screen.dirty
        if not dirty_rows:
            return
        self._screen.dirty.clear()

        scrollbar = self.text_edit.verticalScrollBar()
        was_at_bottom = scrollbar.value() >= scrollbar.maximum() - 5

        # Pull from the real HistoryScreen (this is what makes it "infinite")
        hist = list(self._screen.history.top) if hasattr(self._screen.history, "top") else []
        live = [self._screen.buffer[y] for y in range(self._screen.lines)]
        combined = hist + live

        # The window the user actually sees and scrolls. 4k+ lines means the *entire*
        # output of practically any command you run is right here, from line 1.
        WINDOW = 4200
        window_lines = combined[-WINDOW:] if len(combined) > WINDOW else combined

        html_lines = [self._render_pyte_line(ln) for ln in window_lines]
        body = "<br>".join(html_lines) or "&nbsp;"
        full = (f'<div style="font-family: JetBrains Mono, monospace; white-space: pre; '
                f'line-height: 1.12;">{body}</div>')

        if full != getattr(self, "_last_html", ""):
            self.text_edit.setHtml(full)
            self._last_html = full

            if self._first_render:
                # On very first render of a fresh terminal, start at the top
                # instead of forcing the view all the way to the bottom.
                scrollbar.setValue(0)
                self._first_render = False
            elif was_at_bottom:
                scrollbar.setValue(scrollbar.maximum())

    def _render_pyte_line(self, line_obj) -> str:
        """Turn one pyte line (dict-like of x->Char or History entry) into styled HTML span(s)."""
        if line_obj is None or isinstance(line_obj, (int, float)):
            return "&nbsp;"

        line_html_parts = []
        current_style = None
        run_text: list[str] = []

        cols = self._screen.columns if self._screen else 80
        for x in range(cols):
            char = line_obj.get(x) if hasattr(line_obj, "get") else None
            if char is None or not hasattr(char, "data"):
                char_text = " "
                style = {}
            else:
                char_text = char.data
                style = self._char_style(char)

            if style != current_style:
                if run_text:
                    line_html_parts.append(self._make_span(current_style, "".join(run_text)))
                    run_text = []
                current_style = style
            run_text.append(char_text)

        if run_text:
            line_html_parts.append(self._make_span(current_style, "".join(run_text)))

        return "".join(line_html_parts) or "&nbsp;"

    def _char_style(self, char) -> dict:
        """Convert a pyte Char into a style dict."""
        style = {}

        fg = self._resolve_color(char.fg, default="#d4d4d4")
        bg = self._resolve_color(char.bg, default="#1e1e1e")

        if char.reverse:
            fg, bg = bg, fg

        style["color"] = fg
        if bg != self.theme.background:
            style["background-color"] = bg

        if char.bold:
            style["font-weight"] = "bold"
        if char.italics:
            style["font-style"] = "italic"
        if char.underscore:
            style["text-decoration"] = "underline"
        if char.strikethrough:
            style["text-decoration"] = "line-through"

        return style

    def _resolve_color(self, color: str | int | tuple, default: str) -> str:
        """Map pyte color names / codes to CSS hex colors using the current theme."""
        if color in (None, "default", ""):
            return default

        # 1. Named colors (use theme palette when possible)
        if isinstance(color, str):
            name = color.lower()
            name_map = {
                "black": 0, "red": 1, "green": 2, "brown": 3, "yellow": 3,
                "blue": 4, "magenta": 5, "cyan": 6, "white": 7,
                "brightblack": 8, "brightred": 9, "brightgreen": 10,
                "brightbrown": 11, "yellow": 11, "brightblue": 12,
                "brightmagenta": 13, "brightcyan": 14, "brightwhite": 15,
            }
            if name in name_map:
                idx = name_map[name]
                if idx < len(self.theme.palette):
                    return self.theme.palette[idx]
            return default

        # 2. 256-color palette (accurate xterm colors)
        if isinstance(color, int):
            return self._get_256_color(color)

        # 3. Truecolor (RGB tuple or list)
        if isinstance(color, (list, tuple)) and len(color) == 3:
            r, g, b = [max(0, min(255, int(c))) for c in color]
            return f"#{r:02x}{g:02x}{b:02x}"

        return default

    def _get_256_color(self, index: int) -> str:
        """Return accurate hex color for xterm 256-color index."""
        if index < 16:
            # Use theme palette for the first 16 colors
            if index < len(self.theme.palette):
                return self.theme.palette[index]
            return "#000000"

        if 16 <= index <= 231:
            # 6x6x6 color cube (216 colors)
            index -= 16
            r = (index // 36) % 6
            g = (index // 6) % 6
            b = index % 6
            # Standard xterm ramp: 0, 95, 135, 175, 215, 255
            ramp = [0, 95, 135, 175, 215, 255]
            return f"#{ramp[r]:02x}{ramp[g]:02x}{ramp[b]:02x}"

        if 232 <= index <= 255:
            # Grayscale ramp (24 shades)
            gray = 8 + (index - 232) * 10
            return f"#{gray:02x}{gray:02x}{gray:02x}"

        return "#000000"

    def _make_span(self, style: dict, text: str) -> str:
        """Create an HTML span with the given inline style."""
        if not style:
            return text.replace(" ", "&nbsp;")

        style_str = "; ".join(f"{k}: {v}" for k, v in style.items())
        safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;")
        return f'<span style="{style_str}">{safe_text}</span>'

    def _handle_key_event(self, event: QKeyEvent) -> None:
        """Central place that sends keyboard input to the real PTY."""
        if not self._process:
            return

        key = event.key()
        text = event.text()
        modifiers = event.modifiers()

        # Special keys
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # === Auto-capture logic (Phase 1) ===
            command_text = self._extract_current_input_line()

            if command_text and self._should_capture_line(command_text):
                # Basic cwd tracking for cd commands
                if command_text.startswith("cd "):
                    new_cwd = command_text[3:].strip()
                    try:
                        import os as _os
                        if new_cwd.startswith("/"):
                            self._current_cwd = new_cwd
                        else:
                            self._current_cwd = _os.path.abspath(
                                _os.path.join(self._current_cwd, new_cwd)
                            )
                    except Exception:
                        pass

                # Emit so the app can save it
                self.command_submitted.emit(command_text, self._current_cwd)

            self._process.write(b"\r")
            return
        if key == Qt.Key.Key_Backspace:
            self._process.write(b"\x7f")
            return
        if key == Qt.Key.Key_Tab:
            self._process.write(b"\t")
            return
        if key == Qt.Key.Key_Up:
            self._process.write(b"\x1b[A")
            return
        if key == Qt.Key.Key_Down:
            self._process.write(b"\x1b[B")
            return
        if key == Qt.Key.Key_Left:
            self._process.write(b"\x1b[D")
            return
        if key == Qt.Key.Key_Right:
            self._process.write(b"\x1b[C")
            return
        if key == Qt.Key.Key_Delete:
            self._process.write(b"\x1b[3~")
            return
        if key == Qt.Key.Key_Home:
            self._process.write(b"\x1b[H")
            return
        if key == Qt.Key.Key_End:
            self._process.write(b"\x1b[F")
            return
        if key == Qt.Key.Key_Escape:
            self._process.write(b"\x1b")
            return

        # Space bar — this was the missing piece
        if key == Qt.Key.Key_Space:
            self._process.write(b" ")
            return

        # --- Paste handling (this was missing) ---
        is_paste = False
        if (modifiers & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_V:
            is_paste = True
        elif (modifiers & Qt.KeyboardModifier.ShiftModifier) and key == Qt.Key.Key_Insert:
            is_paste = True

        if is_paste:
            clipboard = QGuiApplication.clipboard()
            # Try normal clipboard first (Ctrl+V)
            paste_text = clipboard.text(QClipboard.Mode.Clipboard)
            if not paste_text:
                # Fallback to selection clipboard (middle-click paste on Linux)
                paste_text = clipboard.text(QClipboard.Mode.Selection)

            if paste_text:
                self.send_text(paste_text)
            return

        # Ctrl + letter (Ctrl+C, Ctrl+D, Ctrl+L, etc.)
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
                ctrl_char = bytes([ord("a") + (key - Qt.Key.Key_A)])
                self._process.write(ctrl_char)
                return
            if key == Qt.Key.Key_Space:  # Ctrl+Space (rare but possible)
                self._process.write(b"\x00")
                return

        # Normal printable characters (letters, numbers, symbols, and space via text())
        if text:
            self._process.write(text.encode("utf-8"))
            return

        # Fallback for anything else
        # (most keys should be caught above)
        pass

    def cleanup(self) -> None:
        """Terminate the PTY process cleanly."""
        self._stop_reader.set()

        if hasattr(self, "_render_timer"):
            self._render_timer.stop()

        if self._process:
            try:
                self._process.terminate(force=True)
            except Exception:
                pass
            self._process = None

    def sizeHint(self) -> QSize:
        return QSize(800, 600)

    def resizeEvent(self, event) -> None:
        """Forward widget resizes to the real PTY and pyte screen — required for a genuine terminal."""
        super().resizeEvent(event)
        if not self._process or not self._screen:
            return
        try:
            # Calculate new size from the widget's viewport (rough but effective)
            # Use font metrics for accurate cols/rows
            fm = self.text_edit.fontMetrics()
            char_width = max(1, fm.horizontalAdvance("W"))
            char_height = max(1, fm.height())
            viewport = self.text_edit.viewport().size()
            cols = max(20, viewport.width() // char_width)
            rows = max(5, viewport.height() // char_height)

            # Update PTY
            self._process.setwinsize(rows, cols)
            # Update emulator
            self._screen.resize(rows, cols)
            # Force a render pass soon
            if hasattr(self, "_render_timer"):
                self._render_timer.start(16)  # one fast frame
        except Exception:
            pass

    def _extract_current_input_line(self) -> str:
        """
        Extract the actual command the user typed, stripping the shell prompt.
        This is a heuristic and will be improved over time.
        """
        if not self._screen:
            return ""

        try:
            row = self._screen.cursor.y
            line_chars = self._screen.buffer[row]
            text = "".join(char.data for char in line_chars.values())

            # Remove trailing whitespace / cursor junk
            text = text.rstrip()

            # Common prompt endings. We take everything after the last one.
            prompt_markers = ["$ ", "# ", "> ", "% "]
            for marker in prompt_markers:
                if marker in text:
                    idx = text.rfind(marker)
                    text = text[idx + len(marker):].strip()
                    break
            else:
                # Fallback: try to strip common user@host patterns
                if "@" in text and ":" in text:
                    colon_idx = text.rfind(":")
                    if colon_idx != -1:
                        after_colon = text[colon_idx + 1:]
                        for marker in ["$ ", "# "]:
                            if marker in after_colon:
                                idx = after_colon.rfind(marker)
                                text = after_colon[idx + len(marker):].strip()
                                break

            return text.strip()
        except Exception:
            return ""

    def _should_capture_line(self, line: str) -> bool:
        """
        Filter out interactive prompts and noise that are not real commands.
        """
        if not line or len(line.strip()) < 2:
            return False

        stripped = line.strip()
        line_lower = stripped.lower()

        # Password / sudo password prompts
        if any(p in line_lower for p in ["password", "passphrase", "[sudo] password", "enter password"]):
            return False

        # Common confirmation / interactive prompts
        confirmation_prompts = [
            "proceed with changes", "are you sure", "continue?", 
            "overwrite", "remove", "delete", "install", "upgrade"
        ]
        if any(p in line_lower for p in confirmation_prompts) and any(x in line_lower for x in ["(y/n)", "y/n", "[y/n]", "yes/no"]):
            return False

        # Standalone yes/no answers or very short responses
        if line_lower in {"y", "n", "yes", "no", "q", "quit", "c", "continue"}:
            return False

        # Don't capture pure progress or pager output
        if stripped in {".", "..", "...", "...."} or stripped.startswith("..."):
            return False

        # Very long lines without spaces are suspicious (base64, etc.)
        if len(stripped) > 180 and " " not in stripped:
            return False

        return True

    # ------------------------------------------------------------------
    # Public API for the Command Library
    # ------------------------------------------------------------------

    def send_text(self, text: str) -> bool:
        """
        Send raw text to the underlying PTY (as if the user typed it).
        Returns True if successful.
        """
        if self._process and text:
            try:
                self._process.write(text.encode("utf-8"))
                return True
            except Exception as e:
                print(f"[TerminalWidget] Failed to send text: {e}")
        return False

    def run_command(self, command: str) -> bool:
        """
        Send a command + Enter to the shell.
        """
        return self.send_text(command.rstrip() + "\r")

    @property
    def current_cwd(self) -> str:
        return self._current_cwd
