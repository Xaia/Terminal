"""
Real PTY-backed terminal widget for Smart Terminal.

This is a genuine terminal:
- Uses ptyprocess to spawn a real shell attached to a PTY.
- Uses pyte for proper VT emulation (screen buffer, attributes, cursor).
- Renders into a QPlainTextEdit (or custom widget in future for better performance).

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
from PyQt6.QtWidgets import QPlainTextEdit, QWidget, QVBoxLayout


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
        self._dirty = False

        self._setup_ui()
        self._start_shell()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)   # Display only - we handle all input ourselves
        self.text_edit.setFont(QFont("JetBrains Mono", 11))
        self.text_edit.setStyleSheet("""
            QPlainTextEdit {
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

            # Periodic render of the terminal screen
            self._render_timer = QTimer(self)
            self._render_timer.timeout.connect(self._render_screen)
            self._render_timer.start(33)  # ~30 FPS

            self.title_changed.emit(f"{os.path.basename(self.shell)}")

        except Exception as e:
            self.text_edit.appendPlainText(f"Failed to start shell: {e}")
            self.text_edit.appendPlainText("Make sure /bin/bash exists or change the shell in settings.")

    def _read_from_pty(self) -> None:
        """Background thread: read from PTY and feed into pyte emulator."""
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
                        self._dirty = True
            except Exception:
                break

    def _render_screen(self) -> None:
        """Render the current pyte screen state into the QPlainTextEdit."""
        if not self._screen:
            return

        if not self._dirty:
            return

        # Build the display text from pyte's screen buffer
        lines = list(self._screen.display)

        # Simple render (we can add colors/attributes later)
        text = "\n".join(lines).rstrip("\n")

        # Only update if actually different
        if self.text_edit.toPlainText() != text:
            self.text_edit.setPlainText(text)

            # Try to put cursor roughly where pyte thinks it is
            cursor = self.text_edit.textCursor()
            row = self._screen.cursor.y
            col = self._screen.cursor.x
            position = row * (self._screen.columns + 1) + col   # rough approximation
            cursor.setPosition(min(position, len(text)))
            self.text_edit.setTextCursor(cursor)

        self._dirty = False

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
