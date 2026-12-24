import { env } from "../../core/env";

export interface SidecarBook {
  id: string;
  slug?: string;
  judul: string;
  deskripsi: string;
  penulis: string;
  daftarPenulis: string[];
  kategori: string;
  kataKunci: string[];
  tahunTerbit?: string;
  isbn?: string;
  harga: number;
  coverUrl?: string;
  popularity: number;
}

export interface SidecarHit {
  book_id: string;
  score: number;
  semantic: number;
  lexical: number;
  reason: string;
  matched_in?: string[];
  matched_terms?: string[];
}

export interface SidecarEvent {
  id: string;
  type: string;
  timestamp: number;
  book_id: string | null;
  query: string | null;
}

export interface SidecarSession {
  session_id: string;
  events: SidecarEvent[];
}

export interface SidecarRecommendResponse {
  count: number;
  session_id: string;
  events: number;
  results: SidecarHit[];
}

export interface SidecarStatus {
  ready: boolean;
  books: number;
  dimensions: number;
  backend: string;
  model: string;
  degraded: boolean;
  message: string;
  semantic_weight: number;
  last_sync: number | null;
}

export interface SidecarSyncResult {
  count: number;
  embedded: number;
  cached: number;
  last_sync: number;
}

/** Error raised when the sidecar cannot be reached or returns a non-2xx status. */
export class SidecarError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "SidecarError";
    this.status = status;
  }
}

const REQUEST_TIMEOUT_MS = 8_000;

async function sidecarRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const response = await fetch(`${env.recommendationServiceUrl}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        ...(env.recommendationServiceToken
          ? { "X-Sidecar-Token": env.recommendationServiceToken }
          : {}),
        ...(init.headers ?? {}),
      },
    });

    if (!response.ok) {
      let message = `Layanan rekomendasi mengembalikan status ${response.status}.`;
      try {
        const body = (await response.json()) as { detail?: unknown };
        if (typeof body.detail === "string") message = body.detail;
      } catch {
        // Keep the generic message when the body is not JSON.
      }
      throw new SidecarError(response.status, message);
    }

    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof SidecarError) throw error;
    if (error instanceof Error && error.name === "AbortError") {
      throw new SidecarError(504, "Layanan rekomendasi tidak merespons tepat waktu.");
    }
    throw new SidecarError(503, "Layanan rekomendasi sedang tidak tersedia.");
  } finally {
    clearTimeout(timeout);
  }
}

export function sidecarStatus(): Promise<SidecarStatus> {
  return sidecarRequest<SidecarStatus>("/status");
}

export function sidecarSync(books: SidecarBook[]): Promise<SidecarSyncResult> {
  return sidecarRequest<SidecarSyncResult>("/internal/sync", {
    method: "POST",
    body: JSON.stringify({ books }),
  });
}

export function sidecarSearch(params: {
  q: string;
  limit: number;
  genre?: string | null;
  hybrid?: boolean;
}): Promise<{ count: number; results: SidecarHit[] }> {
  const query = new URLSearchParams({
    q: params.q,
    limit: String(params.limit),
    hybrid: String(params.hybrid ?? true),
  });
  if (params.genre) query.set("genre", params.genre);
  return sidecarRequest(`/search?${query.toString()}`);
}

export function sidecarSimilar(
  bookId: string,
  limit: number,
): Promise<{ count: number; results: SidecarHit[] }> {
  const query = new URLSearchParams({ limit: String(limit) });
  return sidecarRequest(`/similar/${encodeURIComponent(bookId)}?${query.toString()}`);
}

export function sidecarGetSession(sessionId: string): Promise<SidecarSession> {
  return sidecarRequest(`/sessions/${encodeURIComponent(sessionId)}`);
}

export function sidecarAddEvent(
  sessionId: string,
  payload: { type: string; bookId?: string; query?: string },
): Promise<SidecarSession> {
  return sidecarRequest(`/sessions/${encodeURIComponent(sessionId)}/events`, {
    method: "POST",
    body: JSON.stringify({
      type: payload.type,
      book_id: payload.bookId,
      query: payload.query,
    }),
  });
}

export function sidecarRemoveEvent(
  sessionId: string,
  eventId: string,
): Promise<SidecarSession> {
  return sidecarRequest(
    `/sessions/${encodeURIComponent(sessionId)}/events/${encodeURIComponent(eventId)}`,
    { method: "DELETE" },
  );
}

export function sidecarRemoveBookEvents(
  sessionId: string,
  bookId: string,
  type?: string,
): Promise<SidecarSession> {
  const query = new URLSearchParams({ book_id: bookId });
  if (type) query.set("type", type);
  return sidecarRequest(
    `/sessions/${encodeURIComponent(sessionId)}/events?${query.toString()}`,
    { method: "DELETE" },
  );
}

export function sidecarClearSession(sessionId: string): Promise<SidecarSession> {
  return sidecarRequest(`/sessions/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
}

export function sidecarRecommend(
  sessionId: string,
  payload: { limit: number; genre?: string | null; diversify?: boolean },
): Promise<SidecarRecommendResponse> {
  return sidecarRequest(`/sessions/${encodeURIComponent(sessionId)}/recommend`, {
    method: "POST",
    body: JSON.stringify({
      limit: payload.limit,
      genre: payload.genre ?? undefined,
      diversify: payload.diversify ?? true,
    }),
  });
}
