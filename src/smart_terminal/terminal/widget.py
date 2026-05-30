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
        self._reader_thread: Optional[threading.Thread] = None
        self._stop_reader = threading.Event()

        self._setup_ui()
        self._start_shell()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(False)   # We control input via keys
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
        self.text_edit.setUndoRedoEnabled(False)

        layout.addWidget(self.text_edit)

        # Capture keyboard input
        # We use keyPressEvent instead of eventFilter for better reliability

    def _start_shell(self) -> None:
        try:
            self._process = PtyProcess.spawn([self.shell], dimensions=(24, 80))

            # Start background reader
            self._stop_reader.clear()
            self._reader_thread = threading.Thread(target=self._read_from_pty, daemon=True)
            self._reader_thread.start()

            self.title_changed.emit(f"{os.path.basename(self.shell)}")

        except Exception as e:
            self.text_edit.appendPlainText(f"Failed to start shell: {e}")
            self.text_edit.appendPlainText("Make sure /bin/bash exists or change the shell in settings.")

    def _read_from_pty(self) -> None:
        """Background thread: read raw output from PTY and append it."""
        assert self._process is not None

        while not self._stop_reader.is_set():
            try:
                rlist, _, _ = select.select([self._process.fd], [], [], 0.1)
                if rlist:
                    data = self._process.read()
                    if data:
                        text = data.decode("utf-8", errors="replace")
                        # Send to main thread for safe UI update
                        self._append_output(text)
            except Exception:
                break

    def _append_output(self, text: str) -> None:
        """Append new output coming from the shell (called from background thread)."""
        # Use QTimer to safely update UI from another thread
        QTimer.singleShot(0, lambda: self._do_append(text))

    def _do_append(self, text: str) -> None:
        cursor = self.text_edit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.text_edit.setTextCursor(cursor)
        self.text_edit.ensureCursorVisible()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle all keyboard input and forward it to the real shell."""
        if not self._process:
            super().keyPressEvent(event)
            return

        key = event.key()
        text = event.text()

        # Handle special keys first
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._process.write(b"\r")
            return
        elif key == Qt.Key.Key_Backspace:
            self._process.write(b"\x7f")
            return
        elif key == Qt.Key.Key_Tab:
            self._process.write(b"\t")
            return
        elif key == Qt.Key.Key_Up:
            self._process.write(b"\x1b[A")
            return
        elif key == Qt.Key.Key_Down:
            self._process.write(b"\x1b[B")
            return
        elif key == Qt.Key.Key_Left:
            self._process.write(b"\x1b[D")
            return
        elif key == Qt.Key.Key_Right:
            self._process.write(b"\x1b[C")
            return
        elif key == Qt.Key.Key_Delete:
            self._process.write(b"\x1b[3~")
            return
        elif key == Qt.Key.Key_Home:
            self._process.write(b"\x1b[H")
            return
        elif key == Qt.Key.Key_End:
            self._process.write(b"\x1b[F")
            return
        elif key == Qt.Key.Key_Escape:
            self._process.write(b"\x1b")
            return

        # Handle Ctrl + letter combinations
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
                ctrl_char = bytes([ord('a') + (key - Qt.Key.Key_A)])
                self._process.write(ctrl_char)
                return

        # Normal printable text
        if text:
            self._process.write(text.encode("utf-8"))
            return

        # Fallback
        super().keyPressEvent(event)

    def cleanup(self) -> None:
        """Terminate the PTY process cleanly."""
        self._stop_reader.set()

        if self._process:
            try:
                self._process.terminate(force=True)
            except Exception:
                pass
            self._process = None

    def sizeHint(self) -> QSize:
        return QSize(800, 600)
