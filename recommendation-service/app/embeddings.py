"""Embedding backends and a small on-disk vector cache.

The default path runs `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`
locally from its quantized ONNX export (384-d, 50+ languages). The Hugging Face
Inference API and a deterministic hashing embedder are available as alternates;
the hash one exists so tests and demos can run without a model or network.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
from pathlib import Path
from typing import Sequence

import httpx
import numpy as np

log = logging.getLogger(__name__)

DIM = 384  # paraphrase-multilingual-MiniLM-L12-v2 output size


def l2_normalize(matrix: np.ndarray) -> np.ndarray:
    """Row-normalise a matrix of vectors so cosine similarity is a dot product."""
    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix[None, :]
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    return (matrix / norms).astype(np.float32)


class EmbeddingError(RuntimeError):
    """Raised when the embedding provider cannot be reached or rejects a request."""


# --------------------------------------------------------------------------- #
# Hugging Face Inference API
# --------------------------------------------------------------------------- #
class HfApiEmbedder:
    """Calls the serverless feature-extraction endpoint of the HF Inference API.

    Optional path: the model is registered on HF under the *sentence-similarity*
    task, so this endpoint is not guaranteed to return pooled vectors. Prefer
    OnnxEmbedder unless you have verified the API against your token.
    """

    name = "hf-inference"

    def __init__(
        self,
        model_id: str,
        token: str,
        endpoint: str,
        batch_size: int = 32,
        timeout: float = 60.0,
        max_retries: int = 5,
    ) -> None:
        self.model_id = model_id
        self._token = token
        self.url = f"{endpoint}/{model_id}"
        self.batch_size = max(1, batch_size)
        self.timeout = timeout
        self.max_retries = max_retries
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    async def embed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, DIM), dtype=np.float32)

        client = await self._get_client()
        batches: list[np.ndarray] = []
        for start in range(0, len(texts), self.batch_size):
            batch = [str(t) for t in texts[start : start + self.batch_size]]
            batches.append(await self._embed_batch(client, batch))
        return l2_normalize(np.vstack(batches))

    async def _embed_batch(self, client: httpx.AsyncClient, batch: list[str]) -> np.ndarray:
        payload: dict = {
            "inputs": batch,
            "options": {"wait_for_model": True},
            "truncate": True,
        }
        headers = {"Authorization": f"Bearer {self._token}"}

        delay = 1.5
        last_error = "unknown error"
        for attempt in range(1, self.max_retries + 1):
            try:
                response = await client.post(self.url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                last_error = f"network error: {exc}"
                log.warning("HF request failed (attempt %d/%d): %s", attempt, self.max_retries, exc)
            else:
                if response.status_code == 200:
                    return self._parse(response.json(), expected=len(batch))

                last_error = f"HTTP {response.status_code}: {response.text[:400]}"
                # The router has occasionally rejected the legacy "options" field.
                if response.status_code == 400 and "options" in payload:
                    log.info("Retrying without the legacy 'options' field")
                    payload.pop("options", None)
                    continue
                if response.status_code in {401, 403}:
                    raise EmbeddingError(
                        "Hugging Face rejected the token. Check that HF_TOKEN is valid "
                        "and has the 'Inference Providers' permission."
                    )
                if response.status_code == 404:
                    raise EmbeddingError(
                        f"Model '{self.model_id}' is not available on the HF Inference API "
                        f"(HTTP 404). Try a different EMBEDDING_MODEL."
                    )
                if response.status_code not in {408, 409, 429, 500, 502, 503, 504}:
                    raise EmbeddingError(last_error)

            if attempt == self.max_retries:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, 20.0)

        raise EmbeddingError(f"Hugging Face inference failed after retries: {last_error}")

    @staticmethod
    def _parse(payload, expected: int) -> np.ndarray:
        """Accept pooled (n, dim) output, a single vector, or token-level output."""
        if isinstance(payload, dict):
            payload = payload.get("embeddings", payload)

        try:
            array = np.asarray(payload, dtype=np.float32)
        except ValueError:
            array = np.asarray(payload, dtype=object).astype(np.float32)

        if array.ndim == 1:
            array = array[None, :]
        elif array.ndim == 3:
            # (batch, tokens, dim) -> mean pooling over tokens
            array = array.mean(axis=1)
        elif array.ndim != 2:
            raise EmbeddingError(f"Unexpected embedding shape: {array.shape}")

        if array.shape[0] != expected:
            # Some providers collapse a single input to one vector; average if so.
            if expected == 1 and array.shape[0] > 1:
                array = array.mean(axis=0, keepdims=True)
            else:
                raise EmbeddingError(
                    f"Expected {expected} vectors, received {array.shape[0]}"
                )
        return array.astype(np.float32)


# --------------------------------------------------------------------------- #
# Offline fallback (development / tests only)
# --------------------------------------------------------------------------- #
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


class HashEmbedder:
    """Deterministic bag-of-words hashing embedder used when no HF token is set.

    It gives the app the right *shape* of vectors so the full pipeline can be
    exercised offline. It captures lexical overlap only -- it does not understand
    paraphrases, and it is not a stand-in for the real model.
    """

    name = "hash-fallback"

    def __init__(self, dim: int = DIM) -> None:
        self.dim = dim

    async def embed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return l2_normalize(np.vstack([self._one(str(t)) for t in texts]))

    async def aclose(self) -> None:
        return None

    def _one(self, text: str) -> np.ndarray:
        vector = np.zeros(self.dim, dtype=np.float32)
        tokens = _TOKEN_RE.findall(text.lower())
        features: list[tuple[str, float]] = [(tok, 1.0) for tok in tokens]
        for tok in tokens:
            padded = f"#{tok}#"
            for i in range(len(padded) - 2):
                features.append((padded[i : i + 3], 0.3))

        for feature, weight in features:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            value = int.from_bytes(digest, "big")
            index = value % self.dim
            sign = 1.0 if (value >> 63) & 1 else -1.0
            vector[index] += sign * weight
        return vector


# --------------------------------------------------------------------------- #
# Local ONNX (same model, no PyTorch)
# --------------------------------------------------------------------------- #
_ORT_DTYPES = {
    "tensor(int64)": np.int64,
    "tensor(int32)": np.int32,
    "tensor(float)": np.float32,
}


class OnnxEmbedder:
    """Runs the quantized ONNX export of the model on CPU with onnxruntime.

    On first use it downloads `model_quint8_avx2.onnx` (~118 MB) and
    `tokenizer.json` from the model repo into MODEL_DIR, then mean-pools the
    token embeddings exactly like sentence-transformers does.
    """

    name = "onnx-local"
    max_length = 128

    def __init__(
        self,
        model_id: str,
        model_dir: Path,
        model_file: str,
        batch_size: int = 32,
    ) -> None:
        self.model_id = model_id
        self.model_dir = Path(model_dir)
        self.model_file = model_file
        self.batch_size = max(1, batch_size)
        self.dim = DIM
        self._session = None
        self._tokenizer = None
        self._lock = threading.Lock()

    # -- setup -------------------------------------------------------------
    def prepare(self) -> None:
        """Download the model files if missing and load the ONNX session."""
        self._ensure_ready()

    def _ensure_ready(self) -> None:
        with self._lock:
            if self._session is not None:
                return

            model_path = self.model_dir / self.model_file
            tokenizer_path = self.model_dir / "tokenizer.json"
            if not model_path.exists():
                self._fetch(f"https://huggingface.co/{self.model_id}/resolve/main/onnx/{self.model_file}", model_path)
            if not tokenizer_path.exists():
                self._fetch(f"https://huggingface.co/{self.model_id}/resolve/main/tokenizer.json", tokenizer_path)

            if model_path.stat().st_size < 1_000_000:
                raise EmbeddingError(
                    f"{model_path} looks too small to be the ONNX model. Delete it and retry."
                )

            try:
                import onnxruntime as ort
                from tokenizers import Tokenizer
            except ImportError as exc:  # pragma: no cover - install error
                raise EmbeddingError(
                    "The local backend needs 'onnxruntime' and 'tokenizers'. "
                    "Run: pip install -r requirements.txt"
                ) from exc

            log.info("Loading ONNX model %s", model_path)
            self._session = ort.InferenceSession(
                str(model_path), providers=["CPUExecutionProvider"]
            )
            tokenizer = Tokenizer.from_file(str(tokenizer_path))
            tokenizer.enable_truncation(max_length=self.max_length)
            tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
            self._tokenizer = tokenizer
            log.info("ONNX model ready (%s)", self.model_file)

    def _fetch(self, url: str, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".part")
        log.info("Downloading %s -> %s (one time)", url, destination)
        next_log = 0
        try:
            with httpx.stream(
                "GET",
                url,
                follow_redirects=True,
                timeout=httpx.Timeout(30.0, read=300.0),
            ) as response:
                response.raise_for_status()
                total = int(response.headers.get("content-length") or 0)
                with partial.open("wb") as handle:
                    written = 0
                    for chunk in response.iter_bytes(1024 * 1024):
                        handle.write(chunk)
                        written += len(chunk)
                        if written >= next_log:
                            suffix = f" / {total / 1e6:.0f} MB" if total else ""
                            log.info("  %.0f MB%s", written / 1e6, suffix)
                            next_log += 25 * 1024 * 1024
        except httpx.HTTPError as exc:
            raise EmbeddingError(f"Could not download {url}: {exc}") from exc
        partial.replace(destination)

    # -- embedding ---------------------------------------------------------
    async def embed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        if self._session is None:
            await asyncio.to_thread(self._ensure_ready)
        return await asyncio.to_thread(self._embed_sync, [str(t) for t in texts])

    def _embed_sync(self, texts: list[str]) -> np.ndarray:
        pieces: list[np.ndarray] = []
        for start in range(0, len(texts), self.batch_size):
            pieces.append(self._embed_batch(texts[start : start + self.batch_size]))
        return l2_normalize(np.vstack(pieces))

    def _embed_batch(self, batch: list[str]) -> np.ndarray:
        encodings = self._tokenizer.encode_batch(batch)
        ids = np.asarray([e.ids for e in encodings], dtype=np.int64)
        mask = np.asarray([e.attention_mask for e in encodings], dtype=np.int64)

        feed: dict[str, np.ndarray] = {}
        for spec in self._session.get_inputs():
            dtype = _ORT_DTYPES.get(spec.type, np.int64)
            if spec.name == "input_ids":
                feed[spec.name] = ids.astype(dtype)
            elif spec.name == "attention_mask":
                feed[spec.name] = mask.astype(dtype)
            elif spec.name == "token_type_ids":
                feed[spec.name] = np.zeros_like(ids).astype(dtype)

        hidden = self._session.run(None, feed)[0]
        if hidden.ndim == 3:
            weights = mask.astype(np.float32)[..., None]
            pooled = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
        else:
            pooled = hidden
        return np.asarray(pooled, dtype=np.float32)

    async def aclose(self) -> None:
        return None


# --------------------------------------------------------------------------- #
# Cache
# --------------------------------------------------------------------------- #
class EmbeddingCache:
    """Maps sha256(model + text) -> vector, persisted as JSON."""

    def __init__(self, path: Path, model_id: str) -> None:
        self.path = Path(path)
        self.model_id = model_id
        self.dim: int | None = None
        self._vectors: dict[str, list[float]] = {}
        self._dirty = False
        self.load()

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model_id}\x00{text}".encode("utf-8")).hexdigest()[:32]

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Ignoring unreadable embedding cache %s: %s", self.path, exc)
            return
        if data.get("model") != self.model_id:
            log.info("Embedding cache belongs to %s; starting fresh", data.get("model"))
            return
        self.dim = data.get("dim")
        self._vectors = data.get("vectors", {})

    def get(self, text: str) -> np.ndarray | None:
        raw = self._vectors.get(self._key(text))
        if raw is None:
            return None
        vector = np.asarray(raw, dtype=np.float32)
        if vector.shape != (self.dim or vector.shape[0],):
            return None
        return vector

    def put(self, text: str, vector: np.ndarray) -> None:
        self._vectors[self._key(text)] = [round(float(x), 6) for x in vector]
        self.dim = int(vector.shape[0])
        self._dirty = True

    def save(self) -> None:
        if not self._dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "model": self.model_id,
            "dim": self.dim,
            "vectors": self._vectors,
        }
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        self._dirty = False


async def embed_with_cache(
    embedder,
    cache: EmbeddingCache | None,
    texts: Sequence[str],
) -> np.ndarray:
    """Embed texts, reusing cached vectors (used for search queries too)."""
    if not texts:
        return np.zeros((0, DIM), dtype=np.float32)

    vectors: list[np.ndarray | None] = [None] * len(texts)
    missing: list[str] = []
    for i, text in enumerate(texts):
        cached = cache.get(text) if cache is not None else None
        if cached is not None:
            vectors[i] = cached
        elif text not in missing:
            missing.append(text)

    if missing:
        fresh = await embedder.embed(missing)
        mapping = {text: vector for text, vector in zip(missing, fresh)}
        for i, text in enumerate(texts):
            if vectors[i] is None:
                vectors[i] = mapping[text]
                if cache is not None:
                    cache.put(text, mapping[text])
        if cache is not None:
            cache.save()

    return l2_normalize(np.vstack(vectors))  # type: ignore[arg-type]


def create_embedder(settings, client: httpx.AsyncClient | None = None):
    """Return (embedder, degraded, message) based on configuration."""
    backend = settings.backend

    if backend in {"auto", "local", "onnx"}:
        return (
            OnnxEmbedder(
                model_id=settings.model_id,
                model_dir=settings.model_dir,
                model_file=settings.onnx_file,
                batch_size=settings.batch_size,
            ),
            False,
            "",
        )

    if backend in {"hf", "hf-inference"}:
        if settings.hf_token:
            return (
                HfApiEmbedder(
                    model_id=settings.model_id,
                    token=settings.hf_token,
                    endpoint=settings.hf_endpoint,
                    batch_size=settings.batch_size,
                    timeout=settings.timeout_seconds,
                ),
                False,
                "",
            )
        if not settings.allow_fallback:
            raise EmbeddingError(
                "HF_TOKEN is not set. Create a free token at "
                "https://huggingface.co/settings/tokens (enable 'Inference Providers') "
                "and put it in .env."
            )
        return (
            HashEmbedder(),
            True,
            "EMBEDDING_BACKEND=hf but HF_TOKEN is not set, so the app is running on "
            "the offline hash fallback. Results are keyword-based, not semantic.",
        )

    if backend in {"hash", "offline", "fallback"}:
        return (
            HashEmbedder(),
            True,
            "Running on the offline hash fallback (EMBEDDING_BACKEND=hash). "
            "Results are keyword-based, not semantic.",
        )

    raise EmbeddingError(f"Unknown EMBEDDING_BACKEND '{settings.backend}'")
