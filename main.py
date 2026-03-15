"""RecallLocal application bootstrap and service wiring."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from pathlib import Path
from types import FrameType
from typing import Any

import PIL.Image

from config import AppConfig, load_config
from gui import RecallLocalApp
from hotkey import HotkeyListener
from retriever import search_engine, vector_store
from tray import TrayIcon
from utils.logger import setup_logger
from utils.preview import get_thumbnail_cache_size

try:
    from indexer import IndexerService as ImportedIndexerService
except ImportError:
    ImportedIndexerService = None
from indexer import FileIndexer

RUNTIME_CONFIG: AppConfig | None = None
LOGGER = logging.getLogger("recalllocal.main")


class _IndexerServiceAdapter:
    """Adapter that exposes IndexerService-like API over FileIndexer."""

    def __init__(self, config: AppConfig) -> None:
        """Create adapter with underlying file indexer and stop event."""
        self._indexer = FileIndexer(config)
        self._stop_event = threading.Event()
        self._logger = logging.getLogger("recalllocal.indexer_adapter")

    def start(self) -> None:
        """Run indexer loop until stopped."""
        self._stop_event.clear()
        self._indexer.run(stop_event=self._stop_event)

    def stop(self) -> None:
        """Signal indexer loop to stop."""
        self._stop_event.set()

    def reindex_all(self) -> None:
        """Trigger full file reindex."""
        self._indexer.reindex_all()

    def pause(self) -> None:
        """Pause stub for tray compatibility."""
        self._logger.info("TODO: pause() not implemented in FileIndexer")

    def resume(self) -> None:
        """Resume stub for tray compatibility."""
        self._logger.info("TODO: resume() not implemented in FileIndexer")


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for service and utility modes."""
    parser = argparse.ArgumentParser(
        prog="RecallLocal",
        description="Offline personal file retriever",
    )
    parser.add_argument(
        "--search",
        type=str,
        metavar="QUERY",
        help="Run a text search and print results, then exit",
    )
    parser.add_argument(
        "--search-image",
        type=str,
        metavar="IMAGE_PATH",
        help="Run an image search and print results, then exit",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="Print index stats and exit",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear the vector DB and re-index all files",
    )
    parser.add_argument(
        "--config",
        type=str,
        metavar="PATH",
        help="Path to a custom config.yaml",
    )
    return parser.parse_args()


def run_cli_search(query_text: str = "", query_image_path: str | None = None) -> None:
    """Execute one-off CLI search and print formatted results."""
    query_image: PIL.Image.Image | None = None
    if query_image_path:
        with PIL.Image.open(Path(query_image_path).expanduser()) as loaded_image:
            query_image = loaded_image.convert("RGB").copy()

    results = search_engine.search(
        query_text=query_text,
        query_image=query_image,
        top_k=5,
    )
    if not results:
        print("No results found.")
        return

    separator = "-" * 33
    for index, result in enumerate(results, start=1):
        print(separator)
        print(f"Result {index} - score: {result.score:.2f}")
        print(f"File: {result.file_path}")
        print(f"Page: {result.page_number}")
        print(f"Reason: {result.reason}")
    print(separator)


def run_stats() -> None:
    """Print indexing and configuration stats for the current runtime config."""
    config = RUNTIME_CONFIG or load_config()
    watched = ", ".join(str(folder) for folder in config.watched_folders)
    print("RecallLocal - Index Stats")
    print("-" * 25)
    print(f"Total indexed pages : {vector_store.count()}")
    print(f"Thumbnail cache     : {get_thumbnail_cache_size()}")
    print(f"Watched folders     : {watched}")
    print(f"DB path             : {config.db_path}")
    print(f"Hotkey              : {config.hotkey}")


def reset_index(config: AppConfig) -> None:
    """Clear vector DB, SQLite cache, and thumbnail cache for a full rebuild."""
    print("Resetting RecallLocal index...")

    # Step 1: Clear ChromaDB collection
    try:
        import chromadb
        client = chromadb.PersistentClient(path=str(config.db_path))
        client.delete_collection("recalllocal_pages")
        print("[OK] Vector DB cleared")
    except Exception as error:
        print(f"[WARN] Could not clear vector DB: {error}")

    # Step 2: Clear SQLite index cache
    try:
        import sqlite3
        cache_path = Path.home() / ".recalllocal" / "index_cache.db"
        if cache_path.exists():
            conn = sqlite3.connect(str(cache_path))
            conn.execute("DELETE FROM indexed_files")
            conn.commit()
            conn.close()
            print("[OK] Index cache cleared")
        else:
            print("[INFO] No index cache found")
    except Exception as error:
        print(f"[WARN] Could not clear index cache: {error}")

    # Step 3: Clear thumbnail cache
    try:
        from utils.preview import clear_thumbnail_cache
        count = clear_thumbnail_cache()
        print(f"[OK] Cleared {count} cached thumbnails")
    except Exception as error:
        print(f"[WARN] Could not clear thumbnails: {error}")

    print("\n[OK] Reset complete. Run python main.py to re-index.")


class RecallLocalService:
    """Coordinates indexer, GUI, hotkey listener, and tray lifecycle."""

    def __init__(self, config: AppConfig) -> None:
        """Initialize service components and control primitives."""
        self.config = config
        if ImportedIndexerService is not None:
            self.indexer: Any = ImportedIndexerService(config)
        else:
            self.indexer = _IndexerServiceAdapter(config)
        self.hotkey_listener: HotkeyListener | None = None
        self.tray: TrayIcon | None = None
        self.app: RecallLocalApp | None = None
        self._shutdown_event = threading.Event()
        self._show_requested = threading.Event()

    def _show_popup(self) -> None:
        """Request popup display from non-main threads using an event flag."""
        self._show_requested.set()

    def _start_embedding_consumer(self) -> None:
        """Start background thread that reads processed pages and stores embeddings."""

        def consume() -> None:
            """Read pages from indexer queue, embed them, and store in vector DB."""
            from embedder import ImageEmbedder
            from retriever import VectorStore

            embedder = ImageEmbedder()
            store = VectorStore()
            LOGGER.info("Embedding consumer started.")

            while not self._shutdown_event.is_set():
                try:
                    # Block for up to 1 second waiting for a page
                    page = self.indexer._indexer._processed_queue.get(timeout=1.0)

                    # Embed the page image
                    embedding = embedder.embed_image(page["image"])
                    page["embedding"] = embedding
                    page["embedding_type"] = embedder.backend_name

                    # Store in ChromaDB
                    stored = store.add_page(page)
                    if stored:
                        LOGGER.info(
                            "Stored: %s page %s (total: %s)",
                            page["filename"],
                            page["page_number"],
                            store.count(),
                        )
                    else:
                        LOGGER.debug(
                            "Skipped (already exists): %s page %s",
                            page.get("filename"),
                            page.get("page_number"),
                        )
                except Exception:
                    # queue.Empty on timeout is expected — just loop again
                    continue

            LOGGER.info("Embedding consumer stopped.")

        threading.Thread(
            target=consume,
            daemon=True,
            name="recalllocal-embedding-consumer",
        ).start()

    def start(self) -> None:
        """Start all RecallLocal background services and run GUI main loop."""
        LOGGER.info("================================")
        LOGGER.info("      RecallLocal starting      ")
        LOGGER.info("================================")

        # Health check on startup
        try:
            from utils.health import check_dependencies
            _, can_start = check_dependencies()
            if not can_start:
                LOGGER.critical(
                    "Critical dependency check failed. "
                    "Run python install.py to diagnose."
                )
                sys.exit(1)
        except ImportError:
            LOGGER.warning("utils/health.py not found - skipping health check")

        if vector_store.count() == 0:
            LOGGER.info("No files indexed yet. Starting full index of watched folders...")

        # Start indexer (produces pages into _processed_queue)
        threading.Thread(
            target=self.indexer.start,
            daemon=True,
            name="recalllocal-indexer",
        ).start()

        # Start embedding consumer (reads from _processed_queue, stores to ChromaDB)
        self._start_embedding_consumer()

        self.app = RecallLocalApp()

        self.hotkey_listener = HotkeyListener(
            hotkey=self.config.hotkey,
            callback=self._show_popup,
        )
        self.hotkey_listener.start()

        self.tray = TrayIcon(
            on_show=self._show_popup,
            on_quit=self.stop,
            on_reindex=self.indexer.reindex_all,
        )
        self.tray.set_indexer(self.indexer)

        signal.signal(signal.SIGINT, self._signal_handler)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, self._signal_handler)

        threading.Thread(
            target=self.tray.run,
            daemon=True,
            name="recalllocal-tray",
        ).start()

        watched = ", ".join(str(folder) for folder in self.config.watched_folders)
        LOGGER.info("RecallLocal is running. Press %s to search.", self.config.hotkey)
        LOGGER.info("Watching: %s", watched)

        def poll_show_request() -> None:
            """Poll popup request event and show popup on Tk main thread."""
            if self.app is None or self._shutdown_event.is_set():
                return
            if self._show_requested.is_set():
                self._show_requested.clear()
                self.app.show()
            self.app.root.after(100, poll_show_request)

        self.app.root.after(100, poll_show_request)
        self.app.run()

    def stop(self) -> None:
        """Stop all components safely and signal shutdown completion."""
        if self._shutdown_event.is_set():
            return
        LOGGER.info("RecallLocal shutting down...")
        try:
            self.indexer.stop()
        except Exception as error:
            LOGGER.exception("Failed to stop indexer cleanly: %s", error)
        if self.hotkey_listener is not None:
            self.hotkey_listener.stop()
        if self.tray is not None:
            self.tray.stop()
        if self.app is not None:
            self.app.stop()
        self._shutdown_event.set()
        LOGGER.info("Goodbye.")

    def _signal_handler(self, signum: int, frame: FrameType | None) -> None:
        """Handle process signals by initiating normal shutdown."""
        _ = signum
        _ = frame
        self.stop()


def _load_runtime_config(config_path_arg: str | None) -> AppConfig:
    """Load runtime config from custom path or default local config.yaml."""
    config_path = Path(config_path_arg).expanduser() if config_path_arg else None
    return load_config(config_path)


if __name__ == "__main__":
    setup_logger(log_dir=Path("logs"))
    args = parse_args()
    RUNTIME_CONFIG = _load_runtime_config(args.config)

    if args.stats:
        run_stats()
        sys.exit(0)

    if args.reset:
        reset_index(RUNTIME_CONFIG)
        sys.exit(0)

    if args.search:
        run_cli_search(query_text=args.search)
        sys.exit(0)

    if args.search_image:
        run_cli_search(query_image_path=args.search_image)
        sys.exit(0)

    service = RecallLocalService(RUNTIME_CONFIG)
    service.start()