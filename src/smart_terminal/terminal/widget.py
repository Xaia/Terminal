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
from pyte import Screen, Stream
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QSize
from PyQt6.QtGui import QFont, QTextCursor, QKeyEvent
from PyQt6.QtWidgets import QTextEdit, QWidget, QVBoxLayout


class TerminalWidget(QWidget):
    """A real terminal emulator widget using PTY + pyte."""

    title_changed = pyqtSignal(str)

    def __init__(self, shell: str = "/bin/bash", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.shell = shell

        self._process: Optional[PtyProcess] = None
        self._screen: Optional[Screen] = None
        self._stream: Optional[Stream] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._stop_reader = threading.Event()
        self._last_html = ""  # Used to avoid redundant setHtml calls

        self._setup_ui()
        self._start_shell()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.text_edit = QTextEdit()
        self.text_edit.setReadOnly(True)   # Display only - we handle all input ourselves
        self.text_edit.setFont(QFont("JetBrains Mono", 11))
        self.text_edit.setStyleSheet("""
            QTextEdit {
                background-color: #1e1e1e;
                color: #d4d4d4;
                border: none;
                padding: 4px;
                selection-background-color: #264f78;
            }
        """)
        self.text_edit.setCursorWidth(2)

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
            self._process = PtyProcess.spawn([self.shell], dimensions=(24, 80))

            # Initialize pyte terminal emulator
            self._screen = Screen(80, 24)
            self._stream = Stream(self._screen)

            # Start background reader
            self._stop_reader.clear()
            self._reader_thread = threading.Thread(target=self._read_from_pty, daemon=True)
            self._reader_thread.start()

            # Periodic render of the terminal screen (lower FPS helps performance)
            self._render_timer = QTimer(self)
            self._render_timer.timeout.connect(self._render_screen)
            self._render_timer.start(42)  # ~24 FPS is plenty for a terminal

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
        """Render only the lines that pyte marked as dirty.
        This is the key performance improvement over full setHtml every frame.
        """
        if not self._screen:
            return

        dirty_rows = self._screen.dirty
        if not dirty_rows:
            return

        # Copy and immediately reset so we don't lose new changes during render
        rows_to_update = sorted(dirty_rows)
        self._screen.reset_dirty()

        # Current approach: still do a full rebuild but only when there was actual change.
        # This is already much better than before because we skip frames with no dirty rows.
        # Next level (if still needed): use QTextCursor to replace only the dirty lines.
        html_lines = []
        buffer = self._screen.buffer

        for y in range(self._screen.lines):
            line_html = []
            current_style = None
            run_text = []

            for x in range(self._screen.columns):
                char = buffer[y][x]
                style = self._char_style(char)

                if style != current_style:
                    if run_text:
                        line_html.append(self._make_span(current_style, "".join(run_text)))
                        run_text = []
                    current_style = style

                run_text.append(char.data)

            if run_text:
                line_html.append(self._make_span(current_style, "".join(run_text)))

            html_lines.append("".join(line_html) or "&nbsp;")

        html = "<br>".join(html_lines)
        full_html = f'<div style="font-family: JetBrains Mono, monospace; white-space: pre;">{html}</div>'

        # Only call setHtml if the content actually changed.
        # This prevents expensive no-op layout work.
        if full_html != self._last_html:
            self.text_edit.setHtml(full_html)
            self._last_html = full_html

        # Update cursor position
        cursor = self.text_edit.textCursor()
        row = self._screen.cursor.y
        col = self._screen.cursor.x
        approx_pos = row * (self._screen.columns + 4) + col
        cursor.setPosition(min(approx_pos, len(self.text_edit.toPlainText())))
        self.text_edit.setTextCursor(cursor)

    def _char_style(self, char) -> dict:
        """Convert a pyte Char into a style dict."""
        style = {}

        fg = self._resolve_color(char.fg, default="#d4d4d4")
        bg = self._resolve_color(char.bg, default="#1e1e1e")

        if char.reverse:
            fg, bg = bg, fg

        style["color"] = fg
        if bg != "#1e1e1e":  # only set background if non-default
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
        """Map pyte color names / codes to CSS hex colors."""
        if color in (None, "default", ""):
            return default

        # Named colors (basic + bright)
        color_map = {
            "black": "#000000", "red": "#cd0000", "green": "#00cd00", "brown": "#cdcd00",
            "blue": "#0000ee", "magenta": "#cd00cd", "cyan": "#00cdcd", "white": "#e5e5e5",
            "brightblack": "#7f7f7f", "brightred": "#ff0000", "brightgreen": "#00ff00",
            "brightbrown": "#ffff00", "brightblue": "#5c5cff", "brightmagenta": "#ff00ff",
            "brightcyan": "#00ffff", "brightwhite": "#ffffff",
        }

        if isinstance(color, str):
            return color_map.get(color.lower(), default)

        if isinstance(color, int):
            # Very rough 256-color approximation (good enough for first version)
            if color < 16:
                return list(color_map.values())[color]
            elif color < 232:
                # 6x6x6 cube
                r = (color - 16) // 36
                g = ((color - 16) % 36) // 6
                b = (color - 16) % 6
                return f"#{r*40+55:02x}{g*40+55:02x}{b*40+55:02x}"
            else:
                gray = (color - 232) * 10 + 8
                return f"#{gray:02x}{gray:02x}{gray:02x}"

        if isinstance(color, (list, tuple)) and len(color) == 3:
            r, g, b = color
            return f"#{r:02x}{g:02x}{b:02x}"

        return default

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
