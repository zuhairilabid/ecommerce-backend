import { and, asc, desc, eq, inArray, ne, sum } from "drizzle-orm";
import type { Request, Response } from "express";

import { env } from "../../core/env";
import { HttpError } from "../../core/http/http-error";
import { db } from "../../db";
import {
  bookAuthors,
  bookKeywords,
  books,
  categories,
  orderItems,
  orders,
  payments,
  type BookRow,
} from "../../db/schema";
import { serializeBooks } from "../catalog/book.serializer";
import { requireBookByIdentifier } from "../catalog/catalog.helpers";
import type { BookSearchQuery } from "../catalog/catalog.schema";
import { searchBooksLexical } from "../catalog/semantic-search.service";
import {
  SidecarError,
  sidecarAddEvent,
  sidecarClearSession,
  sidecarGetSession,
  sidecarRecommend,
  sidecarRemoveBookEvents,
  sidecarRemoveEvent,
  sidecarSearch,
  sidecarSimilar,
  sidecarSync,
  type SidecarBook,
  type SidecarEvent,
  type SidecarHit,
  type SidecarSession,
  type SidecarSyncResult,
} from "./recommendation.client";

export interface RecommendationMeta {
  score: number;
  reason: string;
}

export type RecommendedBook = Awaited<ReturnType<typeof serializeBooks>>[number] & {
  recommendation: RecommendationMeta;
};

export interface SessionEventDto {
  id: string;
  type: string;
  timestamp: number;
  bookId: string | null;
  query: string | null;
}

export interface SessionDto {
  sessionId: string;
  events: SessionEventDto[];
}

const PAID_ORDER_STATUSES = [
  "paid",
  "menunggu_pengiriman",
  "sedang_dikirim",
  "selesai",
] as const;

const SYNC_RETRY_BACKOFF_MS = 30_000;

let syncInFlight: Promise<SidecarSyncResult> | null = null;
let lastSyncAttemptAt = 0;
let sidecarReachable = true;
let syncTimer: NodeJS.Timeout | null = null;
let scheduledSync: NodeJS.Timeout | null = null;

function logSidecarFailure(context: string, error: unknown) {
  const message = error instanceof Error ? error.message : String(error);
  console.warn(`[recommendations] ${context}: ${message}`);
}

function markSidecarDown() {
  sidecarReachable = false;
  lastSyncAttemptAt = Date.now();
}

function toHttpError(error: unknown): HttpError {
  if (error instanceof HttpError) return error;
  if (error instanceof SidecarError) {
    if (error.status === 404 || error.status === 422 || error.status === 401) {
      return new HttpError(error.status, error.message);
    }
    return new HttpError(503, "Layanan rekomendasi sedang tidak tersedia.");
  }
  return new HttpError(503, "Layanan rekomendasi sedang tidak tersedia.");
}

// --------------------------------------------------------------------------- //
// Catalogue sync
// --------------------------------------------------------------------------- //

async function loadPublishedRows(): Promise<BookRow[]> {
  return db
    .select()
    .from(books)
    .where(eq(books.status, "published"))
    .orderBy(desc(books.createdAt), asc(books.id));
}

async function loadRelations(rows: BookRow[]) {
  const ids = rows.map((row) => row.id);
  const categoryIds = [
    ...new Set(rows.map((row) => row.categoryId).filter((id): id is string => Boolean(id))),
  ];

  const [categoryRows, authorRows, keywordRows] = await Promise.all([
    categoryIds.length
      ? db.select().from(categories).where(inArray(categories.id, categoryIds))
      : Promise.resolve([] as Array<typeof categories.$inferSelect>),
    ids.length
      ? db.select().from(bookAuthors).where(inArray(bookAuthors.bookId, ids))
      : Promise.resolve([] as Array<typeof bookAuthors.$inferSelect>),
    ids.length
      ? db.select().from(bookKeywords).where(inArray(bookKeywords.bookId, ids))
      : Promise.resolve([] as Array<typeof bookKeywords.$inferSelect>),
  ]);

  const categoryMap = new Map(categoryRows.map((row) => [row.id, row.nama]));

  const authorsMap = new Map<string, string[]>();
  for (const row of [...authorRows].sort((a, b) => a.urutan - b.urutan)) {
    const list = authorsMap.get(row.bookId) ?? [];
    list.push(row.nama);
    authorsMap.set(row.bookId, list);
  }

  const keywordsMap = new Map<string, string[]>();
  for (const row of keywordRows) {
    const list = keywordsMap.get(row.bookId) ?? [];
    list.push(row.kataKunci);
    keywordsMap.set(row.bookId, list);
  }

  return { categoryMap, authorsMap, keywordsMap };
}

async function loadPopularity(): Promise<Map<string, number>> {
  const paidOrderIds = db
    .select({ id: payments.orderId })
    .from(payments)
    .innerJoin(orders, eq(orders.id, payments.orderId))
    .where(and(eq(payments.status, "paid"), inArray(orders.status, [...PAID_ORDER_STATUSES])));

  const rows = await db
    .select({ bookId: orderItems.bookId, units: sum(orderItems.qty).as("units") })
    .from(orderItems)
    .where(inArray(orderItems.orderId, paidOrderIds))
    .groupBy(orderItems.bookId);

  const popularity = new Map<string, number>();
  for (const row of rows) {
    if (row.bookId) popularity.set(row.bookId, Number(row.units ?? 0));
  }
  return popularity;
}

async function buildSidecarBooks(): Promise<SidecarBook[]> {
  const [rows, popularity] = await Promise.all([loadPublishedRows(), loadPopularity()]);
  const { categoryMap, authorsMap, keywordsMap } = await loadRelations(rows);

  return rows.map((row) => ({
    id: row.id,
    slug: row.slug,
    judul: row.judul,
    deskripsi: row.deskripsi ?? "",
    penulis: row.penulis,
    daftarPenulis: authorsMap.get(row.id) ?? [row.penulis],
    kategori: row.categoryId ? (categoryMap.get(row.categoryId) ?? "") : "",
    kataKunci: keywordsMap.get(row.id) ?? [],
    tahunTerbit: row.tahunTerbit ?? undefined,
    isbn: row.isbn ?? undefined,
    harga: row.harga,
    coverUrl: row.coverUrl,
    popularity: popularity.get(row.id) ?? 0,
  }));
}

/**
 * Push every published book to the sidecar. The sidecar caches embeddings by
 * document text, so unchanged books are not re-embedded.
 */
export async function syncCatalogue(): Promise<SidecarSyncResult> {
  if (syncInFlight) return syncInFlight;

  lastSyncAttemptAt = Date.now();
  const task = (async () => {
    try {
      const payload = await buildSidecarBooks();
      const result = await sidecarSync(payload);
      sidecarReachable = true;
      return result;
    } catch (error) {
      sidecarReachable = false;
      throw error;
    }
  })();

  syncInFlight = task;
  try {
    return await task;
  } finally {
    if (syncInFlight === task) syncInFlight = null;
  }
}

async function ensureCatalogueSynced(): Promise<boolean> {
  if (Date.now() - lastSyncAttemptAt < SYNC_RETRY_BACKOFF_MS) {
    return sidecarReachable;
  }
  try {
    await syncCatalogue();
    return true;
  } catch (error) {
    logSidecarFailure("sync failed", error);
    return false;
  }
}

/** Debounced sync used after admin catalogue mutations. */
export function scheduleCatalogueSync(delayMs = 1_500) {
  if (env.NODE_ENV === "test") return;
  if (scheduledSync) clearTimeout(scheduledSync);
  scheduledSync = setTimeout(() => {
    scheduledSync = null;
    void syncCatalogue().catch((error) => logSidecarFailure("scheduled sync failed", error));
  }, delayMs);
  scheduledSync.unref?.();
}

/** Startup sync plus a periodic safety net. */
export function startRecommendationSync() {
  if (env.NODE_ENV === "test" || syncTimer) return;
  void syncCatalogue()
    .then((result) => {
      console.log(
        `[recommendations] synced ${result.count} books (${result.embedded} newly embedded)`,
      );
    })
    .catch((error) => logSidecarFailure("startup sync failed", error));

  syncTimer = setInterval(() => {
    void syncCatalogue().catch((error) => logSidecarFailure("periodic sync failed", error));
  }, env.recommendationSyncIntervalMs);
  syncTimer.unref?.();
}

export function stopRecommendationSync() {
  if (syncTimer) {
    clearInterval(syncTimer);
    syncTimer = null;
  }
  if (scheduledSync) {
    clearTimeout(scheduledSync);
    scheduledSync = null;
  }
}

// --------------------------------------------------------------------------- //
// Book helpers
// --------------------------------------------------------------------------- //

async function requirePublishedBook(identifier: string): Promise<BookRow> {
  const book = await requireBookByIdentifier(identifier);
  if (book.status !== "published") {
    throw new HttpError(404, "Buku tidak ditemukan.");
  }
  return book;
}

async function requirePublishedBookById(id: string): Promise<BookRow> {
  const [book] = await db.select().from(books).where(eq(books.id, id)).limit(1);
  if (!book || book.status !== "published") {
    throw new HttpError(404, "Buku tidak ditemukan.");
  }
  return book;
}

async function serializePublishedByIds(ids: string[]) {
  if (ids.length === 0) return [];
  const rows = await db
    .select()
    .from(books)
    .where(and(eq(books.status, "published"), inArray(books.id, ids)));
  return serializeBooks(rows);
}

async function hydrateHits(hits: SidecarHit[]): Promise<RecommendedBook[]> {
  if (hits.length === 0) return [];
  const serialized = await serializePublishedByIds(hits.map((hit) => hit.book_id));
  const byId = new Map(serialized.map((book) => [book.id, book]));

  return hits.flatMap((hit) => {
    const book = byId.get(hit.book_id);
    if (!book) return [];
    return [
      {
        ...book,
        recommendation: { score: hit.score, reason: hit.reason },
      },
    ];
  });
}

async function popularBooks(limit: number, excludeIds: string[] = []): Promise<RecommendedBook[]> {
  const excluded = new Set(excludeIds);
  const window = limit + excluded.size;

  const paidOrderIds = db
    .select({ id: payments.orderId })
    .from(payments)
    .innerJoin(orders, eq(orders.id, payments.orderId))
    .where(and(eq(payments.status, "paid"), inArray(orders.status, [...PAID_ORDER_STATUSES])));

  const sales = db
    .select({ bookId: orderItems.bookId, units: sum(orderItems.qty).as("units") })
    .from(orderItems)
    .where(inArray(orderItems.orderId, paidOrderIds))
    .groupBy(orderItems.bookId)
    .as("book_sales");

  const [bestsellerRows, latestRows] = await Promise.all([
    db
      .select({ book: books })
      .from(books)
      .innerJoin(sales, eq(sales.bookId, books.id))
      .where(eq(books.status, "published"))
      .orderBy(desc(sales.units), asc(books.id))
      .limit(window),
    db
      .select()
      .from(books)
      .where(eq(books.status, "published"))
      .orderBy(desc(books.createdAt), asc(books.id))
      .limit(window),
  ]);

  const ordered: BookRow[] = [];
  const seen = new Set<string>();
  for (const row of [...bestsellerRows.map((entry) => entry.book), ...latestRows]) {
    if (seen.has(row.id) || excluded.has(row.id)) continue;
    seen.add(row.id);
    ordered.push(row);
    if (ordered.length >= limit) break;
  }

  const serialized = await serializeBooks(ordered);
  return serialized.map((book) => ({
    ...book,
    recommendation: { score: 0, reason: "Populer di LPPM Store" },
  }));
}

async function fallbackSimilar(book: BookRow, limit: number): Promise<RecommendedBook[]> {
  const conditions = [eq(books.status, "published"), ne(books.id, book.id)];
  if (book.categoryId) conditions.push(eq(books.categoryId, book.categoryId));

  const rows = await db
    .select()
    .from(books)
    .where(and(...conditions))
    .orderBy(desc(books.createdAt), asc(books.id))
    .limit(limit);

  const serialized = await serializeBooks(rows);
  return serialized.map((item) => ({
    ...item,
    recommendation: { score: 0, reason: "Buku lain dari kategori yang sama" },
  }));
}

// --------------------------------------------------------------------------- //
// Semantic search (hybrid, with lexical fallback)
// --------------------------------------------------------------------------- //

function queryTerms(query: string): string[] {
  return [
    ...new Set(
      query
        .toLowerCase()
        .split(/[^a-z0-9]+/i)
        .filter((token) => token.length >= 2),
    ),
  ];
}

async function semanticSearchBooks(query: string, limit: number) {
  if (!(await ensureCatalogueSynced())) return null;

  try {
    const response = await sidecarSearch({ q: query, limit });
    const serialized = await serializePublishedByIds(
      response.results.map((hit) => hit.book_id),
    );
    const byId = new Map(serialized.map((book) => [book.id, book]));
    const maxScore = Math.max(...response.results.map((hit) => hit.score), 1e-6);

    const data = response.results.flatMap((hit) => {
      const book = byId.get(hit.book_id);
      if (!book) return [];
      const matchedIn = (hit.matched_in ?? []).filter(
        (field): field is "judul" | "deskripsi" =>
          field === "judul" || field === "deskripsi",
      );
      const matchedTerms = hit.matched_terms ?? [];
      const relevancePercent = Math.min(
        99,
        Math.max(35, Math.round((hit.score / maxScore) * 99)),
      );
      return [
        {
          ...book,
          searchMatch: {
            matchedIn,
            matchedTerms,
            isSemanticOnly: matchedTerms.length === 0,
            relevancePercent,
          },
        },
      ];
    });

    return data;
  } catch (error) {
    logSidecarFailure("search failed, using lexical fallback", error);
    markSidecarDown();
    return null;
  }
}

/**
 * `GET /books/search` handler. Tries the embedding sidecar first and falls back
 * to the existing lexical/trigram search if the sidecar is unavailable.
 */
export async function searchBooks(req: Request, res: Response) {
  const { q, limit } = res.locals.query as BookSearchQuery;
  const query = q.trim();

  if (!query) {
    res.json({
      success: true,
      message: "Masukkan kata kunci untuk mencari buku.",
      data: [],
      meta: { query: "", total: 0, returned: 0, queryTerms: [], relatedTerms: [] },
    });
    return;
  }

  const semantic = await semanticSearchBooks(query, limit);
  if (semantic === null) {
    await searchBooksLexical(req, res);
    return;
  }

  res.json({
    success: true,
    message: "Pencarian katalog selesai.",
    data: semantic,
    meta: {
      query: q,
      total: semantic.length,
      returned: semantic.length,
      queryTerms: queryTerms(query),
      relatedTerms: [],
    },
  });
}

// --------------------------------------------------------------------------- //
// Similar books
// --------------------------------------------------------------------------- //

export async function getSimilarBooks(req: Request<{ id: string }>, res: Response) {
  const { limit } = res.locals.query as { limit: number };
  const book = await requirePublishedBook(req.params.id);

  let hits: SidecarHit[] | null = null;
  if (await ensureCatalogueSynced()) {
    try {
      hits = (await sidecarSimilar(book.id, limit)).results;
    } catch (error) {
      if (!(error instanceof SidecarError && error.status === 404)) {
        logSidecarFailure("similar failed, using category fallback", error);
        markSidecarDown();
      }
      hits = null;
    }
  }

  const data = hits ? await hydrateHits(hits) : await fallbackSimilar(book, limit);
  res.json({
    success: true,
    message: "Rekomendasi buku mirip berhasil diambil.",
    data,
  });
}

// --------------------------------------------------------------------------- //
// Session events
// --------------------------------------------------------------------------- //

function toSessionDto(session: SidecarSession): SessionDto {
  return {
    sessionId: session.session_id,
    events: session.events.map((event: SidecarEvent) => ({
      id: event.id,
      type: event.type,
      timestamp: event.timestamp,
      bookId: event.book_id,
      query: event.query,
    })),
  };
}

export async function getSession(
  req: Request<{ sessionId: string }>,
  res: Response,
) {
  try {
    const session = await sidecarGetSession(req.params.sessionId);
    res.json({
      success: true,
      message: "Sesi rekomendasi berhasil diambil.",
      data: toSessionDto(session),
    });
  } catch (error) {
    throw toHttpError(error);
  }
}

export async function addSessionEvent(
  req: Request<{ sessionId: string }>,
  res: Response,
) {
  const payload = req.body as {
    type: "search" | "view" | "cart" | "like" | "dislike";
    bookId?: string;
    query?: string;
  };

  if (payload.type !== "search") {
    await requirePublishedBookById(payload.bookId!);
  }

  try {
    const session = await sidecarAddEvent(req.params.sessionId, payload);
    res.status(201).json({
      success: true,
      message: "Aktivitas sesi berhasil dicatat.",
      data: toSessionDto(session),
    });
  } catch (error) {
    throw toHttpError(error);
  }
}

export async function removeSessionEvent(
  req: Request<{ sessionId: string; eventId: string }>,
  res: Response,
) {
  try {
    const session = await sidecarRemoveEvent(req.params.sessionId, req.params.eventId);
    res.json({
      success: true,
      message: "Aktivitas sesi berhasil dihapus.",
      data: toSessionDto(session),
    });
  } catch (error) {
    throw toHttpError(error);
  }
}

export async function removeSessionBookEvents(
  req: Request<{ sessionId: string }>,
  res: Response,
) {
  const { book_id: bookId, type } = res.locals.query as {
    book_id: string;
    type?: string;
  };

  try {
    const session = await sidecarRemoveBookEvents(req.params.sessionId, bookId, type);
    res.json({
      success: true,
      message: "Aktivitas buku pada sesi berhasil dihapus.",
      data: toSessionDto(session),
    });
  } catch (error) {
    throw toHttpError(error);
  }
}

export async function clearSession(
  req: Request<{ sessionId: string }>,
  res: Response,
) {
  try {
    const session = await sidecarClearSession(req.params.sessionId);
    res.json({
      success: true,
      message: "Sesi rekomendasi berhasil dibersihkan.",
      data: toSessionDto(session),
    });
  } catch (error) {
    throw toHttpError(error);
  }
}

// --------------------------------------------------------------------------- //
// Session recommendations
// --------------------------------------------------------------------------- //

interface RecommendOptions {
  limit: number;
  genre?: string | null;
  diversify?: boolean;
}

async function recommendForSession(sessionId: string, options: RecommendOptions) {
  if (await ensureCatalogueSynced()) {
    try {
      const response = await sidecarRecommend(sessionId, options);
      const results = await hydrateHits(response.results);
      return { sessionId, events: response.events, results };
    } catch (error) {
      if (error instanceof SidecarError && error.status === 422) {
        throw new HttpError(422, error.message);
      }
      logSidecarFailure("session recommendation failed, using popular fallback", error);
      markSidecarDown();
    }
  }

  return {
    sessionId,
    events: 0,
    results: await popularBooks(options.limit),
  };
}

export async function recommendSession(
  req: Request<{ sessionId: string }>,
  res: Response,
) {
  const options = req.body as { limit: number; genre?: string; diversify: boolean };
  const data = await recommendForSession(req.params.sessionId, options);
  res.json({
    success: true,
    message: "Rekomendasi sesi berhasil diambil.",
    data,
  });
}

export async function getHomeRecommendations(_req: Request, res: Response) {
  const { sessionId, limit } = res.locals.query as {
    sessionId?: string;
    limit: number;
  };

  if (!sessionId) {
    res.json({
      success: true,
      message: "Rekomendasi beranda berhasil diambil.",
      data: { sessionId: null, events: 0, results: await popularBooks(limit) },
    });
    return;
  }

  let data = await recommendForSession(sessionId, { limit, diversify: true });
  if (data.results.length === 0) {
    data = { ...data, results: await popularBooks(limit) };
  }

  res.json({
    success: true,
    message: "Rekomendasi beranda berhasil diambil.",
    data,
  });
}

// --------------------------------------------------------------------------- //
// Admin sync
// --------------------------------------------------------------------------- //

export async function syncCatalogueAdmin(_req: Request, res: Response) {
  try {
    const result = await syncCatalogue();
    sidecarReachable = true;
    lastSyncAttemptAt = Date.now();
    res.json({
      success: true,
      message: "Katalog rekomendasi berhasil disinkronkan.",
      data: {
        count: result.count,
        embedded: result.embedded,
        cached: result.cached,
        lastSync: result.last_sync,
      },
    });
  } catch (error) {
    throw toHttpError(error);
  }
}
