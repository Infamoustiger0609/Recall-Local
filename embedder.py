"""Embedding pipeline for RecallLocal page and text features."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import torch
from PIL import Image

LOGGER = logging.getLogger("recalllocal.embedder")
MODEL_CACHE_DIR = Path("~/.recalllocal/models").expanduser()


def _select_device() -> str:
    """Select the best available torch device in CUDA/MPS/CPU priority order."""
    if torch.cuda.is_available():
        return "cuda"
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _normalize_vector(vector: np.ndarray) -> np.ndarray:
    """Convert to float32 and L2-normalize a vector safely."""
    output = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(output))
    if norm > 0.0:
        output = output / norm
    return output.astype(np.float32, copy=False)


class ImageEmbedder:
    """Embeds images with ColQwen2 via Byaldi, with CLIP fallback."""

    _model: Any = None
    _backend: str | None = None
    _device: str | None = None
    _preprocess: Any = None
    _clip_model_name: str = "ViT-B-32"
    _clip_pretrained_name: str = "openai"

    def __init__(self, quantize: bool = False, cache_dir: Path | None = None) -> None:
        """Initialize a lazy image embedder configuration."""
        self._quantize = quantize
        self._cache_dir = (cache_dir or MODEL_CACHE_DIR).expanduser()
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    @property
    def backend_name(self) -> str:
        """Return the active backend name for image embeddings."""
        self._ensure_loaded()
        return type(self)._backend or "failed"

    def embed_image(self, image: Image.Image) -> np.ndarray:
        """Embed a single image into a normalized float32 vector."""
        return self.embed_images_batch([image])[0]

    def embed_query_image(self, image: Image.Image) -> np.ndarray:
        """Embed a query image into a normalized float32 vector."""
        return self.embed_image(image)

    def embed_images_batch(self, images: list[Image.Image]) -> list[np.ndarray]:
        """Embed a batch of images into normalized float32 vectors."""
        if not images:
            return []
        self._ensure_loaded()
        if self._backend == "colqwen2":
            try:
                return self._embed_images_byaldi(images)
            except Exception as error:
                LOGGER.warning(
                    "ColQwen2 embedding failed (%s). Falling back to CLIP.",
                    error,
                )
                self._load_clip_fallback()
        return self._embed_images_clip(images)

    def _ensure_loaded(self) -> None:
        """Load the model backend lazily and only once per process."""
        if type(self)._model is not None and type(self)._backend is not None:
            return
        type(self)._device = _select_device()
        if self._try_load_byaldi():
            return
        self._load_clip_fallback()

    def _try_load_byaldi(self) -> bool:
        """Attempt to load the Byaldi ColQwen2 model."""
        try:
            byaldi_module = __import__("byaldi", fromlist=["RAGMultiModalModel"])
            rag_model_class = getattr(byaldi_module, "RAGMultiModalModel")
        except Exception as error:
            LOGGER.warning(
                "ColQwen2 unavailable (%s), falling back to CLIP.",
                error,
            )
            return False

        load_kwargs: dict[str, Any] = {"device": type(self)._device}
        if self._quantize:
            if self._bitsandbytes_installed():
                load_kwargs["load_in_4bit"] = True
            else:
                LOGGER.info(
                    "quantize=true requested, but bitsandbytes is not installed. "
                    "Continuing without 4-bit quantization."
                )

        candidate_kwargs: list[dict[str, Any]] = [
            {**load_kwargs, "cache_dir": str(self._cache_dir)},
            dict(load_kwargs),
            {},
        ]
        for kwargs in candidate_kwargs:
            try:
                type(self)._model = rag_model_class.from_pretrained("vidore/colqwen2-v1.0", **kwargs)
                type(self)._backend = "colqwen2"
                return True
            except TypeError:
                continue
            except Exception as error:
                LOGGER.warning(
                    "ColQwen2 load attempt failed (%s). Trying fallback options.",
                    error,
                )
                break
        return False

    def _load_clip_fallback(self) -> None:
        """Load OpenCLIP fallback model and preprocessing pipeline."""
        open_clip = __import__("open_clip")
        clip_model, _, preprocess = open_clip.create_model_and_transforms(
            self._clip_model_name,
            pretrained=self._clip_pretrained_name,
            device=type(self)._device or _select_device(),
        )
        clip_model.eval()
        type(self)._model = clip_model
        type(self)._preprocess = preprocess
        type(self)._backend = "clip"
        LOGGER.warning("ColQwen2 unavailable, using CLIP ViT-B-32 (openai) fallback.")

    def _embed_images_byaldi(self, images: list[Image.Image]) -> list[np.ndarray]:
        """Embed images using Byaldi ColQwen2, normalizing each vector."""
        model = type(self)._model
        outputs: Any
        if hasattr(model, "embed_images"):
            outputs = model.embed_images(images)
        elif hasattr(model, "encode_images"):
            outputs = model.encode_images(images)
        else:
            raise RuntimeError("Byaldi model does not expose image embedding methods.")

        vectors: list[np.ndarray] = []
        for item in self._extract_batch_outputs(outputs, expected=len(images)):
            vectors.append(_normalize_vector(np.asarray(item, dtype=np.float32)))
        return vectors

    def _embed_images_clip(self, images: list[Image.Image]) -> list[np.ndarray]:
        """Embed images using OpenCLIP and normalize each output vector."""
        if type(self)._preprocess is None or type(self)._model is None:
            raise RuntimeError("CLIP fallback is not initialized.")
        tensors = [type(self)._preprocess(image.convert("RGB")) for image in images]
        batch = torch.stack(tensors).to(type(self)._device or _select_device())
        with torch.no_grad():
            embeddings = type(self)._model.encode_image(batch)
        embeddings_np = embeddings.detach().cpu().numpy()
        return [_normalize_vector(row) for row in embeddings_np]

    def _extract_batch_outputs(self, outputs: Any, expected: int) -> list[np.ndarray]:
        """Extract a list of vectors from backend-specific batch output formats."""
        if isinstance(outputs, np.ndarray):
            if outputs.ndim == 1:
                return [outputs]
            return [outputs[index] for index in range(outputs.shape[0])]
        if torch.is_tensor(outputs):
            tensor_np = outputs.detach().cpu().numpy()
            if tensor_np.ndim == 1:
                return [tensor_np]
            return [tensor_np[index] for index in range(tensor_np.shape[0])]
        if isinstance(outputs, list):
            extracted: list[np.ndarray] = []
            for item in outputs:
                if isinstance(item, dict):
                    if "embedding" in item:
                        extracted.append(np.asarray(item["embedding"], dtype=np.float32))
                        continue
                    if "embeddings" in item:
                        extracted.append(np.asarray(item["embeddings"], dtype=np.float32))
                        continue
                extracted.append(np.asarray(item, dtype=np.float32))
            return extracted
        return [np.asarray(outputs, dtype=np.float32) for _ in range(expected)]

    def _bitsandbytes_installed(self) -> bool:
        """Return whether bitsandbytes is importable."""
        try:
            __import__("bitsandbytes")
            return True
        except Exception:
            return False


class TextEmbedder:
    """Embeds text with sentence-transformers using a local cache directory."""

    _model: Any = None
    _device: str | None = None
    _model_name: str = "BAAI/bge-small-en-v1.5"

    def __init__(self, cache_dir: Path | None = None) -> None:
        """Initialize a lazy text embedder configuration."""
        self._cache_dir = (cache_dir or MODEL_CACHE_DIR).expanduser()
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    def embed_text(self, text: str) -> np.ndarray:
        """Embed one text string into a normalized float32 vector."""
        return self.embed_texts_batch([text])[0]

    def embed_texts_batch(self, texts: list[str]) -> list[np.ndarray]:
        """Embed a batch of text strings into normalized float32 vectors."""
        if not texts:
            return []
        self._ensure_loaded()
        try:
            raw_embeddings = self._model.encode(  # type: ignore[union-attr]
                texts,
                convert_to_numpy=True,
                normalize_embeddings=True,
            )
            raw_np = np.asarray(raw_embeddings, dtype=np.float32)
            if raw_np.ndim == 1:
                return [_normalize_vector(raw_np)]
            return [_normalize_vector(raw_np[index]) for index in range(raw_np.shape[0])]
        except Exception as error:
            LOGGER.exception("Failed to embed text batch: %s", error)
            return [np.zeros((1,), dtype=np.float32) for _ in texts]

    def _ensure_loaded(self) -> None:
        """Load sentence-transformers model lazily and cache it for reuse."""
        if type(self)._model is not None:
            return
        type(self)._device = _select_device()
        try:
            sentence_transformers_module = __import__(
                "sentence_transformers",
                fromlist=["SentenceTransformer"],
            )
            model_class = getattr(sentence_transformers_module, "SentenceTransformer")
            type(self)._model = model_class(
                self._model_name,
                device=type(self)._device,
                cache_folder=str(self._cache_dir),
            )
        except Exception as error:
            LOGGER.exception("Failed to load text embedding model: %s", error)
            raise


def embed_page(page_dict: dict[str, Any]) -> dict[str, Any]:
    """Embed one page dict and append embedding metadata without mutating existing keys."""
    try:
        precomputed = page_dict.pop("_batch_embedding", None)
        if isinstance(precomputed, np.ndarray):
            embedding = _normalize_vector(precomputed)
        else:
            image = page_dict["image"]
            if not isinstance(image, Image.Image):
                raise TypeError("page_dict['image'] must be a PIL.Image.Image instance.")
            embedding = image_embedder.embed_image(image)
        page_dict["embedding"] = embedding
        page_dict["embedding_type"] = image_embedder.backend_name
        return page_dict
    except Exception as error:
        LOGGER.exception("Failed to embed page for %s: %s", page_dict.get("file_path"), error)
        page_dict["embedding"] = None
        page_dict["embedding_type"] = "failed"
        return page_dict


def embed_pages_batch(page_dicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Embed a batch of page dicts efficiently and return dicts with embedding fields added."""
    if not page_dicts:
        return []

    try:
        images: list[Image.Image] = []
        for page_dict in page_dicts:
            image = page_dict.get("image")
            if isinstance(image, Image.Image):
                images.append(image)
            else:
                raise TypeError("All page_dict items must include PIL.Image.Image under 'image'.")

        batch_embeddings = image_embedder.embed_images_batch(images)
        for page_dict, embedding in zip(page_dicts, batch_embeddings):
            page_dict["_batch_embedding"] = embedding
    except Exception as error:
        LOGGER.exception("Batch image embedding failed: %s", error)

    return [embed_page(page_dict) for page_dict in page_dicts]


# Lazy singletons — models load on first use, not at import time
_image_embedder_instance: ImageEmbedder | None = None
_text_embedder_instance: TextEmbedder | None = None

def get_image_embedder() -> ImageEmbedder:
    """Return the global ImageEmbedder singleton."""
    global _image_embedder_instance
    if _image_embedder_instance is None:
        _image_embedder_instance = ImageEmbedder()
    return _image_embedder_instance

def get_text_embedder() -> TextEmbedder:
    """Return the global TextEmbedder singleton."""
    global _text_embedder_instance
    if _text_embedder_instance is None:
        _text_embedder_instance = TextEmbedder()
    return _text_embedder_instance

image_embedder = get_image_embedder()
text_embedder = get_text_embedder()
