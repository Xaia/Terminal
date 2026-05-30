"""
Settings dialog for Smart Terminal.

Designed to be extensible. Currently contains:
- Appearance tab (theme selection)
- AI / LLM tab (model path + download)

Future tabs can include: Shortcuts, Behavior, Advanced, etc.
"""

from pathlib import Path

from PyQt6.QtCore import pyqtSignal, QThread, QObject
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


class ModelDownloadWorker(QThread):
    """Background worker that downloads a model with progress updates."""
    progress = pyqtSignal(int)
    finished = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, repo_id: str, filename: str, local_dir: str):
        super().__init__()
        self.repo_id = repo_id
        self.filename = filename
        self.local_dir = local_dir
        self._cancelled = False
        self._tqdm_instance = None

    def run(self):
        try:
            from huggingface_hub import hf_hub_download
            from tqdm.auto import tqdm as base_tqdm

            class QtTqdm(base_tqdm):
                def __init__(self, *args, worker=None, **kwargs):
                    super().__init__(*args, **kwargs)
                    self._worker = worker

                def display(self, msg=None, pos=None):
                    super().display(msg, pos)
                    if self._worker and self.total and self.n is not None:
                        pct = min(100, int((self.n / self.total) * 100))
                        self._worker.progress.emit(pct)

            # Temporarily replace tqdm
            import tqdm.auto as tqdm_auto
            original_tqdm = tqdm_auto.tqdm
            tqdm_auto.tqdm = lambda *a, **kw: QtTqdm(*a, worker=self, **kw)

            try:
                local_path = hf_hub_download(
                    repo_id=self.repo_id,
                    filename=self.filename,
                    local_dir=self.local_dir,
                )
                if not self._cancelled:
                    self.progress.emit(100)
                    self.finished.emit(local_path)
            finally:
                tqdm_auto.tqdm = original_tqdm

        except Exception as e:
            if not self._cancelled:
                self.error.emit(str(e))

    def cancel(self):
        self._cancelled = True
        self.quit()


class SettingsDialog(QDialog):
    """Main settings dialog with tabs."""

    # Emitted when the user applies changes
    settings_changed = pyqtSignal()

    def __init__(self, settings_manager: SettingsManager, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(520, 420)
        self.settings_manager = settings_manager

        # Consistent modern dark styling
        self.setStyleSheet("""
            QDialog { background-color: #1e1e1e; color: #cccccc; }
            QTabWidget::pane { border: 1px solid #2d2d30; }
            QTabBar::tab {
                background: #252526; color: #aaaaaa; padding: 6px 14px;
            }
            QTabBar::tab:selected {
                background: #1e1e1e; color: white; border-bottom: 2px solid #4a9eff;
            }
            QGroupBox { border: 1px solid #333; margin-top: 10px; padding-top: 8px; }
            QGroupBox::title { color: #4a9eff; }
            QPushButton {
                background: #2d2d30; border: 1px solid #3c3c3c; padding: 5px 11px; border-radius: 4px;
            }
            QPushButton:hover { background: #353538; }
            QLineEdit, QComboBox {
                background: #2d2d30; border: 1px solid #3c3c3c; padding: 4px 8px; border-radius: 3px; color: #e0e0e0;
            }
        """)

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
        download_label = QLabel("Recommended small models for command categorization:")
        download_label.setWordWrap(True)

        self.download_gemma = QPushButton("Gemma-2-2B (≈1.7 GB) — Best balance")
        self.download_gemma.clicked.connect(lambda: self._download_model("bartowski/gemma-2-2b-it-GGUF", "gemma-2-2b-it-Q4_K_M.gguf"))

        self.download_qwen = QPushButton("Qwen2.5-3B (≈2.0 GB) — Very good at commands")
        self.download_qwen.clicked.connect(lambda: self._download_model("bartowski/Qwen2.5-3B-Instruct-GGUF", "qwen2.5-3b-instruct-q4_k_m.gguf"))

        self.download_phi = QPushButton("Phi-3.5-mini (≈2.3 GB) — Strong reasoning")
        self.download_phi.clicked.connect(lambda: self._download_model("bartowski/Phi-3.5-mini-instruct-GGUF", "phi-3.5-mini-instruct-q4_k_m.gguf"))

        download_layout = QVBoxLayout()
        download_layout.addWidget(download_label)
        download_layout.addWidget(self.download_gemma)
        download_layout.addWidget(self.download_qwen)
        download_layout.addWidget(self.download_phi)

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

    def _download_model(self, repo_id: str, filename: str):
        """Generic model downloader using huggingface_hub with proper progress."""
        try:
            from huggingface_hub import hf_hub_download
            from tqdm.auto import tqdm as base_tqdm
        except ImportError:
            QMessageBox.warning(
                self,
                "Missing Dependency",
                "huggingface_hub and tqdm are required for downloading.\n\n"
                "Install with:\n"
                "uv pip install huggingface_hub tqdm"
            )
            return

        target_dir = self.settings_manager.config_dir / "models"
        target_dir.mkdir(parents=True, exist_ok=True)

        # Create progress dialog with determinate range
        progress = QProgressDialog(f"Downloading {filename}...", "Cancel", 0, 100, self)
        progress.setWindowTitle("Downloading LLM Model")
        progress.setMinimumDuration(0)
        progress.setValue(0)
        progress.setAutoClose(True)

        # Worker for actual download
        worker = ModelDownloadWorker(repo_id, filename, str(target_dir))

        # Connect progress
        worker.progress.connect(progress.setValue)
        worker.finished.connect(lambda path: self._download_finished(path, progress))
        worker.error.connect(lambda msg: self._download_failed(msg, progress))

        progress.canceled.connect(worker.cancel)

        worker.start()

        # Keep reference
        self._active_download = worker

    def _download_finished(self, local_path: str, progress: QProgressDialog):
        progress.close()
        self.model_path_edit.setText(local_path)
        self.model_path_edit.setToolTip(local_path)

        # Check if the Python package is installed
        try:
            import llama_cpp  # noqa: F401
            package_ok = True
        except ImportError:
            package_ok = False

        msg = (
            f"Model downloaded successfully!\n\n{local_path}\n\n"
            "Click Apply or OK to load it."
        )
        if not package_ok:
            msg += (
                "\n\n⚠️  The 'llama-cpp-python' package appears to be missing.\n"
                "Try running in the Terminal folder:\n"
                "    uv sync"
            )

        QMessageBox.information(self, "Download Complete", msg)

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
