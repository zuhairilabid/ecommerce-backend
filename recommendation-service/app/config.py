"""Sidecar settings, loaded from environment variables / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    model_id: str = field(
        default_factory=lambda: os.getenv(
            "EMBEDDING_MODEL",
            "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        )
    )
    # auto/local/onnx -> quantized ONNX on CPU (default)
    # hf              -> Hugging Face Inference API (needs HF_TOKEN)
    # hash            -> offline keyword-only fallback (tests / demos)
    backend: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_BACKEND", "auto").strip().lower()
    )
    hf_token: str | None = field(
        default_factory=lambda: (
            os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACEHUB_API_TOKEN") or ""
        ).strip()
        or None
    )
    hf_endpoint: str = field(
        default_factory=lambda: os.getenv(
            "HF_ENDPOINT", "https://router.huggingface.co/hf-inference/models"
        ).rstrip("/")
    )
    model_dir: Path = field(
        default_factory=lambda: BASE_DIR / os.getenv("MODEL_DIR", "models")
    )
    onnx_file: str = field(
        default_factory=lambda: os.getenv("ONNX_MODEL_FILE", "model_quint8_avx2.onnx")
    )
    batch_size: int = field(
        default_factory=lambda: int(os.getenv("EMBED_BATCH_SIZE", "32"))
    )
    timeout_seconds: float = field(
        default_factory=lambda: float(os.getenv("EMBED_TIMEOUT_SECONDS", "60"))
    )
    cache_dir: Path = field(
        default_factory=lambda: BASE_DIR / os.getenv("CACHE_DIR", "cache")
    )
    # Weight of semantic similarity in hybrid ranking (rest goes to keyword overlap).
    semantic_weight: float = field(
        default_factory=lambda: float(os.getenv("SEMANTIC_WEIGHT", "0.75"))
    )
    allow_fallback: bool = field(
        default_factory=lambda: _env_bool("ALLOW_FALLBACK", True)
    )
    session_ttl_hours: float = field(
        default_factory=lambda: float(os.getenv("SESSION_TTL_HOURS", "24"))
    )
    recency_half_life_minutes: float = field(
        default_factory=lambda: float(os.getenv("RECENCY_HALF_LIFE_MINUTES", "30"))
    )
    session_max_events: int = field(
        default_factory=lambda: int(os.getenv("SESSION_MAX_EVENTS", "100"))
    )
    # Optional shared secret. When set, every protected route requires
    # `X-Sidecar-Token` to match. Keep the service bound to localhost.
    sidecar_token: str | None = field(
        default_factory=lambda: (os.getenv("SIDECAR_TOKEN") or "").strip() or None
    )


settings = Settings()
