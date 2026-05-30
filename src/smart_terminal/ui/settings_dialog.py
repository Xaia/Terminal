"""
Settings dialog for Smart Terminal.

Designed to be extensible. Currently contains:
- Appearance tab (theme selection)

Future tabs can include: Shortcuts, Behavior, Advanced, etc.
"""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from smart_terminal.settings import SettingsManager, get_theme_names


class SettingsDialog(QDialog):
    """Main settings dialog with tabs."""

    # Emitted when the user applies changes (theme changed, etc.)
    settings_changed = pyqtSignal()

    def __init__(self, settings_manager: SettingsManager, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(480, 360)
        self.settings_manager = settings_manager

        self._setup_ui()
        self._load_current_values()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        # Tab widget (ready for future tabs)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._create_appearance_tab(), "Appearance")
        # Future tabs:
        # self.tabs.addTab(self._create_shortcuts_tab(), "Shortcuts")
        # self.tabs.addTab(self._create_behavior_tab(), "Behavior")

        layout.addWidget(self.tabs)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel |
            QDialogButtonBox.StandardButton.Apply
        )

        self.apply_button = button_box.button(QDialogButtonBox.StandardButton.Apply)
        self.apply_button.clicked.connect(self._apply_changes)

        button_box.accepted.connect(self._accept_and_apply)
        button_box.rejected.connect(self.reject)

        layout.addWidget(button_box)

    def _create_appearance_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        group = QGroupBox("Theme")
        form = QFormLayout(group)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(get_theme_names())
        form.addRow("Color Theme:", self.theme_combo)

        layout.addWidget(group)
        layout.addStretch()

        # Future: font size, font family, cursor style, etc.

        return tab

    def _load_current_values(self) -> None:
        """Populate UI from current settings."""
        current_theme = self.settings_manager.settings.theme_name
        index = self.theme_combo.findText(current_theme)
        if index >= 0:
            self.theme_combo.setCurrentIndex(index)

    def _apply_changes(self) -> None:
        """Apply changes without closing the dialog."""
        self._save_from_ui()
        self.settings_changed.emit()

    def _accept_and_apply(self) -> None:
        """Apply changes and close dialog."""
        self._save_from_ui()
        self.settings_changed.emit()
        self.accept()

    def _save_from_ui(self) -> None:
        """Read values from UI and persist them."""
        theme_name = self.theme_combo.currentText()
        self.settings_manager.set_theme(theme_name)

    def get_selected_theme_name(self) -> str:
        """Helper for external code if needed."""
        return self.theme_combo.currentText()
