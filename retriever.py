"""ChromaDB storage layer for RecallLocal page embeddings."""

from __future__ import annotations

import os
import hashlib
import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb
import numpy as np
import PIL.Image

from config import load_config
from embedder import image_embedder, text_embedder
from utils.preview import generate_thumbnail


@dataclass(slots=True)
class SearchResult:
    """Represents a fused retrieval result with preview and ranking context."""

    file_path: Path
    page_number: int
    filename: str
    score: float
    thumbnail: PIL.Image.Image | None
    reason: str
    embedding_type: str
    file_type: str


class VectorStore:
    """Stores and retrieves page vectors in a persistent ChromaDB collection."""

    def __init__(self, db_path: Path | None = None) -> None:
        """Initialize persistent ChromaDB client and collection."""
        self._logger = logging.getLogger("recalllocal.vector_store")
        self._db_path = self._resolve_db_path(db_path=db_path)
        self._db_path.mkdir(parents=True, exist_ok=True)
        self._client: Any | None = None
        self._collection: Any | None = None
        try:
            self._client = chromadb.PersistentClient(path=str(self._db_path))
            self._collection = self._client.get_or_create_collection(
                name="recalllocal_pages",
                metadata={"hnsw:space": "cosine"},
            )
            existing_count = self.count()
            self._logger.info("Vector store ready with %d existing documents.", existing_count)
        except Exception as error:
            self._logger.exception("Failed to initialize vector store: %s", error)

    def add_page(self, page_dict: dict[str, Any]) -> bool:
        """Upsert one embedded page into ChromaDB; return success status."""
        try:
            if self._collection is None:
                return False
            if page_dict.get("embedding") is None:
                return False
            if page_dict.get("embedding_type") == "failed":
                return False

            embedding = np.asarray(page_dict["embedding"], dtype=np.float32)
            file_path = str(page_dict["file_path"])
            page_number = int(page_dict["page_number"])
            doc_id = hashlib.sha256(f"{file_path}::{page_number}".encode()).hexdigest()

            metadata: dict[str, Any] = {
                "file_path": file_path,
                "page_number": page_number,
                "filename": str(page_dict["filename"]),
                "modified_at": float(page_dict["modified_at"]),
                "file_type": str(page_dict["file_type"]),
                "embedding_type": str(page_dict["embedding_type"]),
            }
            self._collection.upsert(
                ids=[doc_id],
                embeddings=[embedding.tolist()],
                metadatas=[metadata],
            )
            return True
        except Exception as error:
            self._logger.exception("Failed to store page vector: %s", error)
            return False

    def add_pages_batch(self, page_dicts: list[dict[str, Any]]) -> int:
        """Store many embedded pages and return how many succeeded."""
        success_count = 0
        for page_dict in page_dicts:
            if self.add_page(page_dict):
                success_count += 1
        self._logger.info("Stored %d/%d pages to vector DB", success_count, len(page_dicts))
        return success_count

    def delete_file(self, file_path: str) -> int:
        """Delete all page vectors associated with a file path."""
        try:
            if self._collection is None:
                return 0
            result = self._collection.get(where={"file_path": str(file_path)})
            raw_ids = result.get("ids", [])
            ids: list[str] = [str(item) for item in raw_ids if item is not None]
            if not ids:
                self._logger.info("Deleted 0 pages for file: %s", Path(file_path).name)
                return 0

            self._collection.delete(ids=ids)
            deleted_count = len(ids)
            self._logger.info("Deleted %d pages for file: %s", deleted_count, Path(file_path).name)
            return deleted_count
        except Exception as error:
            self._logger.exception("Failed to delete vectors for file %s: %s", file_path, error)
            return 0

    def count(self) -> int:
        """Return number of stored vectors, or zero on failure."""
        try:
            if self._collection is None:
                return 0
            return int(self._collection.count())
        except Exception as error:
            self._logger.exception("Failed to count vectors: %s", error)
            return 0

    def get_all_file_paths(self) -> set[str]:
        """Return all unique file paths currently stored in the vector DB."""
        try:
            if self._collection is None:
                return set()
            result = self._collection.get(include=["metadatas"])
            metadatas = result.get("metadatas", [])
            output: set[str] = set()
            for metadata in metadatas:
                if isinstance(metadata, dict):
                    file_path = metadata.get("file_path")
                    if isinstance(file_path, str):
                        output.add(file_path)
                elif isinstance(metadata, list):
                    for nested in metadata:
                        if isinstance(nested, dict):
                            file_path = nested.get("file_path")
                            if isinstance(file_path, str):
                                output.add(file_path)
            return output
        except Exception as error:
            self._logger.exception("Failed to fetch file paths from vector DB: %s", error)
            return set()

    def raw_search(self, embedding: np.ndarray, top_k: int = 10) -> list[dict[str, Any]]:
        """Run a low-level vector query and return flat result dictionaries."""
        try:
            if self._collection is None:
                return []
            results = self._collection.query(
                query_embeddings=[embedding.astype(np.float32).tolist()],
                n_results=top_k,
                include=["metadatas", "distances"],
            )
            ids_nested = results.get("ids", [])
            metadatas_nested = results.get("metadatas", [])
            distances_nested = results.get("distances", [])

            ids_row = ids_nested[0] if ids_nested else []
            metadatas_row = metadatas_nested[0] if metadatas_nested else []
            distances_row = distances_nested[0] if distances_nested else []

            flat_results: list[dict[str, Any]] = []
            for index, doc_id in enumerate(ids_row):
                metadata = metadatas_row[index] if index < len(metadatas_row) else {}
                distance_value = distances_row[index] if index < len(distances_row) else 1.0
                distance = float(distance_value)
                score = 1.0 - distance

                file_path = ""
                page_number = 0
                filename = ""
                modified_at = 0.0
                file_type = ""
                embedding_type = ""
                if isinstance(metadata, dict):
                    file_path = str(metadata.get("file_path", ""))
                    page_number = int(metadata.get("page_number", 0))
                    filename = str(metadata.get("filename", ""))
                    modified_at = float(metadata.get("modified_at", 0.0))
                    file_type = str(metadata.get("file_type", ""))
                    embedding_type = str(metadata.get("embedding_type", ""))

                flat_results.append(
                    {
                        "doc_id": str(doc_id),
                        "file_path": file_path,
                        "page_number": page_number,
                        "filename": filename,
                        "modified_at": modified_at,
                        "file_type": file_type,
                        "embedding_type": embedding_type,
                        "distance": distance,
                        "score": score,
                    }
                )
            return flat_results
        except Exception as error:
            self._logger.exception("Raw vector search failed: %s", error)
            return []

    def _resolve_db_path(self, db_path: Path | None) -> Path:
        """Resolve db path from argument or config, with safe default fallback."""
        if db_path is not None:
            return db_path.expanduser()
        try:
            config = load_config(Path("config.yaml"))
            return config.db_path.expanduser()
        except Exception:
            return Path("~/.recalllocal/db").expanduser()


class SearchEngine:
    """Runs visual/text retrieval and fuses scores into ranked search results."""

    def __init__(
        self,
        store: VectorStore | None = None,
        visual_weight: float = 0.75,
        text_weight: float = 0.25,
    ) -> None:
        """Initialize search engine with a vector store and fusion weights."""
        assert abs((visual_weight + text_weight) - 1.0) < 1e-6
        self._store = store or vector_store
        self._visual_weight = visual_weight
        self._text_weight = text_weight
        self._logger = logging.getLogger("recalllocal.search_engine")

    def _embed_text_with_clip(self, text: str) -> np.ndarray | None:
        try:
            import torch
            import open_clip
            model, _, _ = open_clip.create_model_and_transforms(
                "ViT-B-32", pretrained="openai"
            )
            model.eval()
            tokenizer = open_clip.get_tokenizer("ViT-B-32")
            tokens = tokenizer([text])
            with torch.no_grad():
                text_emb = model.encode_text(tokens)
            arr = text_emb.detach().cpu().numpy()[0]
            norm = float(np.linalg.norm(arr))
            if norm > 0:
                arr = arr / norm
            return arr.astype(np.float32)
        except Exception as e:
            import logging
            logging.getLogger("recalllocal.retriever").exception(
                "CLIP text embed failed: %s", e
            )
            return None

    def search(
        self,
        query_text: str = "",
        query_image: PIL.Image.Image | None = None,
        top_k: int = 5,
    ) -> list[SearchResult]:
        """Search with image/text queries, fuse scores, and return ranked results."""
        try:
            cleaned_text = query_text.strip()
            if not cleaned_text and query_image is None:
                return []

            visual_results: list[dict[str, Any]] = []
            text_results: list[dict[str, Any]] = []

            if query_image is not None:
                visual_embedding = image_embedder.embed_query_image(query_image)
                visual_results = self._store.raw_search(visual_embedding, top_k=top_k * 2)

            if cleaned_text:
                text_embedding = self._embed_text_with_clip(cleaned_text)
                if text_embedding is None:
                    text_embedding = text_embedder.embed_text(cleaned_text)
                text_results = self._store.raw_search(text_embedding, top_k=top_k * 2)

            fused: dict[str, dict[str, Any]] = {}
            self._accumulate_scores(
                bucket=fused,
                results=visual_results,
                key="visual_score",
            )
            self._accumulate_scores(
                bucket=fused,
                results=text_results,
                key="text_score",
            )

            for item in fused.values():
                visual_score = float(item.get("visual_score", 0.0))
                text_score = float(item.get("text_score", 0.0))
                if query_image is not None and cleaned_text:
                    item["fused_score"] = (self._visual_weight * visual_score) + (self._text_weight * text_score)
                elif query_image is not None:
                    item["fused_score"] = visual_score
                else:
                    item["fused_score"] = text_score

            ranked = sorted(
                fused.values(),
                key=lambda value: float(value.get("fused_score", 0.0)),
                reverse=True,
            )[:top_k]

            output: list[SearchResult] = []
            for row in ranked:
                file_path = Path(str(row.get("file_path", "")))
                page_number = int(row.get("page_number", 0))
                filename = str(row.get("filename", file_path.name))
                thumbnail = generate_thumbnail(file_path=file_path, page_number=page_number)
                if query_image is not None and cleaned_text:
                    reason = f"Page {page_number} of {filename} - image + text match"
                elif query_image is not None:
                    reason = f"Page {page_number} of {filename} - visual match"
                else:
                    reason = f"Page {page_number} of {filename} - text match"

                output.append(
                    SearchResult(
                        file_path=file_path,
                        page_number=page_number,
                        filename=filename,
                        score=float(row.get("fused_score", 0.0)),
                        thumbnail=thumbnail,
                        reason=reason,
                        embedding_type=str(row.get("embedding_type", "")),
                        file_type=str(row.get("file_type", "")),
                    )
                )
            return output
        except Exception as error:
            self._logger.exception("Search failed: %s", error)
            return []

    def _accumulate_scores(
        self,
        bucket: dict[str, dict[str, Any]],
        results: list[dict[str, Any]],
        key: str,
    ) -> None:
        """Accumulate scores by document id into a shared fusion bucket."""
        for row in results:
            doc_id = str(row.get("doc_id", ""))
            if not doc_id:
                continue
            existing = bucket.get(doc_id)
            if existing is None:
                bucket[doc_id] = {
                    "doc_id": doc_id,
                    "file_path": str(row.get("file_path", "")),
                    "page_number": int(row.get("page_number", 0)),
                    "filename": str(row.get("filename", "")),
                    "modified_at": float(row.get("modified_at", 0.0)),
                    "file_type": str(row.get("file_type", "")),
                    "embedding_type": str(row.get("embedding_type", "")),
                    "visual_score": 0.0,
                    "text_score": 0.0,
                }
            bucket[doc_id][key] = float(row.get("score", 0.0))


def open_file(file_path: Path) -> None:
    """Open a file with the operating system's default application."""
    logger = logging.getLogger("recalllocal.search_engine")
    try:
        logger.info("Opening file: %s", file_path)
        if sys.platform == "win32":
            os.startfile(str(file_path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(file_path)])
        else:
            subprocess.Popen(["xdg-open", str(file_path)])
    except Exception as error:
        logger.exception("Failed to open file %s: %s", file_path, error)


def reveal_in_explorer(file_path: Path) -> None:
    """Reveal a file in the system file explorer."""
    logger = logging.getLogger("recalllocal.search_engine")
    try:
        logger.info("Revealing file in explorer: %s", file_path)
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(file_path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(file_path)])
        else:
            subprocess.Popen(["xdg-open", str(file_path.parent)])
    except Exception as error:
        logger.exception("Failed to reveal file %s: %s", file_path, error)


vector_store = VectorStore()
search_engine = SearchEngine()

