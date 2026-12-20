# 01 — Arsitektur & Struktur Kode Backend

Dokumen ini menjelaskan peta folder, alur permintaan HTTP, dan tanggung jawab masing-masing modul di **LPPM-BE**.

## Tech Stack Utama

| Lapisan | Teknologi / Library | Peran |
| --- | --- | --- |
| **Runtime & Framework** | Node.js `20+`, Express `5.2.1`, TypeScript `5.9.3` | REST API server pada prefix `/api/v1` |
| **Database & ORM** | PostgreSQL `17.11` (Supabase `ap-southeast-2`), Drizzle ORM `0.45.4`, `drizzle-kit 0.31.11`, `postgres` (`postgres.js 3.4.9`) | Query builder, koneksi pool `prepare: false`, migrasi & skema 21 tabel `public` |
| **Validasi & Keamanan** | `zod 4.3.6`, `jsonwebtoken 9.0.3`, `bcryptjs 3.0.3`, `helmet 8.3.0`, `cors 2.8.5` | Validasi env & payload API, JWT auth, hashing password, security headers, CORS |
| **Media & Real-time** | Supabase Storage REST API (`pengajuan-media`, `produk-media`), Server-Sent Events (`submission-events.ts`) | Penyimpanan gambar produk (`JPG/PNG/WEBP`) & preview `PDF`, notifikasi pengajuan real-time |
| **Pencarian & Performa** | Postgres `pg_trgm` GIN indexes, B-tree FK indexes, `authUserCache` TTL `60s`, query paralel `Promise.all` | Pencarian lexical fallback & eliminasi query waterfall |
| **Rekomendasi & Semantic Search** | Sidecar FastAPI `recommendation-service` (`onnxruntime` + `tokenizers`, model `paraphrase-multilingual-MiniLM-L12-v2`), `fetch` bawaan Node | Hybrid semantic search lintas bahasa, buku serupa, rekomendasi sesi; fallback lexical/kategori/populer di Express |
| **Tooling & Logging** | `eslint 9.39.2`, `tsx 4.21.0`, `morgan 1.12.1`, `dotenv 17.2.3`, `nodemon` | Linting, TS execution, HTTP logging |

## Alur Request End-to-End

```text
Client (FE)
  └─▶ src/app.ts (Helmet, CORS, JSON parser 2mb seragam, static /uploads)
       └─▶ src/routes/index.ts (mount seluruh router domain di /api/v1 dan /api/v1/admin)
            └─▶ core/middleware/auth & validate (JWT + authUserCache + validasi Zod)
                 └─▶ modules/<domain>/*.controller.ts (logika bisnis & transaksi Drizzle)
                      ├─▶ db/ (PostgreSQL Supabase via postgres.js pool)
                      ├─▶ *.serializer.ts (Promise.all parallel hydration -> JSON)
                      ├─▶ core/storage/supabase-storage.ts & submission-events.ts (Storage & SSE)
                      └─▶ modules/recommendations/recommendation.client.ts
                           └─▶ Sidecar FastAPI 127.0.0.1:8100 (search / similar / sessions)
                                └─ fallback lexical / kategori / populer bila sidecar gagal
```

Sinkronisasi katalog ke sidecar dijalankan oleh `startRecommendationSync()` (`src/index.ts`): sekali saat start, berkala tiap `RECOMMENDATION_SYNC_INTERVAL_MS` (default `60s`), *debounced* `1,5s` setelah mutasi admin buku/kategori (`scheduleCatalogueSync()`), dan manual lewat `POST /api/v1/admin/recommendations/sync`. Detail lengkap: [`../RECOMMENDATIONS.md`](../RECOMMENDATIONS.md).

## Peta Folder `src/`

| Lokasi | Tanggung jawab |
| --- | --- |
| `src/index.ts`, `src/app.ts` | Bootstrap HTTP server (termasuk `startRecommendationSync()` / `stopRecommendationSync()`), CORS, JSON body parser `2mb` seragam, static `/uploads`, error middleware |
| `src/routes/index.ts` | Agregator tipis yang memasang `/health`, `/auth`, `/` (`accountRouter`, `catalogRouter`, `recommendationRouter`), `/cart`, `/orders`, `/submissions`, dan `/admin` (`adminRouter`, `adminOrdersRouter`, `adminSubmissionsRouter`) |
| `src/core/env.ts` | Validasi Zod terpusat untuk seluruh environment variable |
| `src/core/constants.ts` | Enum status & role, `VA_PREFIX`, `CHECKOUT_COURIER`, `MAX_ORDER_ITEM_QUANTITY` |
| `src/core/types/express.d.ts` | Augmentasi tipe `Express.Request.user` tunggal |
| `src/core/http/` | `async-handler.ts`, `http-error.ts`, `pagination.ts`, `validation.ts` |
| `src/core/security/` | `jwt.ts` (sign/verify token) & `password.ts` (bcryptjs hash/compare) |
| `src/core/middleware/` | `auth.ts` (`requireAuth` dengan `authUserCache` TTL `60s`, `requireAdmin`), `validate.ts`, `error-handler.ts` |
| `src/core/storage/supabase-storage.ts` | Validasi metadata & generator Signed Upload URL (`pengajuan-media`, `produk-media`) untuk direct upload ke Supabase Storage |
| `src/core/utils/format.ts` | `isUuid`, `slugify`, `formatDateId`, `startOfDay`, `endOfDay`, `uniqueStrings` |
| `src/db/` | `index.ts` (pool `postgres.js` `max = 8/10`, `prepare: false`), `schema.ts` (21 tabel Drizzle + GIN `pg_trgm`), `seed.ts` |
| `src/modules/auth/` | `auth.routes.ts`, `auth.controller.ts`, `auth.schema.ts` (registrasi, login user & admin, OTP reset password, me, logout) |
| `src/modules/account/` | `account.routes.ts`, `profile.controller.ts`, `address.controller.ts`, `account.schema.ts`, `account.serializer.ts` |
| `src/modules/catalog/` | `catalog.routes.ts`, `catalog.controller.ts`, `catalog.helpers.ts`, `catalog.schema.ts`, `book.serializer.ts`, `semantic-search.service.ts` (`searchBooksLexical`, fallback lexical pencarian) |
| `src/modules/recommendations/` | `recommendation.client.ts` (HTTP client sidecar + `SidecarError`), `recommendation.service.ts` (sync katalog, handler search/similar/home/sesi/sync admin, fallback), `recommendation.routes.ts`, `recommendation.schema.ts`, `recommendation.controller.ts` |
| `src/modules/cart/` | `cart.routes.ts`, `cart.controller.ts`, `cart.schema.ts` |
| `src/modules/orders/` | `order.routes.ts`, `order.controller.ts`, `admin-order.controller.ts`, `order.helpers.ts`, `order.serializer.ts`, `order.schema.ts` |
| `src/modules/submissions/` | `submission.routes.ts`, `submission.controller.ts`, `submission-events.ts` (SSE), `submission.serializer.ts`, `submission.schema.ts` |
| `src/modules/admin/` | `admin.routes.ts`, `admin-catalog.controller.ts`, `admin-category.controller.ts`, `admin-stats.controller.ts`, `admin.schema.ts` |
