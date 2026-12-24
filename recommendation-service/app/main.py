"""FastAPI sidecar for LPPM semantic search and session recommendations.

Internal service only: bind it to 127.0.0.1 (or a private network) and call it
from the Express backend. The LPPM database stays the source of truth; the
backend pushes published books to `/internal/sync` and proxies results back in
the public `/api/v1` envelope.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import numpy as np
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from .catalog import Catalog, books_from_lppm, build_catalog, empty_catalog
from .config import BASE_DIR, settings
from .embeddings import DIM, EmbeddingCache, EmbeddingError, HashEmbedder, create_embedder
from .recommend import Hit, recommend_from_session, search, similar_books
from .sessions import SessionStore

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("lppm-recommendations")

SNAPSHOT_PATH = settings.cache_dir / "catalogue.json"


@dataclass
class SidecarState:
    ready: bool = False
    backend: str = "unknown"
    degraded: bool = False
    message: str = ""
    catalog: Catalog | None = None
    embedder: object | None = None
    cache: EmbeddingCache | None = None
    sessions: SessionStore | None = None
    last_sync: float | None = None
    sync_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


state = SidecarState()

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


def _cache_key(embedder) -> str:
    model = getattr(embedder, "model_id", None) or getattr(embedder, "name", "unknown")
    dim = getattr(embedder, "dim", None)
    return f"{model}@384" if dim else str(model)


def _read_snapshot() -> list[dict]:
    if not SNAPSHOT_PATH.exists():
        return []
    try:
        raw = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Ignoring unreadable catalogue snapshot %s: %s", SNAPSHOT_PATH, exc)
        return []
    return raw if isinstance(raw, list) else []


def _write_snapshot(raw_books: list[dict]) -> None:
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = SNAPSHOT_PATH.with_name(SNAPSHOT_PATH.name + ".tmp")
    temporary.write_text(json.dumps(raw_books, ensure_ascii=False), encoding="utf-8")
    temporary.replace(SNAPSHOT_PATH)


async def _build(raw_books: list[dict]) -> tuple[Catalog, int]:
    """Build a catalog and return (catalog, number_of_uncached_documents)."""
    books = books_from_lppm(raw_books)
    cache = state.cache
    assert cache is not None
    uncached = sum(1 for book in books if cache.get(book.document_text()) is None)
    catalog = await build_catalog(books, state.embedder, cache)
    return catalog, uncached


@asynccontextmanager
async def lifespan(_app: FastAPI):
    state.embedder, state.degraded, state.message = create_embedder(settings)
    state.backend = getattr(state.embedder, "name", "unknown")
    state.cache = EmbeddingCache(
        settings.cache_dir / "embeddings.json",
        _cache_key(state.embedder),
    )

    raw_books = _read_snapshot()
    try:
        state.catalog, _ = await _build(raw_books)
    except Exception as exc:  # noqa: BLE001 - surface backend failure in /status
        log.exception("Embedding backend failed")
        if not settings.allow_fallback:
            raise
        closer = getattr(state.embedder, "aclose", None)
        if closer is not None:
            await closer()
        state.embedder = HashEmbedder()
        state.backend = "hash-fallback"
        state.degraded = True
        state.message = (
            "The local embedding backend failed, so the sidecar fell back to the "
            f"offline hash embedder. Reason: {exc}"
        )
        state.cache = EmbeddingCache(
            settings.cache_dir / "embeddings.json",
            _cache_key(state.embedder),
        )
        state.catalog, _ = await _build(raw_books)

    state.sessions = SessionStore(
        settings.cache_dir / "sessions.json",
        ttl_seconds=settings.session_ttl_hours * 3600,
        max_events=settings.session_max_events,
    )
    state.ready = True
    log.info(
        "Ready: %d books, %d-dim vectors, backend=%s%s",
        len(state.catalog.books),
        state.catalog.dim,
        state.backend,
        " (degraded)" if state.degraded else "",
    )

    try:
        yield
    finally:
        closer = getattr(state.embedder, "aclose", None)
        if closer is not None:
            try:
                await closer()
            except Exception:  # noqa: BLE001
                log.debug("Ignoring error while closing embedder", exc_info=True)


app = FastAPI(
    title="LPPM Recommendations Sidecar",
    description=(
        "Internal semantic search and session recommendation service for LPPM Store. "
        "Powered by paraphrase-multilingual-MiniLM-L12-v2."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


def require_token(x_sidecar_token: str | None = Header(default=None, alias="X-Sidecar-Token")) -> None:
    if settings.sidecar_token and x_sidecar_token != settings.sidecar_token:
        raise HTTPException(status_code=401, detail="Invalid or missing sidecar token")


api = APIRouter(dependencies=[Depends(require_token)])


def require_catalog() -> Catalog:
    if not state.ready or state.catalog is None:
        raise HTTPException(status_code=503, detail=state.message or "The index is still building")
    return state.catalog


def require_sessions() -> SessionStore:
    if state.sessions is None:
        raise HTTPException(status_code=503, detail="The session store is not ready")
    return state.sessions


def check_session_id(session_id: str) -> str:
    if not SESSION_ID_RE.match(session_id):
        raise HTTPException(
            status_code=422,
            detail="session_id must be 6-64 characters: letters, digits, '-' or '_'",
        )
    return session_id


def _payload(hits: list[Hit], **extra) -> dict:
    return {
        "count": len(hits),
        "results": [hit.to_dict() for hit in hits],
        **extra,
    }


# --------------------------------------------------------------------------- #
# Health / status
# --------------------------------------------------------------------------- #
@app.get("/health", include_in_schema=False)
async def health() -> dict:
    return {
        "ready": state.ready,
        "books": len(state.catalog.books) if state.catalog else 0,
    }


@api.get("/status")
async def status() -> dict:
    catalog = state.catalog
    return {
        "ready": state.ready,
        "books": len(catalog.books) if catalog else 0,
        "dimensions": catalog.dim if catalog else 0,
        "backend": state.backend,
        "model": settings.model_id if state.backend != "hash-fallback" else "offline-hash-fallback",
        "degraded": state.degraded,
        "message": state.message,
        "semantic_weight": settings.semantic_weight,
        "last_sync": state.last_sync,
    }


# --------------------------------------------------------------------------- #
# Catalogue sync (called by the Express backend)
# --------------------------------------------------------------------------- #
class SyncRequest(BaseModel):
    books: list[dict] = Field(default_factory=list)


@api.post("/internal/sync")
async def sync_catalogue(payload: SyncRequest) -> dict:
    async with state.sync_lock:
        try:
            catalog, embedded = await _build(payload.books)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except EmbeddingError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        state.catalog = catalog
        state.last_sync = time.time()
        _write_snapshot(payload.books)
        log.info(
            "Catalogue synced: %d books (%d newly embedded)",
            len(catalog.books),
            embedded,
        )
        return {
            "count": len(catalog.books),
            "embedded": embedded,
            "cached": len(catalog.books) - embedded,
            "last_sync": state.last_sync,
        }


# --------------------------------------------------------------------------- #
# Search and similar
# --------------------------------------------------------------------------- #
@api.get("/search")
async def search_books(
    q: str = Query("", max_length=300),
    genre: str | None = None,
    limit: int = Query(12, ge=1, le=50),
    hybrid: bool = True,
) -> dict:
    catalog = require_catalog()
    try:
        hits = await search(
            catalog,
            state.embedder,
            q,
            genre=genre,
            limit=limit,
            hybrid=hybrid,
            semantic_weight=settings.semantic_weight,
        )
    except EmbeddingError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return _payload(hits, query=q, hybrid=hybrid)


@api.get("/similar/{book_id}")
async def book_similar(
    book_id: str,
    genre: str | None = None,
    limit: int = Query(6, ge=1, le=20),
) -> dict:
    catalog = require_catalog()
    if catalog.book(book_id) is None:
        raise HTTPException(status_code=404, detail=f"Unknown book '{book_id}'")
    hits = similar_books(catalog, book_id, limit=limit, genre=genre)
    return _payload(hits)


# --------------------------------------------------------------------------- #
# Session events and recommendations
# --------------------------------------------------------------------------- #
class SessionEventRequest(BaseModel):
    type: str
    book_id: str | None = None
    query: str | None = None


class SessionRecommendRequest(BaseModel):
    genre: str | None = None
    limit: int = Field(8, ge=1, le=20)
    diversify: bool = True


def session_payload(session_id: str, events) -> dict:
    return {
        "session_id": session_id,
        "events": [event.to_dict() for event in events],
    }


@api.get("/sessions/{session_id}")
async def session_detail(session_id: str) -> dict:
    store = require_sessions()
    sid = check_session_id(session_id)
    return session_payload(sid, store.events(sid))


@api.post("/sessions/{session_id}/events")
async def add_session_event(session_id: str, payload: SessionEventRequest) -> dict:
    catalog = require_catalog()
    store = require_sessions()
    sid = check_session_id(session_id)

    if payload.type not in {"search", "view", "cart", "like", "dislike"}:
        raise HTTPException(status_code=422, detail=f"Unknown event type '{payload.type}'")

    if payload.type == "search":
        query = (payload.query or "").strip()
        if not query:
            raise HTTPException(status_code=422, detail="A search event needs a non-empty query")
        events = store.add_event(sid, "search", query=query[:300])
    else:
        if not payload.book_id:
            raise HTTPException(status_code=422, detail=f"A {payload.type} event needs book_id")
        if catalog.book(payload.book_id) is None:
            raise HTTPException(status_code=404, detail=f"Unknown book '{payload.book_id}'")
        events = store.add_event(sid, payload.type, book_id=payload.book_id)

    return session_payload(sid, events)


@api.delete("/sessions/{session_id}/events/{event_id}")
async def delete_session_event(session_id: str, event_id: str) -> dict:
    store = require_sessions()
    sid = check_session_id(session_id)
    return session_payload(sid, store.remove_event(sid, event_id))


@api.delete("/sessions/{session_id}/events")
async def delete_session_book(
    session_id: str,
    book_id: str = Query(..., min_length=1),
    event_type: str | None = Query(None, alias="type"),
) -> dict:
    store = require_sessions()
    sid = check_session_id(session_id)
    if event_type is not None and event_type not in {"search", "view", "cart", "like", "dislike"}:
        raise HTTPException(status_code=422, detail=f"Unknown event type '{event_type}'")
    return session_payload(sid, store.remove_book(sid, book_id, event_type))


@api.delete("/sessions/{session_id}")
async def clear_session(session_id: str) -> dict:
    store = require_sessions()
    sid = check_session_id(session_id)
    return session_payload(sid, store.clear(sid))


@api.post("/sessions/{session_id}/recommend")
async def recommend_session(session_id: str, payload: SessionRecommendRequest) -> dict:
    catalog = require_catalog()
    store = require_sessions()
    sid = check_session_id(session_id)
    events = store.events(sid)

    try:
        hits = await recommend_from_session(
            catalog,
            state.embedder,
            state.cache,
            events,
            half_life_seconds=settings.recency_half_life_minutes * 60,
            genre=payload.genre,
            limit=payload.limit,
            diversify=payload.diversify,
        )
    except EmbeddingError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return _payload(hits, session_id=sid, events=len(events))


app.include_router(api)
