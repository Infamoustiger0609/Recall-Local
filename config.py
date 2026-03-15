"""Configuration management for RecallLocal."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
import sys
import yaml


@dataclass(slots=True)
class ModelConfig:
    """Model names used by the local embedder pipeline."""

    text: str = "sentence-transformers/all-MiniLM-L6-v2"
    image: str = "byaldi/colpali-v1.2"
    ocr: str = "easyocr/en"


def _default_watched_folders() -> list[Path]:
    """Compute OS-aware default watched folders for the current user."""
    home = Path.home()
    candidates: list[Path] = []

    if sys.platform.startswith("win"):
        candidates = [
            home / "Downloads",
            home / "Desktop",
            home / "Documents",
        ]
    elif sys.platform == "darwin":
        candidates = [
            home / "Downloads",
            home / "Desktop",
            home / "Documents",
        ]
    else:
        candidates = [
            home / "Downloads",
            home / "Desktop",
            home / "Documents",
        ]

    existing = [path for path in candidates if path.exists()]
    return existing or [home]


@dataclass(slots=True)
class AppConfig:
    """Top-level configuration for RecallLocal."""

    watched_folders: list[Path] = field(default_factory=_default_watched_folders)
    hotkey: str = "<ctrl>+<shift>+f"
    models: ModelConfig = field(default_factory=ModelConfig)
    db_path: Path = Path.home() / ".recalllocal" / "db"

    def to_yaml_dict(self) -> dict[str, Any]:
        """Convert config to a YAML-serializable dictionary."""
        return {
            "watched_folders": [str(folder) for folder in self.watched_folders],
            "hotkey": self.hotkey,
            "models": asdict(self.models),
            "db_path": str(self.db_path),
        }


def _coerce_watched_folders(raw_value: Any) -> list[Path]:
    """Convert raw watched folder values to resolved Path objects."""
    if not isinstance(raw_value, list):
        return AppConfig().watched_folders
    coerced: list[Path] = []
    for item in raw_value:
        if isinstance(item, str):
            coerced.append(Path(item).expanduser())
    return coerced or AppConfig().watched_folders


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load config from disk or create defaults if the file is missing."""
    default_path = Path.home() / ".recalllocal" / "config.yaml"
    if config_path is None:
        config_path = default_path
    if not config_path.exists():
        default_config = AppConfig()
        save_config(config_path=config_path, config=default_config)
        return default_config
    with config_path.open("r", encoding="utf-8") as file:
        loaded: Any = yaml.safe_load(file)
    data: dict[str, Any] = loaded if isinstance(loaded, dict) else {}
    models_data: dict[str, Any] = data.get("models", {}) if isinstance(data.get("models", {}), dict) else {}
    models = ModelConfig(
        text=str(models_data.get("text", ModelConfig().text)),
        image=str(models_data.get("image", ModelConfig().image)),
        ocr=str(models_data.get("ocr", ModelConfig().ocr)),
    )
    return AppConfig(
        watched_folders=_coerce_watched_folders(data.get("watched_folders", [])),
        hotkey=str(data.get("hotkey", AppConfig().hotkey)),
        models=models,
        db_path=Path(str(data.get("db_path", AppConfig().db_path))).expanduser(),
    )


def save_config(config_path: Path, config: AppConfig) -> None:
    """Persist the provided configuration object to YAML."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8") as file:
        yaml.safe_dump(config.to_yaml_dict(), file, sort_keys=False)
