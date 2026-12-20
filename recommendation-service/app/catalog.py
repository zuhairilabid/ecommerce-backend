"""Catalogue model, document text, lexical index, and the vector matrix.

The sidecar receives published books from the LPPM backend (`judul`, `deskripsi`,
`penulis`, `daftarPenulis`, `kategori`, `kataKunci`, ...) and maps them onto the
same `Book` shape the prototype used. Nothing here talks to Postgres directly.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import numpy as np

from .embeddings import EmbeddingCache, l2_normalize

log = logging.getLogger(__name__)

TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)

# Tiny stopword list; enough to keep short keyword queries meaningful.
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "de", "di", "dan", "dari",
    "dengan", "dalam", "el", "en", "for", "from", "in", "is", "it", "ke", "la",
    "las", "le", "les", "of", "on", "atau", "or", "pada", "that", "the", "to",
    "un", "una", "und", "untuk", "was", "with", "yang", "y",
}


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if len(t) > 1 and t not in STOPWORDS]


@dataclass(frozen=True)
class Book:
    id: str
    title: str
    author: str
    year: int
    language: str
    language_name: str
    genres: list[str]
    rating: float
    pages: int
    description: str
    tags: list[str] = field(default_factory=list)
    title_translit: str | None = None
    isbn: str | None = None
    price: int = 0
    popularity: float = 0.0
    cover_url: str | None = None
    slug: str | None = None

    @classmethod
    def from_dict(cls, raw: dict) -> "Book":
        """Prototype/demo shape (used by tests and the bundled sample catalogue)."""
        return cls(
            id=str(raw["id"]),
            title=str(raw["title"]),
            author=str(raw["author"]),
            year=int(raw.get("year") or 0),
            language=str(raw.get("language") or "id"),
            language_name=str(raw.get("language_name", raw.get("language", "id"))),
            genres=[str(g) for g in raw.get("genres", [])],
            rating=float(raw.get("rating", 0.0)),
            pages=int(raw.get("pages", 0)),
            description=str(raw.get("description", "")),
            tags=[str(t) for t in raw.get("tags", [])],
            title_translit=raw.get("title_translit"),
            isbn=raw.get("isbn"),
            price=int(raw.get("price", 0)),
            popularity=float(raw.get("popularity", 0.0)),
            cover_url=raw.get("cover_url"),
            slug=raw.get("slug"),
        )

    @classmethod
    def from_lppm(cls, raw: dict) -> "Book":
        """Map a book row from the LPPM backend onto the embedding model."""
        title = str(raw.get("judul") or "").strip() or "Tanpa judul"
        authors = [
            str(name).strip()
            for name in (raw.get("daftarPenulis") or [])
            if str(name).strip()
        ]
        penulis = str(raw.get("penulis") or "").strip()
        author = ", ".join(authors) if authors else penulis
        kategori = str(raw.get("kategori") or "").strip()
        tags = [
            str(tag).strip()
            for tag in (raw.get("kataKunci") or [])
            if str(tag).strip()
        ]
        description = str(raw.get("deskripsi") or "").strip()
        if not description:
            # Keep an embeddable signal for books published without a synopsis.
            description = " ".join(part for part in [title, kategori, " ".join(tags)] if part)

        year_raw = str(raw.get("tahunTerbit") or "").strip()
        year = int(year_raw[:4]) if year_raw[:4].isdigit() else 0
        try:
            price = int(raw.get("harga") or 0)
        except (TypeError, ValueError):
            price = 0
        try:
            popularity = float(raw.get("popularity") or 0)
        except (TypeError, ValueError):
            popularity = 0.0

        return cls(
            id=str(raw["id"]),
            title=title,
            author=author,
            year=year,
            language="id",
            language_name="Bahasa Indonesia",
            genres=[kategori] if kategori else [],
            rating=0.0,
            pages=0,
            description=description,
            tags=tags,
            isbn=str(raw["isbn"]).strip() if raw.get("isbn") else None,
            price=price,
            popularity=popularity,
            cover_url=raw.get("coverUrl"),
            slug=raw.get("slug"),
        )

    def document_text(self) -> str:
        """Text that gets embedded.

        Title, category, and keywords come first so the model's 128-token limit
        keeps the most identifying text. The synopsis is written in the book's
        native language (usually Indonesian); the multilingual model lets an
        English query match it.
        """
        parts = [self.title]
        if self.title_translit:
            parts.append(self.title_translit)
        if self.genres:
            parts.append(", ".join(self.genres))
        if self.tags:
            parts.append(", ".join(self.tags))
        if self.author:
            parts.append(f"oleh {self.author}")
        if self.description:
            parts.append(self.description)
        return " | ".join(parts)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "title_translit": self.title_translit,
            "author": self.author,
            "year": self.year,
            "language": self.language,
            "language_name": self.language_name,
            "genres": self.genres,
            "rating": self.rating,
            "pages": self.pages,
            "description": self.description,
            "tags": self.tags,
            "isbn": self.isbn,
            "price": self.price,
            "popularity": self.popularity,
            "cover_url": self.cover_url,
            "slug": self.slug,
        }


class LexicalIndex:
    """Cheap keyword-overlap scorer, used to complement semantic similarity."""

    FIELD_WEIGHTS = {
        "title": 3.0,
        "translit": 3.0,
        "author": 2.5,
        "genres": 2.0,
        "tags": 1.5,
        "description": 1.0,
    }

    def __init__(self, books: Sequence[Book]) -> None:
        self.books = list(books)
        self._weights: list[dict[str, float]] = [self._build(book) for book in books]

    def _build(self, book: Book) -> dict[str, float]:
        weights: dict[str, float] = {}

        def add(text: str, weight: float) -> None:
            for token in tokenize(text):
                if weight > weights.get(token, 0.0):
                    weights[token] = weight

        add(book.title, self.FIELD_WEIGHTS["title"])
        if book.title_translit:
            add(book.title_translit, self.FIELD_WEIGHTS["translit"])
        add(book.author, self.FIELD_WEIGHTS["author"])
        add(" ".join(book.genres), self.FIELD_WEIGHTS["genres"])
        add(" ".join(book.tags), self.FIELD_WEIGHTS["tags"])
        add(book.description, self.FIELD_WEIGHTS["description"])
        return weights

    def score(self, query_tokens: Sequence[str], index: int) -> float:
        if not query_tokens:
            return 0.0
        weights = self._weights[index]
        total = 0.0
        for token in query_tokens:
            best = weights.get(token, 0.0)
            if best == 0.0 and len(token) >= 4:
                # Light prefix matching: "detectiv" still finds "detective".
                for candidate, weight in weights.items():
                    if candidate.startswith(token) and weight > best:
                        best = weight
            total += best
        return min(total / (self.FIELD_WEIGHTS["title"] * len(query_tokens)), 1.0)

    def match_details(self, query_tokens: Sequence[str], index: int) -> tuple[list[str], list[str]]:
        """Return (matched_in, matched_terms) for UI highlighting.

        `matched_in` uses the LPPM frontend vocabulary: `judul` and `deskripsi`.
        """
        book = self.books[index]
        fields = {
            "judul": set(tokenize(book.title)),
            "deskripsi": set(tokenize(book.description)),
            "tags": set(tokenize(" ".join(book.tags))),
            "genres": set(tokenize(" ".join(book.genres))),
            "author": set(tokenize(book.author)),
        }
        matched_terms: list[str] = []
        in_title = False
        in_desc = False
        for token in query_tokens:
            found_field: str | None = None
            for name, tokens in fields.items():
                if token in tokens:
                    found_field = name
                    break
            if found_field is None and len(token) >= 4:
                for name, tokens in fields.items():
                    if any(candidate.startswith(token) for candidate in tokens):
                        found_field = name
                        break
            if found_field is None:
                continue
            matched_terms.append(token)
            if found_field == "judul":
                in_title = True
            elif found_field == "deskripsi":
                in_desc = True

        matched_in: list[str] = []
        if in_title:
            matched_in.append("judul")
        if in_desc:
            matched_in.append("deskripsi")
        return matched_in, matched_terms


@dataclass
class Catalog:
    books: list[Book]
    matrix: np.ndarray  # (n_books, dim), L2-normalised
    lexical: LexicalIndex
    index: dict[str, int]

    @property
    def dim(self) -> int:
        return int(self.matrix.shape[1]) if self.matrix.size else 0

    def book(self, book_id: str) -> Book | None:
        position = self.index.get(book_id)
        return None if position is None else self.books[position]

    def vector(self, book_id: str) -> np.ndarray | None:
        position = self.index.get(book_id)
        return None if position is None else self.matrix[position]

    def filter_indices(
        self,
        language: str | None = None,
        genre: str | None = None,
        min_rating: float = 0.0,
    ) -> np.ndarray:
        language = (language or "").strip().lower() or None
        genre = (genre or "").strip().lower() or None
        keep: list[int] = []
        for i, book in enumerate(self.books):
            if language and book.language.lower() != language:
                continue
            if genre and genre not in {g.lower() for g in book.genres}:
                continue
            if book.rating < min_rating:
                continue
            keep.append(i)
        return np.asarray(keep, dtype=np.int64)

    def facets(self) -> dict:
        languages: dict[str, dict] = {}
        genres: dict[str, int] = {}
        for book in self.books:
            entry = languages.setdefault(
                book.language,
                {"code": book.language, "name": book.language_name, "count": 0},
            )
            entry["count"] += 1
            for genre in book.genres:
                genres[genre] = genres.get(genre, 0) + 1
        return {
            "languages": sorted(languages.values(), key=lambda x: (-x["count"], x["name"])),
            "genres": [
                {"name": name, "count": count}
                for name, count in sorted(genres.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
        }


def empty_catalog(dim: int) -> Catalog:
    return Catalog(
        books=[],
        matrix=np.zeros((0, dim), dtype=np.float32),
        lexical=LexicalIndex([]),
        index={},
    )


def load_books(path: Path) -> list[Book]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    books = [Book.from_dict(item) for item in raw]

    seen: set[str] = set()
    for book in books:
        if book.id in seen:
            raise ValueError(f"Duplicate book id: {book.id}")
        seen.add(book.id)
        if not book.description:
            raise ValueError(f"Book '{book.id}' has no description")
    log.info("Loaded %d books from %s", len(books), path)
    return books


def books_from_lppm(raw_books: Sequence[dict]) -> list[Book]:
    books: list[Book] = []
    seen: set[str] = set()
    for raw in raw_books:
        if not raw.get("id"):
            raise ValueError("Every synced book needs an id")
        book = Book.from_lppm(raw)
        if book.id in seen:
            raise ValueError(f"Duplicate book id: {book.id}")
        seen.add(book.id)
        books.append(book)
    return books


async def build_catalog(
    books: Sequence[Book],
    embedder,
    cache: EmbeddingCache,
) -> Catalog:
    """Embed any uncached documents, then stack everything into a matrix."""
    if not books:
        return empty_catalog(384)

    vectors: list[np.ndarray | None] = [None] * len(books)
    missing_texts: list[str] = []
    missing_positions: list[int] = []

    for i, book in enumerate(books):
        text = book.document_text()
        cached = cache.get(text)
        if cached is not None:
            vectors[i] = cached
        else:
            missing_texts.append(text)
            missing_positions.append(i)

    if missing_texts:
        log.info(
            "Embedding %d uncached documents via %s",
            len(missing_texts),
            getattr(embedder, "name", "?"),
        )
        fresh = await embedder.embed(missing_texts)
        for position, vector in zip(missing_positions, fresh):
            vectors[position] = vector
            cache.put(books[position].document_text(), vector)
        cache.save()

    if any(v is None for v in vectors):
        raise RuntimeError("Failed to compute embeddings for every book")

    matrix = l2_normalize(np.vstack(vectors))  # type: ignore[arg-type]
    return Catalog(
        books=list(books),
        matrix=matrix,
        lexical=LexicalIndex(books),
        index={book.id: i for i, book in enumerate(books)},
    )
