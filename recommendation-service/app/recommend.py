"""Search and recommendation logic on top of the embedding matrix."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from .catalog import Book, Catalog, tokenize
from .embeddings import embed_with_cache, l2_normalize


@dataclass
class Hit:
    book: Book
    score: float
    semantic: float
    lexical: float
    reason: str
    matched_in: list[str] = field(default_factory=list)
    matched_terms: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "book_id": self.book.id,
            "score": round(self.score, 4),
            "semantic": round(self.semantic, 4),
            "lexical": round(self.lexical, 4),
            "reason": self.reason,
            "matched_in": self.matched_in,
            "matched_terms": self.matched_terms,
        }


def _hit(
    book: Book,
    score: float,
    semantic: float,
    lexical: float,
    reason: str,
    *,
    matched_in: list[str] | None = None,
    matched_terms: list[str] | None = None,
) -> Hit:
    return Hit(
        book=book,
        score=float(score),
        semantic=float(semantic),
        lexical=float(lexical),
        reason=reason,
        matched_in=list(matched_in or []),
        matched_terms=list(matched_terms or []),
    )


def popular(catalog: Catalog, indices: np.ndarray, limit: int) -> list[Hit]:
    """Cold-start ranking: most purchased books first, then newest rows."""
    ordered = sorted(
        indices.tolist(),
        key=lambda i: (catalog.books[i].popularity, catalog.books[i].year, -i),
        reverse=True,
    )[:limit]
    return [
        _hit(
            catalog.books[i],
            catalog.books[i].popularity,
            0.0,
            0.0,
            "Populer di kalangan pembaca",
        )
        for i in ordered
    ]


async def search(
    catalog: Catalog,
    embedder,
    query: str,
    *,
    language: str | None = None,
    genre: str | None = None,
    min_rating: float = 0.0,
    limit: int = 12,
    hybrid: bool = True,
    semantic_weight: float = 0.75,
) -> list[Hit]:
    query = (query or "").strip()
    candidates = catalog.filter_indices(language=language, genre=genre, min_rating=min_rating)
    if candidates.size == 0:
        return []
    if not query:
        return popular(catalog, candidates, limit)

    query_vector = (await embedder.embed([query]))[0]
    semantic_scores = catalog.matrix @ query_vector
    query_tokens = tokenize(query)

    weight = min(max(semantic_weight, 0.0), 1.0)
    hits: list[Hit] = []
    for position in candidates.tolist():
        semantic = float(semantic_scores[position])
        lexical = catalog.lexical.score(query_tokens, position) if hybrid else 0.0
        score = weight * semantic + (1.0 - weight) * lexical if hybrid else semantic
        matched_in, matched_terms = catalog.lexical.match_details(query_tokens, position)
        hits.append(
            _hit(
                catalog.books[position],
                score,
                semantic,
                lexical,
                _explain(semantic, lexical),
                matched_in=matched_in,
                matched_terms=matched_terms,
            )
        )

    hits.sort(key=lambda h: (h.score, h.semantic), reverse=True)
    return hits[: max(1, limit)]


def _explain(semantic: float, lexical: float) -> str:
    if semantic >= 0.62 and lexical > 0.2:
        return "Strong semantic and keyword match"
    if semantic >= 0.55:
        return "Semantically close to your query"
    if lexical > 0.25:
        return "Matches the words in your query"
    return "Loose thematic match"


def similar_books(
    catalog: Catalog,
    book_id: str,
    *,
    limit: int = 6,
    language: str | None = None,
    genre: str | None = None,
    min_rating: float = 0.0,
) -> list[Hit]:
    vector = catalog.vector(book_id)
    if vector is None:
        return []
    scores = catalog.matrix @ vector
    allowed = set(catalog.filter_indices(language=language, genre=genre, min_rating=min_rating).tolist())
    allowed.discard(catalog.index[book_id])

    ordered = sorted(allowed, key=lambda i: float(scores[i]), reverse=True)[: max(1, limit)]
    source = catalog.books[catalog.index[book_id]]
    return [
        _hit(
            catalog.books[i],
            float(scores[i]),
            float(scores[i]),
            0.0,
            f"Mirip dengan {source.title}",
        )
        for i in ordered
    ]


async def recommend(
    catalog: Catalog,
    embedder,
    *,
    liked: Sequence[str] = (),
    disliked: Sequence[str] = (),
    language: str | None = None,
    genre: str | None = None,
    min_rating: float = 0.0,
    limit: int = 8,
    diversify: bool = True,
    diversity: float = 0.25,
) -> list[Hit]:
    liked_indices = [catalog.index[i] for i in liked if i in catalog.index]
    disliked_indices = [catalog.index[i] for i in disliked if i in catalog.index]
    candidates = catalog.filter_indices(language=language, genre=genre, min_rating=min_rating)

    if candidates.size == 0:
        return []
    if not liked_indices:
        return popular(catalog, candidates, limit)

    profile = catalog.matrix[liked_indices].mean(axis=0)
    if disliked_indices:
        profile = profile - 0.5 * catalog.matrix[disliked_indices].mean(axis=0)
    profile = l2_normalize(profile)[0]

    scores = catalog.matrix @ profile
    blocked = set(liked_indices) | set(disliked_indices)
    candidate_list = [i for i in candidates.tolist() if i not in blocked]
    if not candidate_list:
        return []

    limit = max(1, limit)
    if diversify:
        ordered = _mmr(catalog.matrix, scores, candidate_list, limit, diversity)
    else:
        ordered = sorted(candidate_list, key=lambda i: float(scores[i]), reverse=True)[:limit]

    liked_matrix = catalog.matrix[liked_indices]
    hits: list[Hit] = []
    for position in ordered:
        affinity = float(scores[position])
        nearest = int(np.argmax(liked_matrix @ catalog.matrix[position]))
        source = catalog.books[liked_indices[nearest]]
        hits.append(
            _hit(
                catalog.books[position],
                affinity,
                affinity,
                0.0,
                f"Karena Anda menyimpan {source.title}",
            )
        )
    return hits


def _mmr(
    matrix: np.ndarray,
    relevance: np.ndarray,
    candidates: Sequence[int],
    k: int,
    diversity: float,
) -> list[int]:
    """Maximal Marginal Relevance: trade a little relevance for variety."""
    selected: list[int] = []
    remaining = list(candidates)
    relevance_weight = 1.0 - diversity

    while remaining and len(selected) < k:
        best_index = -1
        best_value = float("-inf")
        for position in remaining:
            redundancy = 0.0
            if selected:
                redundancy = max(float(matrix[position] @ matrix[s]) for s in selected)
            value = relevance_weight * float(relevance[position]) - diversity * redundancy
            if value > best_value:
                best_value = value
                best_index = position
        selected.append(best_index)
        remaining.remove(best_index)
    return selected


# --------------------------------------------------------------------------- #
# Session recommendations (recent searches + interacted books)
# --------------------------------------------------------------------------- #
# E-commerce signals. A search contributes its query embedding; a book event
# contributes that book's vector. Dislikes are negative and never explained.
EVENT_WEIGHTS = {
    "search": 0.75,
    "view": 1.0,
    "cart": 1.3,
    "like": 1.6,
    "dislike": -1.4,
}


@dataclass
class _Signal:
    vector: np.ndarray
    weight: float
    event_type: str
    label: str


def _decay(timestamp: float, now: float, half_life_seconds: float) -> float:
    if half_life_seconds <= 0:
        return 1.0
    age = max(0.0, now - timestamp)
    return 0.5 ** (age / half_life_seconds)


def _popular_excluding(
    catalog: Catalog,
    indices: np.ndarray,
    excluded: set[str],
    limit: int,
) -> list[Hit]:
    available = [i for i in indices.tolist() if catalog.books[i].id not in excluded]
    if not available:
        return []
    return popular(catalog, np.asarray(available, dtype=np.int64), limit)


async def recommend_from_session(
    catalog: Catalog,
    embedder,
    cache,
    events: Sequence,
    *,
    now: float | None = None,
    half_life_seconds: float = 1800.0,
    language: str | None = None,
    genre: str | None = None,
    min_rating: float = 0.0,
    limit: int = 8,
    diversify: bool = True,
    diversity: float = 0.25,
) -> list[Hit]:
    """Build a recency-weighted profile from search and book events.

    Search text is embedded with the same model used for books (title +
    description), so a query and a book live in one vector space. Viewed,
    saved, carted and disliked books contribute that book's vector with a
    signed weight. Everything the user already touched is excluded.
    """
    candidates = catalog.filter_indices(language=language, genre=genre, min_rating=min_rating)
    if candidates.size == 0:
        return []

    now = time.time() if now is None else now
    interacted = {event.book_id for event in events if event.book_id}

    search_events = [
        event for event in events if event.type == "search" and event.query
    ]
    book_events = [
        event
        for event in events
        if event.type != "search" and event.book_id in catalog.index
    ]

    search_vectors: list[np.ndarray] = []
    if search_events:
        search_vectors = list(
            await embed_with_cache(embedder, cache, [event.query for event in search_events])
        )

    signals: list[_Signal] = []
    for event, vector in zip(search_events, search_vectors):
        weight = EVENT_WEIGHTS["search"] * _decay(event.timestamp, now, half_life_seconds)
        signals.append(_Signal(vector=vector, weight=weight, event_type="search", label=event.query))
    for event in book_events:
        book = catalog.book(event.book_id)
        vector = catalog.vector(event.book_id)
        if book is None or vector is None:
            continue
        weight = EVENT_WEIGHTS.get(event.type, 0.0) * _decay(event.timestamp, now, half_life_seconds)
        signals.append(_Signal(vector=vector, weight=weight, event_type=event.type, label=book.title))

    positive = [signal for signal in signals if signal.weight > 0]
    available = [i for i in candidates.tolist() if catalog.books[i].id not in interacted]
    if not positive or not available:
        return _popular_excluding(catalog, candidates, interacted, limit)

    profile = np.zeros(catalog.dim, dtype=np.float32)
    for signal in signals:
        profile += signal.weight * signal.vector
    norm = float(np.linalg.norm(profile))
    if norm < 1e-6:
        return _popular_excluding(catalog, candidates, interacted, limit)
    profile /= norm

    scores = catalog.matrix @ profile
    limit = max(1, limit)
    if diversify:
        ordered = _mmr(catalog.matrix, scores, available, limit, diversity)
    else:
        ordered = sorted(available, key=lambda i: float(scores[i]), reverse=True)[:limit]

    hits: list[Hit] = []
    for position in ordered:
        book_vector = catalog.matrix[position]
        best = max(positive, key=lambda s: float(book_vector @ s.vector) * s.weight)
        if best.event_type == "search":
            reason = f'Karena Anda mencari "{best.label}"'
        elif best.event_type == "like":
            reason = f"Karena Anda menyimpan {best.label}"
        elif best.event_type == "cart":
            reason = f"Karena Anda menambahkan {best.label} ke keranjang"
        else:
            reason = f"Karena Anda melihat {best.label}"
        hits.append(
            _hit(
                catalog.books[position],
                float(scores[position]),
                float(scores[position]),
                0.0,
                reason,
            )
        )
    return hits
