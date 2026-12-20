"""Per-browser session event log used by the recency-based recommender.

Events are cheap: a search query, a book view, a cart add, a like or a dislike.
The store lives in memory and is mirrored to JSON so a service restart doesn't
lose session history. It is intentionally independent of the database: the
LPPM backend owns product data, the sidecar owns ranking and session state.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Sequence

log = logging.getLogger(__name__)

EVENT_TYPES = {"search", "view", "cart", "like", "dislike"}


@dataclass
class Event:
    id: str
    type: str
    timestamp: float
    book_id: str | None = None
    query: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "type": self.type,
            "timestamp": round(self.timestamp, 3),
            "book_id": self.book_id,
            "query": self.query,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "Event | None":
        event_type = str(raw.get("type", ""))
        if event_type not in EVENT_TYPES:
            return None
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex[:10]),
            type=event_type,
            timestamp=float(raw.get("timestamp", time.time())),
            book_id=raw.get("book_id"),
            query=raw.get("query"),
        )


class SessionStore:
    """Bounded event log per session, with TTL, dedupe and JSON persistence."""

    def __init__(
        self,
        path: Path,
        *,
        ttl_seconds: float = 24 * 3600,
        max_events: int = 100,
        max_sessions: int = 500,
        dedupe_window: float = 600.0,
    ) -> None:
        self.path = Path(path)
        self.ttl_seconds = ttl_seconds
        self.max_events = max(10, max_events)
        self.max_sessions = max(10, max_sessions)
        self.dedupe_window = dedupe_window
        self._lock = Lock()
        self._sessions: dict[str, list[Event]] = {}
        self._updated: dict[str, float] = {}
        self._load()

    # -- persistence -------------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Ignoring unreadable session store %s: %s", self.path, exc)
            return

        sessions = raw.get("sessions", raw)
        for session_id, payload in sessions.items():
            events = [
                event
                for event in (Event.from_dict(item) for item in payload.get("events", []))
                if event is not None
            ]
            if events:
                self._sessions[str(session_id)] = events[-self.max_events :]
                self._updated[str(session_id)] = float(payload.get("updated", events[-1].timestamp))

        with self._lock:
            self._prune_locked()
        log.info("Loaded %d stored sessions", len(self._sessions))

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "sessions": {
                session_id: {
                    "updated": round(self._updated.get(session_id, 0.0), 3),
                    "events": [event.to_dict() for event in events],
                }
                for session_id, events in self._sessions.items()
            }
        }
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)

    def _prune_locked(self) -> None:
        cutoff = time.time() - self.ttl_seconds
        for session_id in [sid for sid, updated in self._updated.items() if updated < cutoff]:
            self._sessions.pop(session_id, None)
            self._updated.pop(session_id, None)

        while len(self._sessions) > self.max_sessions:
            oldest = min(self._updated, key=self._updated.get, default=None)
            if oldest is None:
                break
            self._sessions.pop(oldest, None)
            self._updated.pop(oldest, None)

    # -- queries -----------------------------------------------------------
    def events(self, session_id: str) -> list[Event]:
        with self._lock:
            self._prune_locked()
            return list(self._sessions.get(session_id, ()))

    # -- mutations ---------------------------------------------------------
    def add_event(
        self,
        session_id: str,
        event_type: str,
        *,
        book_id: str | None = None,
        query: str | None = None,
    ) -> list[Event]:
        now = time.time()
        with self._lock:
            events = list(self._sessions.get(session_id, ()))

            if event_type == "search" and query:
                query = " ".join(query.split())[:300]
                for event in events:
                    if (
                        event.type == "search"
                        and event.query
                        and event.query.lower() == query.lower()
                        and now - event.timestamp < self.dedupe_window
                    ):
                        event.timestamp = now
                        event.query = query
                        break
                else:
                    events.append(Event(uuid.uuid4().hex[:10], "search", now, query=query))
            else:
                for event in events:
                    if (
                        event.type == event_type
                        and event.book_id == book_id
                        and now - event.timestamp < self.dedupe_window
                    ):
                        event.timestamp = now
                        break
                else:
                    events.append(
                        Event(uuid.uuid4().hex[:10], event_type, now, book_id=book_id)
                    )
                if event_type in {"like", "dislike"}:
                    # A book cannot be both saved and dismissed in the profile.
                    events = [
                        event
                        for event in events
                        if not (
                            event.book_id == book_id
                            and event.type in {"like", "dislike"}
                            and event.type != event_type
                        )
                    ]

            events = events[-self.max_events :]
            self._sessions[session_id] = events
            self._updated[session_id] = now
            self._prune_locked()
            self._save_locked()
            return list(events)

    def remove_event(self, session_id: str, event_id: str) -> list[Event]:
        with self._lock:
            events = [event for event in self._sessions.get(session_id, ()) if event.id != event_id]
            return self._replace_locked(session_id, events)

    def remove_book(self, session_id: str, book_id: str, event_type: str | None = None) -> list[Event]:
        with self._lock:
            events = [
                event
                for event in self._sessions.get(session_id, ())
                if not (
                    event.book_id == book_id
                    and (event_type is None or event.type == event_type)
                )
            ]
            return self._replace_locked(session_id, events)

    def clear(self, session_id: str) -> list[Event]:
        with self._lock:
            self._sessions.pop(session_id, None)
            self._updated.pop(session_id, None)
            self._save_locked()
            return []

    def _replace_locked(self, session_id: str, events: Sequence[Event]) -> list[Event]:
        if events:
            self._sessions[session_id] = list(events)
            self._updated[session_id] = time.time()
        else:
            self._sessions.pop(session_id, None)
            self._updated.pop(session_id, None)
        self._save_locked()
        return list(events)
