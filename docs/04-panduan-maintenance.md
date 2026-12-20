# 04 — Panduan Maintenance, Verifikasi & Changelog

## Setup Lokal & Perintah Wajib

1. Siapkan Node.js `20+`, PostgreSQL/Supabase yang kompatibel, dan jalankan `npm ci`.
2. Konfigurasi `.env` di root `LPPM-BE`:
   - Utama: `DATABASE_URL`, `JWT_SECRET`, `JWT_EXPIRES_IN`, `NODE_ENV`, `PORT` (`8001`), `CORS_ORIGINS`, `OTP_TTL_MINUTES`, `SHIPPING_FEE` (`25000`), `ADMIN_FEE` (`15000`), `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_STORAGE_BUCKET` (`pengajuan-media`), `SUPABASE_PRODUCT_BUCKET` (`produk-media`).
   - Opsional: `HOST`, `DATABASE_SSL` *(kosongkan jika tidak memaksa SSL kustom)*, `DATABASE_POOL_MAX`, `BASE_URL`, `MIGRATE_DATABASE_URL`.
   - Rekomendasi (opsional, default lokal sudah benar): `RECOMMENDATION_SERVICE_URL` (`http://127.0.0.1:8100`), `RECOMMENDATION_SERVICE_TOKEN` *(samakan dengan `SIDECAR_TOKEN` sidecar bila diisi)*, `RECOMMENDATION_SYNC_INTERVAL_MS` (`60000`).
3. Perintah rutin:
   - `npm run dev` — Jalankan server development (`nodemon` + `tsx`).
   - `npm run build` — Wajib dijalankan sebelum verifikasi/commit (`eslint src && tsc`).
   - `npm run test:routes` — Menjalankan `tests/routes.cjs` yang memverifikasi **50 route unik `/api/v1`** di dalam transaksi database rollback (rute rekomendasi baru belum tercakup suite ini).
   - `npm run db:generate` / `npm run db:migrate` / `npm run db:seed` — Pengelolaan migrasi & seed Drizzle.
4. Sidecar rekomendasi (opsional, terminal terpisah): di `recommendation-service` jalankan `.\setup.ps1` sekali lalu `.\run.ps1` (`http://127.0.0.1:8100`); cek `GET http://127.0.0.1:8100/status`. Tanpa sidecar backend tetap berjalan dengan fallback lexical/kategori/populer. Detail: [`../RECOMMENDATIONS.md`](../RECOMMENDATIONS.md).

## Daftar Periksa Sebelum Selesai Mengubah Kode

- [ ] Seluruh env dibaca dari `src/core/env.ts` (jangan memanggil `dotenv.config()` di luar `env.ts` / `drizzle.config.ts`).
- [ ] Perubahan auth/email/password/role memanggil `primeAuthUserCache` atau `invalidateAuthUserCache`.
- [ ] Query serializer & list menggunakan `Promise.all` agar tidak terjadi query waterfall ke `ap-southeast-2`.
- [ ] Jika menyentuh skema Drizzle (`src/db/schema.ts`), selaraskan migrasi Supabase + RLS `backend_only_deny_client`, lalu periksa via `get_issues`.
- [ ] Penandatanganan + direct upload ke Supabase Storage (`POST /submissions/public/sign-upload`, `POST /admin/uploads/*/sign`) & SSE `/admin/submissions/stream` diuji secara terpisah karena penandatanganan live Storage tidak dipanggil dalam `tests/routes.cjs`.
- [ ] Setiap mutasi katalog admin (buku/kategori) tetap memanggil `scheduleCatalogueSync()` agar indeks sidecar rekomendasi ikut diperbarui; jangan memanggil sidecar langsung dari controller baru (gunakan `recommendation.service.ts` / `recommendation.client.ts`).
- [ ] `npm run build` dan `npm run test:routes` (`50` route) lulus 100%, dan `GET http://localhost:8001/api/v1/health` mengembalikan `200`.

## Riwayat Perubahan Backend (Changelog)

- **2026-12-20 (Integrasi Semantic Search Lintas Bahasa, Buku Serupa & Rekomendasi Sesi via Sidecar):**
  - Menambahkan modul `src/modules/recommendations/` (`recommendation.client.ts`, `recommendation.service.ts`, `recommendation.routes.ts`, `recommendation.schema.ts`, `recommendation.controller.ts`) yang mem-proxy sidecar FastAPI `recommendation-service` (`onnxruntime` + `tokenizers`, model `paraphrase-multilingual-MiniLM-L12-v2` via ONNX lokal, `127.0.0.1:8100`).
  - `GET /api/v1/books/search` kini memakai hybrid semantic search sidecar terlebih dahulu (tetap mengembalikan `searchMatch: { matchedIn, matchedTerms, isSemanticOnly, relevancePercent }`), dengan fallback otomatis ke `searchBooksLexical` (`semantic-search.service.ts`) bila sidecar tidak tersedia.
  - Menambahkan endpoint publik `GET /books/:id/similar`, `GET /recommendations/home`, `GET /recommendations/session/:sessionId`, `POST /recommendations/session/:sessionId/events`, `DELETE /recommendations/session/:sessionId/events/:eventId`, `DELETE /recommendations/session/:sessionId/events?book_id=&type=`, `DELETE /recommendations/session/:sessionId`, `POST /recommendations/session/:sessionId/recommend`, serta endpoint admin `POST /admin/recommendations/sync` (wajib token admin).
  - Sinkronisasi katalog buku `published` ke sidecar: saat start (`startRecommendationSync()` di `src/index.ts`), berkala tiap `RECOMMENDATION_SYNC_INTERVAL_MS` (default `60s`), *debounced* `1,5s` setelah mutasi admin buku/kategori (`scheduleCatalogueSync()` di `admin-catalog.controller.ts` & `admin-category.controller.ts`), dan manual via endpoint admin. Fallback bila sidecar mati: lexical search, buku sekategori, buku populer (`Populer di LPPM Store`), dengan retry backoff 30 detik.
  - Env opsional baru di `src/core/env.ts`: `RECOMMENDATION_SERVICE_URL`, `RECOMMENDATION_SERVICE_TOKEN`, `RECOMMENDATION_SYNC_INTERVAL_MS`. Tidak ada perubahan skema database/migrasi.
  - Panduan integrasi: [`../RECOMMENDATIONS.md`](../RECOMMENDATIONS.md) dan [`../recommendation-service/README.md`](../recommendation-service/README.md). `tests/routes.cjs` (50 route) belum diperbarui untuk rute rekomendasi baru; verifikasi sidecar dilakukan terpisah dengan model ONNX nyata.
- **2026-12-18 (Migrasi Direct Upload Supabase Storage via Signed Upload URL):**
  - Mengganti alur unggah media base64 (`25mb`/`35mb`/`36mb` proxy lewat server) dengan generator Signed Upload URL terpusat (`createSignedUploadUrls` di `src/core/storage/supabase-storage.ts`) untuk `POST /api/v1/submissions/public/sign-upload`, `POST /api/v1/admin/uploads/product-images/sign`, dan `POST /api/v1/admin/uploads/product-preview/sign`.
  - Menyeragamkan batas `express.json({ limit: "2mb" })` di `src/app.ts` serta memperbarui `POST /api/v1/submissions/public` agar menerima metadata + `aset` URL hasil direct upload secara langsung.
- **2026-12-18 (Pembukaan Akses Intake `POST /submissions/public` Tanpa Guard Auth):**
  - Melepas `requireAuth, requireAdmin` khusus pada `POST /api/v1/submissions/public` di `src/modules/submissions/submission.routes.ts` agar jembatan pengajuan data dari admin publisher ke admin e-commerce dapat mengirim langsung tanpa sesi admin (`POST /submissions`, `GET /submissions`, `GET /submissions/:id`, dan `/admin/submissions*` tetap wajib token admin; `tests/routes.cjs` diperbarui).
- **2026-12-18 (Standardisasi Struktur `src/core/`, `src/routes/`, `src/modules/admin/` & Dokumentasi `docs/01..04`):**
  - Merapikan seluruh infrastruktur lintas domain ke `src/core/` (`env.ts`, `constants.ts`, `types/`, `http/`, `security/`, `storage/`, `middleware/`, `utils/`).
  - Menyatukan agregasi routing ke `src/routes/index.ts`, memisahkan endpoint admin katalog/kategori/stats ke `src/modules/admin/`, mengganti nama modul orders & submissions menjadi konvensi konsisten (`order.*`, `admin-order.controller.ts`, `submission.*`, `submission-events.ts`), dan memodularisasi serializer & search katalog menjadi `book.serializer.ts` & `semantic-search.service.ts`.
  - Memecah `docs/DATA-DAN-API.md` menjadi 4 dokumen terfokus (`docs/01-arsitektur.md` s.d. `docs/04-panduan-maintenance.md`) dan menyelaraskan `AGENTS.md` + `README.md`.
- **2026-12-18 (Pembersihan File Duplikat/Mati & Sentralisasi Env):**
  - Menambahkan validasi env Zod terpusat dan menghapus pemanggilan `dotenv.config()` tersebar, folder `src/@types/`, `smoke-*.log`, serta dependensi/script tidak terpakai (`bcrypt`, `cross-env`, `db:reset:dev`).
- **2026-12-18 (Perapihan Integrasi Cart & Status Sistem Otomatis):**
  - `cart` & `orders`: menyaring item non-`published` pada respons keranjang, menyinkronkan harga katalog terbaru pada `GET/POST/PATCH /cart*` dan `buildLinesFromCart`.
  - Menghapus endpoint mutasi status manual admin `PATCH /admin/orders/:id/status` dan mengotomatisasi inisialisasi `courierName`, `shipments` (`awaiting_pickup`), dan `shipment_tracking_events` pada `POST /orders/:id/pay` (`tests/routes.cjs`: 49 rute).
- **2026-12-17 (Semantic Search, Penghapusan Stok & Pengayaan Seed):**
  - Menambahkan `GET /books/search` dengan kluster konsep dwi-bahasa atas `judul` dan `deskripsi`.
  - Menghapus kolom `books.stok` dari skema aktif (`supabase/schema-changes/20261217_remove_book_stock.sql`); pembelian mengikuti status `published` dan maks. 99 unit/buku.
- **2026-12-16 (Perombakan Arsitektur BE, Supabase Hardening & Fitur Admin):**
  - Menata ulang prefix `/api/v1` dengan method `PATCH` dan validasi Zod; menambah pool `postgres.js` (`max = 8/10`, `prepare: false`), `authUserCache` TTL `60s`, query paralel `Promise.all` (`12458 ms` → `2519 ms`), index GIN `pg_trgm`, RLS `backend_only_deny_client` di 21 tabel, bucket `pengajuan-media` & `produk-media`, SSE `/admin/submissions/stream`, upload preview PDF & gambar produk, diskon massal, bulk delete kategori, serta `PATCH /profile/email`.
