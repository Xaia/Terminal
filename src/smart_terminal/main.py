"""Entry point for Smart Terminal (Konsole on steroids)."""

import sys
from PyQt6.QtWidgets import QApplication
from smart_terminal.app import SmartTerminalApp


def run_app() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("Smart Terminal")
    app.setApplicationDisplayName("Smart Terminal")

    window = SmartTerminalApp()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    run_app()
