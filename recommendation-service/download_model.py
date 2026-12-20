r"""Pre-download the local ONNX embedding model into MODEL_DIR.

Run from this folder with the sidecar virtual environment:

    .\.venv\Scripts\python.exe download_model.py

Downloads `model_quint8_avx2.onnx` (~118 MB) and `tokenizer.json` into
`models/` (or `MODEL_DIR` from `.env`), then loads the model once to verify it.
Already-downloaded files are reused, so the script is safe to run repeatedly.
"""
from __future__ import annotations

import logging
import sys

from app.config import settings
from app.embeddings import EmbeddingError, OnnxEmbedder


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    embedder = OnnxEmbedder(
        model_id=settings.model_id,
        model_dir=settings.model_dir,
        model_file=settings.onnx_file,
        batch_size=settings.batch_size,
    )
    try:
        embedder.prepare()
    except EmbeddingError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print(
            "You can also copy model_quint8_avx2.onnx and tokenizer.json from "
            "another machine into the folder below and re-run setup.ps1.",
            file=sys.stderr,
        )
        print(f"Model folder: {settings.model_dir}", file=sys.stderr)
        return 1
    print(f"Embedding model ready in {settings.model_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
