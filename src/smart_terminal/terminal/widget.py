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
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor, QKeyEvent, QTextCharFormat, QColor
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

        self._setup_ui()
        self._start_shell()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setFont(QFont("JetBrains Mono", 11))
        self.text_edit.setStyleSheet("""
            QPlainTextEdit {
                background-color: #1e1e1e;
                color: #d4d4d4;
                border: none;
                padding: 4px;
            }
        """)
        # Make it feel more terminal-like
        self.text_edit.setCursorWidth(2)

        layout.addWidget(self.text_edit)

        # Capture keyboard input
        self.text_edit.installEventFilter(self)

    def _start_shell(self) -> None:
        try:
            self._process = PtyProcess.spawn([self.shell], dimensions=(24, 80))

            # Set up pyte screen (rows, cols)
            self._screen = Screen(80, 24)
            self._stream = Stream(self._screen)

            # Start background reader
            self._stop_reader.clear()
            self._reader_thread = threading.Thread(target=self._read_from_pty, daemon=True)
            self._reader_thread.start()

            # Periodic UI refresh
            self._refresh_timer = QTimer(self)
            self._refresh_timer.timeout.connect(self._render_screen)
            self._refresh_timer.start(50)  # 20 FPS is plenty for terminal

            self.title_changed.emit(f"{os.path.basename(self.shell)}")

        except Exception as e:
            self.text_edit.appendPlainText(f"Failed to start shell: {e}")
            self.text_edit.appendPlainText("Make sure /bin/bash exists or change the shell in settings.")

    def _read_from_pty(self) -> None:
        """Background thread: read bytes from the PTY and feed to pyte."""
        assert self._process is not None
        assert self._stream is not None

        while not self._stop_reader.is_set():
            try:
                # Wait for data with timeout so we can exit cleanly
                rlist, _, _ = select.select([self._process.fd], [], [], 0.1)
                if rlist:
                    data = self._process.read()
                    if data:
                        self._stream.feed(data.decode("utf-8", errors="replace"))
            except Exception:
                break

    def _render_screen(self) -> None:
        """Render the current pyte screen into the QPlainTextEdit."""
        if not self._screen:
            return

        lines = []
        for row in self._screen.display:
            lines.append(row)

        # Simple rendering (we can improve with colors/attributes later)
        text = "\n".join(lines).rstrip()

        # Only update if changed (crude but effective)
        current = self.text_edit.toPlainText()
        if current != text:
            # Preserve scroll position roughly
            scrollbar = self.text_edit.verticalScrollBar()
            at_bottom = scrollbar.value() == scrollbar.maximum()

            cursor = self.text_edit.textCursor()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(text)

            if at_bottom:
                self.text_edit.moveCursor(QTextCursor.MoveOperation.End)

    def eventFilter(self, obj, event):  # type: ignore[override]
        if obj is self.text_edit and event.type() == QKeyEvent.Type.KeyPress:
            self._handle_key_event(event)
            return True
        return super().eventFilter(obj, event)

    def _handle_key_event(self, event: QKeyEvent) -> None:
        """Send keystrokes to the real shell via PTY."""
        if not self._process or self._process.terminate:
            return

        text = event.text()
        key = event.key()

        if text:
            # Normal printable characters
            self._process.write(text.encode("utf-8"))
        else:
            # Special keys
            if key == Qt.Key.Key_Return or key == Qt.Key.Key_Enter:
                self._process.write(b"\r")
            elif key == Qt.Key.Key_Backspace:
                self._process.write(b"\x7f")
            elif key == Qt.Key.Key_Tab:
                self._process.write(b"\t")
            elif key == Qt.Key.Key_Up:
                self._process.write(b"\x1b[A")
            elif key == Qt.Key.Key_Down:
                self._process.write(b"\x1b[B")
            elif key == Qt.Key.Key_Right:
                self._process.write(b"\x1b[C")
            elif key == Qt.Key.Key_Left:
                self._process.write(b"\x1b[D")
            elif key == Qt.Key.Key_Escape:
                self._process.write(b"\x1b")
            # Add more as needed (PageUp, Home, etc.)

    def cleanup(self) -> None:
        """Terminate the PTY process cleanly."""
        self._stop_reader.set()

        if self._refresh_timer:
            self._refresh_timer.stop()

        if self._process:
            try:
                self._process.terminate(force=True)
            except Exception:
                pass
            self._process = None

    def sizeHint(self) -> QSize:
        return QSize(800, 600)
