"""First-time setup script for RecallLocal."""

from __future__ import annotations

import shutil
from pathlib import Path


def create_directories() -> None:
    """Create required RecallLocal directories in the user home folder."""
    base = Path.home() / ".recalllocal"
    (base / "db").mkdir(parents=True, exist_ok=True)
    (base / "models").mkdir(parents=True, exist_ok=True)
    (base / "thumbnails").mkdir(parents=True, exist_ok=True)
    (base / "logs").mkdir(parents=True, exist_ok=True)
    print("✅ Created RecallLocal directories")


def copy_default_config() -> None:
    """Copy local default config to user config location if it does not exist."""
    source = Path(__file__).resolve().parent / "config.yaml"
    dest = Path.home() / ".recalllocal" / "config.yaml"
    if dest.exists():
        print("ℹ️  Config already exists, skipping")
        return
    if source.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        print("✅ Default config installed")
        return
    print("⚠️  Default config.yaml not found next to install.py")


def download_models() -> None:
    """Download text and vision embedding models to local cache."""
    print("Downloading embedding models (one-time, ~1.5 GB)...")

    try:
        from sentence_transformers import SentenceTransformer  # type: ignore

        print("  Downloading BAAI/bge-small-en-v1.5...")
        SentenceTransformer(
            "BAAI/bge-small-en-v1.5",
            cache_folder=str(Path.home() / ".recalllocal" / "models"),
        )
        print("  ✅ BGE text model ready")
    except Exception as error:
        print(f"  ❌ BGE text model failed: {error}")

    try:
        print("  Downloading vidore/colqwen2-v1.0 (vision model, ~1.2 GB)...")
        from byaldi import RAGMultiModalModel  # type: ignore

        RAGMultiModalModel.from_pretrained("vidore/colqwen2-v1.0")
        print("  ✅ ColQwen2 vision model ready")
    except Exception as error:
        print(f"  ⚠️  ColQwen2 unavailable: {error}")
        print("  Downloading CLIP fallback (ViT-B-32)...")
        try:
            import open_clip  # type: ignore

            open_clip.create_model_and_transforms("ViT-B-32", pretrained="openai")
            print("  ✅ CLIP fallback model ready")
        except Exception as clip_error:
            print(f"  ❌ CLIP also failed: {clip_error}")
            print("     Run: pip install open-clip-torch")


def run_health_check() -> bool:
    """Run dependency health check and return whether startup is safe."""
    from utils.health import check_dependencies

    _, can_start = check_dependencies()
    return can_start


if __name__ == "__main__":
    print("RecallLocal — First Time Setup")
    print("══════════════════════════════")
    create_directories()
    copy_default_config()
    download_models()
    print()
    can_start = run_health_check()
    print()
    if can_start:
        print("✅ Setup complete! Run: python main.py")
    else:
        print("❌ Setup incomplete. Fix the issues above, then re-run install.py")
