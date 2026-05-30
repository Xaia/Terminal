"""
Settings dialog for Smart Terminal.

Designed to be extensible. Currently contains:
- Appearance tab (theme selection)
- AI / LLM tab (model path + download)

Future tabs can include: Shortcuts, Behavior, Advanced, etc.
"""

from pathlib import Path

from PyQt6.QtCore import pyqtSignal, QThread, pyqtSlot
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from smart_terminal.settings import SettingsManager, get_theme_names


class SettingsDialog(QDialog):
    """Main settings dialog with tabs."""

    # Emitted when the user applies changes
    settings_changed = pyqtSignal()

    def __init__(self, settings_manager: SettingsManager, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(520, 420)
        self.settings_manager = settings_manager

        self._setup_ui()
        self._load_current_values()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._create_appearance_tab(), "Appearance")
        self.tabs.addTab(self._create_llm_tab(), "AI / LLM")
        # Future: Shortcuts, Behavior, etc.

        layout.addWidget(self.tabs)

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

    # ------------------------------------------------------------------
    # Appearance Tab
    # ------------------------------------------------------------------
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

        return tab

    # ------------------------------------------------------------------
    # AI / LLM Tab
    # ------------------------------------------------------------------
    def _create_llm_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        group = QGroupBox("Local LLM for Command Categorization")
        form = QFormLayout(group)

        # Model path
        self.model_path_edit = QLineEdit()
        self.model_path_edit.setPlaceholderText("No model configured")
        self.model_path_edit.setReadOnly(True)

        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_model)

        path_layout = QHBoxLayout()
        path_layout.addWidget(self.model_path_edit)
        path_layout.addWidget(browse_btn)

        form.addRow("Model File (.gguf):", path_layout)

        # Download section
        download_label = QLabel(
            "You can download a small, fast model recommended for this app.\n"
            "Recommended: <b>Gemma-2-2B</b> (≈1.6 GB) — excellent quality/speed balance."
        )
        download_label.setWordWrap(True)

        self.download_btn = QPushButton("Download Recommended Model")
        self.download_btn.clicked.connect(self._download_recommended_model)

        download_layout = QVBoxLayout()
        download_layout.addWidget(download_label)
        download_layout.addWidget(self.download_btn)

        layout.addWidget(group)
        layout.addLayout(download_layout)
        layout.addStretch()

        return tab

    def _browse_model(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select LLM Model",
            str(Path.home()),
            "GGUF Models (*.gguf);;All Files (*)"
        )
        if path:
            self.model_path_edit.setText(path)
            self.model_path_edit.setToolTip(path)

    def _download_recommended_model(self):
        """Download Gemma-2-2B Q4_K_M using huggingface_hub."""
        try:
            from huggingface_hub import hf_hub_download
        except ImportError:
            QMessageBox.warning(
                self,
                "Missing Dependency",
                "huggingface_hub is required for downloading.\n\n"
                "Install it with:\n"
                "uv pip install huggingface_hub"
            )
            return

        target_dir = self.settings_manager.config_dir / "models"
        target_dir.mkdir(parents=True, exist_ok=True)

        repo_id = "bartowski/gemma-2-2b-it-GGUF"
        filename = "gemma-2-2b-it-Q4_K_M.gguf"

        progress = QProgressDialog("Downloading model...", "Cancel", 0, 0, self)
        progress.setWindowTitle("Downloading LLM Model")
        progress.setMinimumDuration(0)
        progress.show()

        def download_thread():
            try:
                local_path = hf_hub_download(
                    repo_id=repo_id,
                    filename=filename,
                    local_dir=str(target_dir),
                    resume_download=True,
                )
                self._download_finished(local_path, progress)
            except Exception as e:
                self._download_failed(str(e), progress)

        import threading
        t = threading.Thread(target=download_thread, daemon=True)
        t.start()

    def _download_finished(self, local_path: str, progress: QProgressDialog):
        progress.close()
        self.model_path_edit.setText(local_path)
        self.model_path_edit.setToolTip(local_path)
        QMessageBox.information(
            self,
            "Download Complete",
            f"Model downloaded successfully!\n\nPath:\n{local_path}\n\n"
            "Click Apply or OK to use it."
        )

    def _download_failed(self, error: str, progress: QProgressDialog):
        progress.close()
        QMessageBox.critical(
            self,
            "Download Failed",
            f"Failed to download the model.\n\nError: {error}\n\n"
            "You can manually download from:\n"
            "https://huggingface.co/bartowski/gemma-2-2b-it-GGUF"
        )

    # ------------------------------------------------------------------
    # Load / Save
    # ------------------------------------------------------------------
    def _load_current_values(self) -> None:
        # Appearance
        current_theme = self.settings_manager.settings.theme_name
        index = self.theme_combo.findText(current_theme)
        if index >= 0:
            self.theme_combo.setCurrentIndex(index)

        # LLM
        model_path = self.settings_manager.llm_model_path
        if model_path:
            self.model_path_edit.setText(model_path)
            self.model_path_edit.setToolTip(model_path)

    def _apply_changes(self) -> None:
        self._save_from_ui()
        self.settings_changed.emit()

    def _accept_and_apply(self) -> None:
        self._save_from_ui()
        self.settings_changed.emit()
        self.accept()

    def _save_from_ui(self) -> None:
        # Theme
        theme_name = self.theme_combo.currentText()
        self.settings_manager.set_theme(theme_name)

        # LLM Model Path
        model_path = self.model_path_edit.text().strip()
        self.settings_manager.set_llm_model_path(model_path)
