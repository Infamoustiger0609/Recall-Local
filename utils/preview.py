"""Thumbnail preview utilities for RecallLocal search results."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import PIL.Image

LOGGER = logging.getLogger("recalllocal.preview")
CACHE_DIR = Path("~/.recalllocal/thumbnails").expanduser()


def generate_thumbnail(
    file_path: Path,
    page_number: int,
    size: tuple[int, int] = (200, 200),
) -> PIL.Image.Image | None:
    """Generate or fetch a cached thumbnail image for a file page."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_key = hashlib.sha256(f"{file_path}{page_number}".encode()).hexdigest()
        cache_path = CACHE_DIR / f"{cache_key}.jpg"

        if cache_path.exists():
            with PIL.Image.open(cache_path) as cached_image:
                return cached_image.convert("RGB").copy()

        image = _build_source_image(file_path=file_path, page_number=page_number)
        image.thumbnail(size, PIL.Image.LANCZOS)
        image.save(cache_path, format="JPEG", quality=85)
        return image
    except Exception as error:
        LOGGER.exception("Failed to generate thumbnail for %s: %s", file_path, error)
        return PIL.Image.new("RGB", size, color=(180, 180, 180))


def get_thumbnail_cache_size() -> str:
    """Return total thumbnail cache size as a human-readable MB string."""
    try:
        if not CACHE_DIR.exists():
            return "0 MB"
        total_bytes = 0
        for item in CACHE_DIR.glob("*.jpg"):
            if item.is_file():
                total_bytes += item.stat().st_size
        total_mb = total_bytes / (1024 * 1024)
        return f"{total_mb:.1f} MB"
    except Exception:
        return "0 MB"


def clear_thumbnail_cache() -> int:
    """Delete cached JPG thumbnails and return number of removed files."""
    deleted = 0
    try:
        if not CACHE_DIR.exists():
            LOGGER.info("Cleared thumbnail cache: deleted 0 files")
            return 0
        for item in CACHE_DIR.glob("*.jpg"):
            try:
                item.unlink(missing_ok=True)
                deleted += 1
            except Exception as error:
                LOGGER.exception("Failed to delete thumbnail %s: %s", item, error)
        LOGGER.info("Cleared thumbnail cache: deleted %d files", deleted)
        return deleted
    except Exception as error:
        LOGGER.exception("Failed to clear thumbnail cache: %s", error)
        return deleted


def _build_source_image(file_path: Path, page_number: int) -> PIL.Image.Image:
    """Build a thumbnail source image from supported file types."""
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        return _thumbnail_from_pdf(file_path=file_path, page_number=page_number)
    if suffix in {".jpg", ".jpeg", ".png"}:
        with PIL.Image.open(file_path) as opened:
            return opened.convert("RGB").copy()
    if suffix == ".docx":
        image = PIL.Image.new("RGB", (400, 300), color=(220, 220, 220))
        # TODO: implement DOCX thumbnail generation in a future phase.
        return image
    return PIL.Image.new("RGB", (400, 300), color=(200, 200, 200))


def _thumbnail_from_pdf(file_path: Path, page_number: int) -> PIL.Image.Image:
    """Render a PDF page to a PIL image for thumbnail creation."""
    fitz_module = __import__("fitz")
    with fitz_module.open(str(file_path)) as doc:
        safe_index = max(page_number - 1, 0)
        if safe_index >= len(doc):
            safe_index = max(len(doc) - 1, 0)
        page = doc[safe_index]
        matrix = fitz_module.Matrix(1.5, 1.5)
        pixmap = page.get_pixmap(matrix=matrix)
        if pixmap.alpha:
            image = PIL.Image.frombytes("RGBA", (pixmap.width, pixmap.height), pixmap.samples)
            return image.convert("RGB")
        return PIL.Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
