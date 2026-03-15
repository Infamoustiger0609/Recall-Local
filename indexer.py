"""File indexing pipeline implementation for RecallLocal."""

from __future__ import annotations

import logging
import queue
import sqlite3
import subprocess
from pathlib import Path
from threading import Event, Lock, Thread
from typing import TypedDict

import fitz
from docx import Document
from PIL import Image
from watchdog.events import FileSystemEvent, FileSystemEventHandler, FileSystemMovedEvent
from watchdog.observers import Observer

from config import AppConfig


class ProcessedPage(TypedDict):
    """Represents a processed page/image ready for embedding."""

    file_path: str
    page_number: int
    image: Image.Image
    filename: str
    modified_at: float
    file_type: str


class _IndexerEventHandler(FileSystemEventHandler):
    """Watchdog event handler that forwards supported file events to the index queue."""

    def __init__(self, indexer: FileIndexer) -> None:
        """Initialize the handler with a parent indexer reference."""
        super().__init__()
        self._indexer = indexer

    def on_created(self, event: FileSystemEvent) -> None:
        """Handle file creation events safely."""
        self._safe_enqueue(event)

    def on_modified(self, event: FileSystemEvent) -> None:
        """Handle file modification events safely."""
        self._safe_enqueue(event)

    def on_moved(self, event: FileSystemMovedEvent) -> None:
        """Handle file move events by enqueueing the destination path."""
        try:
            if not event.is_directory:
                self._indexer.enqueue_file(Path(event.dest_path))
        except Exception as error:  # pragma: no cover - defensive watchdog safety
            self._indexer.logger.exception("Failed to handle move event: %s", error)

    def _safe_enqueue(self, event: FileSystemEvent) -> None:
        """Enqueue event path while protecting the watchdog thread from exceptions."""
        try:
            if event.is_directory:
                return
            self._indexer.enqueue_file(Path(event.src_path))
        except Exception as error:  # pragma: no cover - defensive watchdog safety
            self._indexer.logger.exception("Failed to enqueue file event: %s", error)


class FileIndexer:
    """Watches configured folders and processes files into page-level payloads."""

    SUPPORTED_EXTENSIONS: tuple[str, ...] = (".pdf", ".docx", ".jpg", ".jpeg", ".png")
    BATCH_SIZE: int = 5

    def __init__(self, config: AppConfig) -> None:
        """Create an indexer with application configuration and persistent cache."""
        self._config = config
        self.logger = logging.getLogger("recalllocal.indexer")
        self._file_queue: queue.Queue[Path] = queue.Queue()
        self._processed_queue: queue.Queue[ProcessedPage] = queue.Queue()
        self._observer: Observer | None = None
        self._worker_thread: Thread | None = None
        self._db_lock = Lock()
        self._cache_db_path = self._resolve_cache_path()
        self._db = sqlite3.connect(self._cache_db_path, check_same_thread=False)
        self._initialize_cache()

    def run(self, stop_event: Event) -> None:
        """Start watcher and worker loops; stop cleanly when the event is set."""
        self._start_worker(stop_event=stop_event)
        self._start_observer()
        self._enqueue_existing_files()

        try:
            while not stop_event.is_set():
                stop_event.wait(timeout=0.5)
        finally:
            self._stop_observer()
            if self._worker_thread is not None:
                self._worker_thread.join(timeout=3.0)
            with self._db_lock:
                self._db.close()

    def watch_folders(self) -> list[Path]:
        """Return folders currently configured for indexing."""
        return self._config.watched_folders

    def enqueue_file(self, file_path: Path) -> None:
        """Add a supported file path to the processing queue."""
        normalized_path = file_path.expanduser()
        if normalized_path.suffix.lower() not in self.SUPPORTED_EXTENSIONS:
            return
        self._file_queue.put(normalized_path)

    def reindex_all(self) -> None:
        """Clear the indexed cache and enqueue all supported files from watched folders."""
        self.clear_cache()
        self._enqueue_existing_files()

    def clear_cache(self) -> None:
        """Delete all indexed-file records from the local SQLite cache."""
        with self._db_lock:
            self._db.execute("DELETE FROM indexed_files")
            self._db.commit()

    def get_processed_page(self, timeout: float | None = None) -> ProcessedPage:
        """Return one processed page payload from the output queue."""
        return self._processed_queue.get(timeout=timeout)

    def process_file(self, file_path: Path) -> list[ProcessedPage]:
        """Process a single supported file and return extracted page payloads."""
        suffix = file_path.suffix.lower()
        modified_at = file_path.stat().st_mtime
        if suffix == ".pdf":
            return self._process_pdf(file_path=file_path, modified_at=modified_at)
        if suffix == ".docx":
            return self._process_docx(file_path=file_path, modified_at=modified_at)
        if suffix in {".jpg", ".jpeg", ".png"}:
            return self._process_image(file_path=file_path, modified_at=modified_at)
        return []

    def _resolve_cache_path(self) -> Path:
        """Resolve cache database path near the configured vector DB path."""
        db_parent = self._config.db_path.expanduser().parent
        db_parent.mkdir(parents=True, exist_ok=True)
        return db_parent / "index_cache.sqlite3"

    def _initialize_cache(self) -> None:
        """Create cache tables if they do not already exist."""
        with self._db_lock:
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS indexed_files (
                    path TEXT NOT NULL,
                    modified_at REAL NOT NULL,
                    indexed_at REAL NOT NULL DEFAULT (strftime('%s','now')),
                    PRIMARY KEY (path, modified_at)
                )
                """
            )
            self._db.commit()

    def _start_worker(self, stop_event: Event) -> None:
        """Start the background worker that processes file paths in batches."""
        self._worker_thread = Thread(
            target=self._worker_loop,
            args=(stop_event,),
            daemon=True,
            name="recalllocal-indexer-worker",
        )
        self._worker_thread.start()

    def _start_observer(self) -> None:
        """Start watchdog observers for all existing watched folders."""
        observer = Observer()
        event_handler = _IndexerEventHandler(indexer=self)

        for folder in self.watch_folders():
            folder_path = folder.expanduser()
            if not folder_path.exists():
                self.logger.warning("Watched folder does not exist: %s", folder_path)
                continue
            try:
                observer.schedule(event_handler, str(folder_path), recursive=True)
            except Exception as error:
                self.logger.exception("Failed to watch folder %s: %s", folder_path, error)

        observer.start()
        self._observer = observer

    def _stop_observer(self) -> None:
        """Stop and join the watchdog observer if it is running."""
        if self._observer is None:
            return
        try:
            self._observer.stop()
            self._observer.join(timeout=3.0)
        except Exception as error:
            self.logger.exception("Failed to stop observer cleanly: %s", error)

    def _worker_loop(self, stop_event: Event) -> None:
        """Consume file queue in batches and publish processed pages."""
        while not stop_event.is_set() or not self._file_queue.empty():
            batch = self._next_batch()
            if not batch:
                continue
            self._process_batch(batch)
            for _ in batch:
                self._file_queue.task_done()

    def _next_batch(self) -> list[Path]:
        """Collect up to `BATCH_SIZE` items from the queue."""
        batch: list[Path] = []
        try:
            first_item = self._file_queue.get(timeout=0.5)
        except queue.Empty:
            return batch

        batch.append(first_item)
        for _ in range(self.BATCH_SIZE - 1):
            try:
                batch.append(self._file_queue.get_nowait())
            except queue.Empty:
                break
        return batch

    def _process_batch(self, batch: list[Path]) -> None:
        """Process each file path in a batch and handle errors gracefully."""
        for file_path in batch:
            try:
                if not file_path.exists():
                    continue
                modified_at = file_path.stat().st_mtime
                if self._is_already_indexed(file_path=file_path, modified_at=modified_at):
                    continue
                pages = self.process_file(file_path=file_path)
                for page_payload in pages:
                    self._processed_queue.put(page_payload)
                self._mark_indexed(file_path=file_path, modified_at=modified_at)
            except Exception as error:
                self.logger.exception("Failed to process file %s: %s", file_path, error)

    def _is_already_indexed(self, file_path: Path, modified_at: float) -> bool:
        """Return whether file path+mtime has already been indexed."""
        with self._db_lock:
            row = self._db.execute(
                "SELECT 1 FROM indexed_files WHERE path = ? AND modified_at = ? LIMIT 1",
                (str(file_path), modified_at),
            ).fetchone()
        return row is not None

    def _mark_indexed(self, file_path: Path, modified_at: float) -> None:
        """Record successful indexing for file path+mtime in SQLite cache."""
        with self._db_lock:
            self._db.execute(
                """
                INSERT OR REPLACE INTO indexed_files(path, modified_at, indexed_at)
                VALUES (?, ?, strftime('%s','now'))
                """,
                (str(file_path), modified_at),
            )
            self._db.commit()

    def _enqueue_existing_files(self) -> None:
        """Recursively enqueue all currently existing supported files."""
        for folder in self.watch_folders():
            folder_path = folder.expanduser()
            if not folder_path.exists():
                continue
            for path in folder_path.rglob("*"):
                if path.is_file() and path.suffix.lower() in self.SUPPORTED_EXTENSIONS:
                    self.enqueue_file(path)

    def _process_pdf(
        self,
        file_path: Path,
        modified_at: float,
        source_path: Path | None = None,
        source_file_type: str | None = None,
    ) -> list[ProcessedPage]:
        """Render PDF pages to PIL images at 150 DPI."""
        payloads: list[ProcessedPage] = []
        scale = 150.0 / 72.0
        matrix = fitz.Matrix(scale, scale)
        origin_path = source_path if source_path is not None else file_path
        file_type = source_file_type if source_file_type is not None else "pdf"

        with fitz.open(str(file_path)) as doc:
            for page_index, page in enumerate(doc, start=1):
                pixmap = page.get_pixmap(matrix=matrix)
                image_mode = "RGBA" if pixmap.alpha else "RGB"
                rendered_image = Image.frombytes(
                    image_mode,
                    (pixmap.width, pixmap.height),
                    pixmap.samples,
                )
                if image_mode == "RGBA":
                    rendered_image = rendered_image.convert("RGB")
                payloads.append(
                    {
                        "file_path": str(origin_path),
                        "page_number": page_index,
                        "image": rendered_image,
                        "filename": origin_path.name,
                        "modified_at": modified_at,
                        "file_type": file_type,
                    }
                )
        return payloads

    def _process_docx(self, file_path: Path, modified_at: float) -> list[ProcessedPage]:
        """Convert DOCX to PDF using LibreOffice and then render pages via PyMuPDF."""
        try:
            Document(str(file_path))
        except Exception as error:
            self.logger.exception("Failed to open DOCX %s: %s", file_path, error)
            return []

        converted_pdf = self._convert_docx_to_pdf(file_path=file_path)
        if converted_pdf is None:
            self.logger.warning(
                "TODO: Add non-LibreOffice DOCX conversion fallback for %s",
                file_path,
            )
            return []
        return self._process_pdf(
            file_path=converted_pdf,
            modified_at=modified_at,
            source_path=file_path,
            source_file_type="docx",
        )

    def _convert_docx_to_pdf(self, file_path: Path) -> Path | None:
        """Convert DOCX to PDF with LibreOffice; return output path on success."""
        output_dir = self._config.db_path.expanduser().parent / "docx_pdf_cache"
        output_dir.mkdir(parents=True, exist_ok=True)
        target_pdf = output_dir / f"{file_path.stem}.pdf"

        commands: list[list[str]] = [
            [
                "soffice",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                str(output_dir),
                str(file_path),
            ],
            [
                str(Path("C:/Program Files/LibreOffice/program/soffice.exe")),
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                str(output_dir),
                str(file_path),
            ],
            [
                str(Path("/usr/bin/libreoffice")),
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                str(output_dir),
                str(file_path),
            ],
        ]

        for command in commands:
            try:
                subprocess.run(command, check=True, capture_output=True, text=True)
                if target_pdf.exists():
                    return target_pdf
            except FileNotFoundError:
                continue
            except subprocess.CalledProcessError as error:
                self.logger.error(
                    "LibreOffice conversion failed for %s: %s",
                    file_path,
                    error.stderr.strip(),
                )
                return None
            except Exception as error:
                self.logger.exception("Unexpected DOCX conversion error for %s: %s", file_path, error)
                return None

        self.logger.warning("LibreOffice not found for DOCX conversion: %s", file_path)
        return None

    def _process_image(self, file_path: Path, modified_at: float) -> list[ProcessedPage]:
        """Load image files, resize to max 1024px longest side, and emit one payload."""
        with Image.open(file_path) as loaded_image:
            image = loaded_image.convert("RGB")
            image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            prepared_image = image.copy()

        return [
            {
                "file_path": str(file_path),
                "page_number": 1,
                "image": prepared_image,
                "filename": file_path.name,
                "modified_at": modified_at,
                "file_type": file_path.suffix.lower().lstrip("."),
            }
        ]
