# Panduan Integrasi Semantic Search & Rekomendasi Sesi — LPPM Store

Dokumen ini menjelaskan fitur **semantic search lintas bahasa**, **buku serupa**, dan **rekomendasi sesi** yang terpasang di LPPM Store (backend Express di repo ini, sidecar di `recommendation-service/`, dan frontend di repo terpisah `LPPM_FE`), cara menjalankan ketiga layanan, kontrak endpoint publik, mekanisme fallback, serta cara menonaktifkan/mengembalikan fitur.

Seluruh kode dan dokumentasi fitur ini mandiri di dalam repo backend (`recommendation-service/`) dan repo frontend (`LPPM_FE`); tidak ada berkas di luar repo yang dibutuhkan untuk menjalankannya.

---

## 1. Ringkasan Fitur

| Fitur | Yang dilihat pengguna | Sumber |
| --- | --- | --- |
| **Pencarian semantik** | Mengetik topik dalam bahasa Indonesia atau Inggris (mis. `cybersecurity`, `interview`, `financial management`) menemukan buku yang relevan secara makna, bukan hanya kata yang sama | `GET /api/v1/books/search` → sidecar `/search` (hybrid cosine + lexical) |
| **Buku serupa** | Bagian "Buku terkait" di halaman detail buku, lengkap dengan alasan `Mirip dengan <judul>` | `GET /api/v1/books/:id/similar` → sidecar `/similar/{book_id}` |
| **Rekomendasi sesi** | Bagian **"Rekomendasi untukmu"** di beranda dan daftar **"Untukmu"** di dialog pencarian; berubah mengikuti pencarian, kunjungan, keranjang, simpan, dan tidak tertarik | `GET /api/v1/recommendations/home` → sidecar `/sessions/{id}/recommend` |
| **Sinyal interaksi** | Tombol **Simpan** / **Tidak tertarik** di halaman detail buku; pencarian yang berhenti diketik; buku yang dibuka; buku yang masuk keranjang | `POST /api/v1/recommendations/session/:sessionId/events` |

Semua fitur memakai **satu model embedding**: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384 dimensi), dijalankan lokal dari ekspor ONNX terkuantisasi (`model_quint8_avx2.onnx`, ±118 MB) melalui `onnxruntime` + `tokenizers` — tanpa PyTorch, tanpa token Hugging Face, tanpa jaringan setelah unduhan pertama. Dokumen buku di-embed dari judul + kategori + kata kunci + penulis + deskripsi; query pencarian dan query sesi di-embed dengan model yang sama.

---

## 2. Arsitektur

```text
Browser (Next.js 16, repo LPPM_FE)
  │  session id anonim di localStorage: lppm.rec_session
  │  fetch /api/v1/... (JSON)
  ▼
Express 5 + TypeScript (repo ini, port 8001)
  ├─▶ PostgreSQL / Supabase  ← sumber kebenaran buku & pesanan (tetap dipakai)
  ├─▶ modules/recommendations/recommendation.service.ts
  │     ├─ sync katalog published ──▶ POST /internal/sync ──▶ Sidecar FastAPI (127.0.0.1:8100)
  │     ├─ proxy search / similar / sesi / rekomendasi ─────▶ Sidecar FastAPI
  │     └─ fallback lexical / kategori / populer bila sidecar mati
  └─▶ modules/catalog/semantic-search.service.ts (pencarian lexical lama, tetap ada)
```

- **Sidecar** (`recommendation-service/`) adalah layanan internal FastAPI yang menyimpan indeks vektor, event sesi (`cache/sessions.json`), snapshot katalog (`cache/catalogue.json`), dan cache embedding (`cache/embeddings.json`). Tidak pernah mengakses database dan tidak boleh diekspos ke publik.
- **Backend** tetap memegang validasi Zod, autentikasi admin, serialisasi buku (`serializeBooks`), dan envelope respons `{ success, message, data }`. Backend mendorong katalog ke sidecar:
  - saat start (`startRecommendationSync()` di `src/index.ts`),
  - berkala tiap `RECOMMENDATION_SYNC_INTERVAL_MS` (default 60 detik),
  - *debounced* 1,5 detik setelah mutasi admin buku/kategori (`scheduleCatalogueSync()` di `admin-catalog.controller.ts` & `admin-category.controller.ts`),
  - manual lewat `POST /api/v1/admin/recommendations/sync`.
- **Frontend** tidak pernah memanggil sidecar langsung; semua lewat endpoint `/api/v1` backend.

### Berkas baru & berubah

**Sidecar — `recommendation-service/`** (layanan baru, mandiri):

| Berkas | Isi |
| --- | --- |
| `app/main.py` | FastAPI, lifespan, rute internal, validasi `session_id`, token opsional |
| `app/config.py` | `Settings` dari environment / `.env` |
| `app/embeddings.py` | `OnnxEmbedder`, `HfApiEmbedder`, `HashEmbedder`, `EmbeddingCache` |
| `app/catalog.py` | `Book.from_lppm`, `document_text()`, indeks lexical, matriks vektor |
| `app/recommend.py` | hybrid search, similar, popular, session recommender, MMR, alasan |
| `app/sessions.py` | `SessionStore` (TTL, dedupe, batas event, persistensi JSON) |
| `setup.ps1`, `run.ps1`, `download_model.py`, `requirements.txt`, `.env.example`, `.gitignore`, `README.md` | Setup `.venv` + dependensi + unduh model ke `models/`, menjalankan sidecar, dokumentasi |

**Backend — root repo ini**:

| Berkas | Perubahan |
| --- | --- |
| `src/modules/recommendations/recommendation.client.ts` | Klien HTTP sidecar (`X-Sidecar-Token`, timeout 8 detik, `SidecarError`) |
| `src/modules/recommendations/recommendation.service.ts` | Sinkronisasi katalog, fallback, handler search/similar/home/sesi/sync admin |
| `src/modules/recommendations/recommendation.routes.ts` | Rute publik baru (similar, recommendations) |
| `src/modules/recommendations/recommendation.schema.ts` | Validasi Zod (sessionId, event, limit, dll.) |
| `src/modules/recommendations/recommendation.controller.ts` | Re-export handler |
| `src/core/env.ts` | `RECOMMENDATION_SERVICE_URL`, `RECOMMENDATION_SERVICE_TOKEN`, `RECOMMENDATION_SYNC_INTERVAL_MS` |
| `src/modules/catalog/catalog.routes.ts` | `GET /books/search` kini memakai handler `recommendation.controller.searchBooks` |
| `src/modules/catalog/semantic-search.service.ts` | Pencarian lexical lama dipertahankan sebagai `searchBooksLexical` (fallback) |
| `src/routes/index.ts` | Memasang `recommendationRouter` di `/` |
| `src/modules/admin/admin.routes.ts` | `POST /admin/recommendations/sync` |
| `src/modules/admin/admin-catalog.controller.ts`, `admin-category.controller.ts` | `scheduleCatalogueSync()` setelah mutasi |
| `src/index.ts` | `startRecommendationSync()` saat listen, `stopRecommendationSync()` saat shutdown |

**Frontend — repo `LPPM_FE` (terpisah)**:

| Berkas | Perubahan |
| --- | --- |
| `lib/shop/session.ts` | ID sesi anonim `lppm.rec_session` (`crypto.randomUUID()`, validasi `/^[A-Za-z0-9_-]{6,64}$/`) |
| `lib/shop/recommendations.ts` | Klien endpoint rekomendasi + *change bus* (`subscribeSessionChanges`, `getSessionVersion`, `notifySessionChanged`) + `trackSearchSignal` / `trackBookSignal` |
| `hooks/shop/use-session-recommendations.ts` | `useRecSessionId`, `useSessionVersion`, `useSessionRecommendations` (debounce 350 ms, refetch saat sinyal berubah) |
| `hooks/shop/use-session-feedback.ts` | `useBookFeedback` — status & toggle Simpan / Tidak tertarik per buku |
| `app/(shop)/dashboard/for-you-section.tsx` | Bagian "Rekomendasi untukmu" di beranda |
| `lib/types.ts` | `RecommendationEventType`, `RecommendationMeta`, `RecommendedBook`, `SessionEvent`, `RecommendationSession`, `SessionRecommendationPayload` |
| `lib/shop/catalog.ts` | `sortCatalogBooks`; `getRecommendedBooks` lama dihapus |
| `components/shop/catalog/product-card.tsx` | Prop opsional `reason` (alasan rekomendasi di kartu) |
| `hooks/shop/use-add-to-cart.ts` | Mencatat sinyal `cart` setelah item berhasil masuk keranjang |
| `hooks/shop/use-product-detail.ts` | Mencatat sinyal `view`, memuat buku serupa, menyediakan `useBookFeedback` |
| `app/(shop)/catalog/[slug]/page.tsx` + `product-detail.module.css` | Tombol **Simpan** / **Tidak tertarik**, daftar buku terkait |
| `hooks/shop/use-product-search.ts` + `components/shop/catalog/product-search-dialog.tsx` | Daftar "Untukmu" saat input kosong, pencatatan query setelah tenang 1200 ms, teks pencarian semantik |
| `hooks/shop/use-catalog-page.ts` + `app/(shop)/catalog/page.tsx` | Pencarian katalog via `/books/search`, urutan relevansi, status "Hasil paling relevan secara semantik untuk ..." |
| `app/(shop)/dashboard/page.tsx` | Menyisipkan `ForYouSection` |

---

## 3. Menjalankan Ketiga Layanan

Urutan yang disarankan: **sidecar → backend → frontend**. Di Windows gunakan `npm.cmd` bila PowerShell memblokir `npm` karena execution policy.

| Layanan | Folder | Port default | Perintah |
| --- | --- | --- | --- |
| Sidecar rekomendasi | `recommendation-service` | `8100` (`127.0.0.1`) | `.\setup.ps1` (sekali) lalu `.\run.ps1` |
| Backend API | `.` (root repo ini) | `8001` (sesuai `.env`) | `npm.cmd run dev` atau `npm.cmd run build` + `npm.cmd run start` |
| Frontend | `LPPM_FE` (repo terpisah) | `3000` | `npm.cmd run dev` atau `npm.cmd run build` + `npm.cmd run start` |

### 3.1 Sidecar

```powershell
cd recommendation-service
.\setup.ps1          # sekali: buat .venv, pip install, unduh model ke .\models
.\run.ps1            # uvicorn di http://127.0.0.1:8100
```

- `setup.ps1` membuat `.venv`, memasang dependensi, lalu mengunduh model (±118 MB) ke `recommendation-service/models/` dan memverifikasi model bisa dimuat (butuh internet sekali). Jika sudah punya salinan `model_quint8_avx2.onnx` + `tokenizer.json`, letakkan di `recommendation-service/models/` sebelum menjalankan `setup.ps1` agar tidak mengunduh ulang. Folder `models/`, `.venv/`, dan `cache/` ada di dalam `recommendation-service/` dan sudah masuk `.gitignore` (tidak di-commit).
- Bila PowerShell memblokir skrip: `powershell -ExecutionPolicy Bypass -File .\setup.ps1` lalu `powershell -ExecutionPolicy Bypass -File .\run.ps1`.
- Verifikasi: `Invoke-RestMethod http://127.0.0.1:8100/status` → harus `ready: true`, `backend: "onnx-local"`, `degraded: false`. Jika `degraded: true` / `hash-fallback`, model gagal dimuat (lihat README sidecar bagian Troubleshooting).
- Detail variabel `.env`, endpoint internal, dan cache: [`recommendation-service/README.md`](recommendation-service/README.md).

### 3.2 Backend

Tambahkan ke `.env` backend (semua opsional — default sudah benar untuk lokal):

```dotenv
RECOMMENDATION_SERVICE_URL=http://127.0.0.1:8100
RECOMMENDATION_SERVICE_TOKEN=
RECOMMENDATION_SYNC_INTERVAL_MS=60000
```

- `RECOMMENDATION_SERVICE_TOKEN` harus sama dengan `SIDECAR_TOKEN` di sidecar bila keduanya diisi.
- Jalankan `npm.cmd run dev` (atau `npm.cmd run build` lalu `npm.cmd run start`). Saat listen, log akan menampilkan:
  `[recommendations] synced <n> books (<m> newly embedded)`.
- Jika sidecar belum jalan, backend tetap hidup dan mencatat `[recommendations] startup sync failed: ...`; fitur otomatis memakai fallback dan mencoba ulang tiap 30 detik.
- Sinkronisasi manual (wajib token admin):

```powershell
$token = "<JWT admin>"
Invoke-RestMethod -Method Post -Uri "http://localhost:8001/api/v1/admin/recommendations/sync" `
  -Headers @{ Authorization = "Bearer $token" }
```

### 3.3 Frontend

`.env.local` cukup `NEXT_PUBLIC_API_URL=http://localhost:8001/api/v1` (tidak ada variabel baru untuk fitur rekomendasi). Jalankan `npm.cmd run dev` atau `npm.cmd run build` + `npm.cmd run start` di `http://localhost:3000`.

---

## 4. Konfigurasi Environment

### Sidecar (`recommendation-service/.env`)

| Variabel | Default | Keterangan |
| --- | --- | --- |
| `EMBEDDING_BACKEND` | `auto` | `auto`/`local`/`onnx` = ONNX lokal (disarankan); `hf` = HF Inference API (butuh `HF_TOKEN`); `hash` = fallback offline untuk tes |
| `EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Model embedding |
| `MODEL_DIR` | `models` | Lokasi `model_quint8_avx2.onnx` + `tokenizer.json` (relatif ke folder sidecar atau absolut) |
| `ONNX_MODEL_FILE` | `model_quint8_avx2.onnx` | Nama berkas model |
| `SEMANTIC_WEIGHT` | `0.75` | Porsi skor semantik pada hybrid search |
| `HF_TOKEN`, `HF_ENDPOINT`, `EMBED_BATCH_SIZE`, `EMBED_TIMEOUT_SECONDS` | — | Hanya untuk backend `hf` |
| `CACHE_DIR` | `cache` | Snapshot katalog, cache embedding, sesi |
| `ALLOW_FALLBACK` | `1` | `1` = turun ke `hash-fallback` (`degraded: true`) bila model gagal; `0` = gagal keras (disarankan produksi) |
| `SESSION_TTL_HOURS` | `24` | Umur sesi tanpa aktivitas |
| `RECENCY_HALF_LIFE_MINUTES` | `30` | Waktu paruh peluruhan bobot event |
| `SESSION_MAX_EVENTS` | `100` | Maksimum event per sesi |
| `SIDECAR_TOKEN` | *(kosong)* | Bila diisi, semua rute kecuali `/health` mewajibkan header `X-Sidecar-Token` |

### Backend (`.env` di root repo)

| Variabel | Default | Keterangan |
| --- | --- | --- |
| `RECOMMENDATION_SERVICE_URL` | `http://127.0.0.1:8100` | Alamat sidecar (tanpa slash akhir) |
| `RECOMMENDATION_SERVICE_TOKEN` | *(kosong)* | Dikirim sebagai `X-Sidecar-Token` |
| `RECOMMENDATION_SYNC_INTERVAL_MS` | `60000` | Interval sinkronisasi katalog berkala (ms) |

Tidak ada perubahan skema database, migrasi, atau variabel environment wajib baru.

---

## 5. Endpoint Publik Baru (`/api/v1`)

Semua memakai envelope standar `{ success, message, data }` dan tanpa autentikasi pembeli (kecuali sync admin). `:id` buku menerima `slug` atau UUID; `sessionId` wajib cocok `^[A-Za-z0-9_-]{6,64}$`.

| Metode & Path | Query / Body | Respons `data` |
| --- | --- | --- |
| `GET /books/search` *(diperbarui)* | `q` (maks. 200), `limit` (1–50, default 24) | `BookSearchResult[]` + `meta: { query, total, returned, queryTerms, relatedTerms }`. Kini hybrid semantik lebih dulu; fallback lexical bila sidecar mati. |
| `GET /books/:id/similar` | `limit` (1–20, default 6) | `RecommendedBook[]` (`Book` + `recommendation: { score, reason }`) |
| `GET /recommendations/home` | `sessionId?`, `limit` (1–20, default 8) | `{ sessionId, events, results: RecommendedBook[] }`. Tanpa `sessionId` → buku populer. |
| `GET /recommendations/session/:sessionId` | — | `{ sessionId, events: SessionEvent[] }` |
| `POST /recommendations/session/:sessionId/events` | `{ type, bookId?, query? }` | `201`, `{ sessionId, events: SessionEvent[] }` (daftar event terbaru) |
| `DELETE /recommendations/session/:sessionId/events/:eventId` | — | `{ sessionId, events }` |
| `DELETE /recommendations/session/:sessionId/events` | `book_id` (UUID), `type?` | `{ sessionId, events }` — hapus event buku tsb. (opsional per tipe) |
| `DELETE /recommendations/session/:sessionId` | — | `{ sessionId, events: [] }` |
| `POST /recommendations/session/:sessionId/recommend` | `{ limit? (1–20, default 8), genre?, diversify? (default true) }` | `{ sessionId, events, results: RecommendedBook[] }` |
| `POST /admin/recommendations/sync` *(wajib token admin)* | — | `{ count, embedded, cached, lastSync }` |

### Aturan validasi event

- `type`: `search` | `view` | `cart` | `like` | `dislike`.
- `search` wajib `query` tidak kosong (maks. 300 karakter setelah trim).
- `view`/`cart`/`like`/`dislike` wajib `bookId` UUID **buku `published`** (selain itu `404 Buku tidak ditemukan.`).
- `limit` di luar rentang, `sessionId` tidak valid, atau field kurang → `422` dengan pesan Indonesia.

### Contoh payload

```jsonc
// GET /api/v1/books/search?q=cybersecurity&limit=3
{
  "success": true,
  "message": "Pencarian katalog selesai.",
  "data": [
    {
      "id": "…", "judul": "Keamanan Siber Modern", "slug": "keamanan-siber-modern", "…": "…",
      "searchMatch": {
        "matchedIn": [],            // "judul" / "deskripsi" yang cocok secara lexical (kosong = murni semantik)
        "matchedTerms": [],
        "isSemanticOnly": true,
        "relevancePercent": 99      // 35–99 relatif terhadap skor tertinggi
      }
    }
  ],
  "meta": { "query": "cybersecurity", "total": 3, "returned": 3, "queryTerms": ["cybersecurity"], "relatedTerms": [] }
}

// GET /api/v1/books/:id/similar?limit=2
{
  "success": true,
  "message": "Rekomendasi buku mirip berhasil diambil.",
  "data": [
    { "id": "…", "judul": "Metodologi Penelitian Kualitatif", "…": "…",
      "recommendation": { "score": 0.4123, "reason": "Mirip dengan Kecerdasan Buatan untuk Pemula" } }
  ]
}

// GET /api/v1/recommendations/home?sessionId=dc814064-4a2c-4eeb-86e3-369237605c73&limit=6
{
  "success": true,
  "message": "Rekomendasi beranda berhasil diambil.",
  "data": {
    "sessionId": "dc814064-4a2c-4eeb-86e3-369237605c73",
    "events": 5,
    "results": [
      { "id": "…", "judul": "Metodologi Penelitian Kualitatif", "…": "…",
        "recommendation": { "score": 0.5312, "reason": "Karena Anda mencari \"wawancara\"" } }
    ]
  }
}

// POST /api/v1/recommendations/session/:sessionId/events
// Request: { "type": "search", "query": "wawancara" }  atau  { "type": "like", "bookId": "<uuid>" }
// Response 201:
{
  "success": true,
  "message": "Aktivitas sesi berhasil dicatat.",
  "data": {
    "sessionId": "dc814064-4a2c-4eeb-86e3-369237605c73",
    "events": [
      { "id": "a1b2c3d4e5", "type": "search", "timestamp": 1797752687.616, "bookId": null, "query": "wawancara" }
    ]
  }
}
```

`RecommendedBook` = objek `Book` hasil `serializeBooks` ditambah `recommendation: { score, reason }`. `reason` selalu berbahasa Indonesia: `Karena Anda mencari "..."`, `Karena Anda menyimpan <judul>`, `Karena Anda menambahkan <judul> ke keranjang`, `Karena Anda melihat <judul>`, `Mirip dengan <judul>`, `Populer di kalangan pembaca` (sidecar) / `Populer di LPPM Store` & `Buku lain dari kategori yang sama` (fallback backend).

---

## 6. Cara Kerja Ranking & Sesi

### 6.1 Pencarian hybrid

```text
skor = SEMANTIC_WEIGHT × cosine(query, buku) + (1 − SEMANTIC_WEIGHT) × lexical_overlap(query, buku)
```

- `SEMANTIC_WEIGHT` default `0.75`; lexical overlap dihitung atas judul & deskripsi (dengan stopword ID/EN).
- Teks buku yang di-embed: `judul`, `kategori`, `kataKunci`, `penulis`, `deskripsi` (urutan ini agar bagian paling identik masuk batas 128 token model). Buku tanpa deskripsi memakai gabungan judul + kategori + kata kunci.
- `matched_in` / `matched_terms` diisi dari pencocokan lexical; kosong berarti hasil murni semantik (`isSemanticOnly: true`).
- `relevancePercent` = `clamp(round(skor / skor_tertinggi × 99), 35, 99)`.

### 6.2 Buku serupa

Cosine similarity antara vektor buku sumber dan seluruh buku `published` lain; buku sumber dikecualikan. `limit` default 6.

### 6.3 Profil sesi

Setiap browser punya ID sesi anonim (`localStorage` `lppm.rec_session`). Event disimpan di sidecar per `sessionId`:

| Event | Bobot | Catatan |
| --- | --- | --- |
| `search` | `0.75` | Vektor query di-embed dengan model yang sama seperti buku |
| `view` | `1.0` | Vektor buku |
| `cart` | `1.3` | Vektor buku |
| `like` (Simpan) | `1.6` | Vektor buku |
| `dislike` (Tidak tertarik) | `−1.4` | Mengurangi afinitas; tidak pernah dijadikan alasan |

- **Recency:** `bobot × 0.5^(umur_menit / RECENCY_HALF_LIFE_MINUTES)` (default 30 menit). Timestamp selalu dari server sidecar.
- **Profil:** penjumlahan berbobot vektor query & buku, dinormalisasi L2, lalu diskor cosine ke katalog.
- **Eksklusi:** semua buku yang pernah disentuh di sesi (view/cart/like/dislike) tidak direkomendasikan lagi.
- **Keragaman:** MMR (`0.75 × relevansi − 0.25 × redundansi`) bila `diversify: true` (default).
- **Alasan:** sinyal positif paling berkontribusi terhadap buku kandidat; dislike diabaikan.
- **Cold start:** tanpa sinyal positif (atau profil nol) → buku populer di luar buku yang disentuh. Di beranda, backend juga mengembalikan buku populer bila sidecar mengembalikan daftar kosong.
- **Kebersihan data:** event identik dalam 600 detik hanya memperbarui timestamp; `like` dan `dislike` saling menggantikan untuk buku yang sama; maks. 100 event/sesi; sesi kedaluwarsa setelah 24 jam tanpa aktivitas; maks. 500 sesi; event dipersist ke `cache/sessions.json` sehingga restart sidecar tidak menghapus riwayat.

---

## 7. Fallback & Ketahanan

| Fitur | Bila sidecar mati / gagal | Perilaku pengguna |
| --- | --- | --- |
| `GET /books/search` | `searchBooksLexical` (pencarian lexical/trigram + ekspansi konsep lama) | Hasil tetap muncul, bentuk `searchMatch` sama |
| `GET /books/:id/similar` | `fallbackSimilar`: buku `published` lain dari kategori yang sama (urut terbaru), alasan `Buku lain dari kategori yang sama` | Daftar tetap tampil |
| `GET /recommendations/home`, `POST /recommendations/session/:id/recommend` | `popularBooks(limit)`: terlaris (pesanan berstatus `paid`/`menunggu_pengiriman`/`sedang_dikirim`/`selesai`) lalu terbaru, alasan `Populer di LPPM Store`, `events: 0` | Beranda tetap menampilkan rekomendasi populer |
| Endpoint sesi (`GET/POST/DELETE .../session...`) | Tidak ada fallback → `503 Layanan rekomendasi sedang tidak tersedia.` (timeout 8 detik juga dipetakan ke `503`; `404`/`422`/`401` diteruskan apa adanya) | Frontend mencatat sinyal secara *fire-and-forget* dan mengabaikan kegagalan; tombol Simpan/Tidak tertarik tidak berubah status |
| `POST /admin/recommendations/sync` | `503` dengan pesan error sidecar | Admin melihat pesan gagal |

Mekanisme tambahan di backend:

- `ensureCatalogueSynced()` mencoba sinkronisasi ulang maksimal tiap **30 detik** (`SYNC_RETRY_BACKOFF_MS`) sebelum menyerah dan memakai fallback.
- Semua kegagalan dicatat sebagai `[recommendations] <konteks>: <pesan>` di log backend (tanpa membocorkan token).
- Klien HTTP sidecar memakai timeout 8 detik dan header `X-Sidecar-Token` bila `RECOMMENDATION_SERVICE_TOKEN` diisi.
- Sinkronisasi katalog tidak berjalan saat `NODE_ENV=test`.

---

## 8. Integrasi Frontend

### Sinyal yang dicatat

| Sinyal | Dipicu di | Kapan |
| --- | --- | --- |
| `search` | `useProductSearchDialog` (dialog pencarian header) | Query tidak berubah selama **1200 ms** setelah hasil diterima (ketikan perantara tidak tercatat) |
| `search` | `useCatalogPage` (`/catalog?q=...` atau kata kunci diterapkan) | Setelah pencarian semantik berhasil |
| `view` | `useProductDetail` | Saat halaman detail buku selesai dimuat |
| `cart` | `useAddToCart` | Setelah `addItem` berhasil (pengguna login; tamu diarahkan ke `/login` tanpa mencatat sinyal) |
| `like` / `dislike` | Tombol **Simpan** / **Tidak tertarik** di detail buku (`useBookFeedback`) | Klik; klik pada tombol aktif menghapus sinyal tsb. (`DELETE .../events?book_id=&type=`) |

### Perilaku UI

- **Beranda (`/dashboard`)** — `ForYouSection` memanggil `GET /recommendations/home?sessionId=...&limit=8`. Subjudul berubah sesuai `events > 0` ("Dipilih dari pencarian dan buku yang baru kamu lihat, simpan, atau masukkan ke keranjang.") vs cold start. Setiap kartu menampilkan `recommendation.reason`.
- **Dialog pencarian** — saat input kosong menampilkan daftar **"Untukmu — Sesuai aktivitasmu"** (`useSessionRecommendations({ limit: 6, enabled: open && !hasQuery })`); saat mengetik memanggil `/books/search` (debounce 300 ms, limit 30) dengan salinan "relevansi semantik lintas bahasa".
- **Detail buku (`/catalog/[slug]`)** — bagian buku terkait (`fetchSimilarBooks`, limit 6) dengan alasan `Mirip dengan <judul>`; tombol **Simpan** dan **Tidak tertarik** (`aria-pressed`) saling eksklusif.
- **Etalase (`/catalog`)** — saat ada kata kunci, memanggil `/books/search` (limit 50), mengurutkan sesuai relevansi (opsi urutan `Terbaru` mempertahankan urutan relevansi), dan menampilkan baris status `Hasil paling relevan secara semantik untuk "<kata kunci>".`
- **Refresh otomatis** — `lib/shop/recommendations.ts` memiliki *change bus*: setiap sinyal yang berhasil dicatat memanggil `notifySessionChanged()` sehingga hook `useSessionRecommendations` dan `useBookFeedback` yang sedang ter-mount memuat ulang data (per tab; debounce 350 ms). Beranda, dialog, dan tombol umpan balik selalu sinkron tanpa reload.
- **Cache buku** — hasil rekomendasi/search juga di-cache ke `catalog-store` (`cacheBooks`) agar keranjang/checkout ringkasan tetap konsisten.

---

## 9. Checklist Verifikasi

Jalankan berurutan setelah instalasi atau perubahan:

**Sidecar**
- [ ] `GET http://127.0.0.1:8100/status` → `ready: true`, `backend: "onnx-local"`, `degraded: false`, `books > 0` setelah sync.
- [ ] `POST http://127.0.0.1:8100/internal/sync` dengan buku yang sama dua kali → `embedded: 0` pada panggilan kedua (cache bekerja).

**Backend** (`npm.cmd run build` wajib lulus; `npm.cmd run test:routes` butuh database nyata)
- [ ] Log start: `[recommendations] synced <n> books (...)`.
- [ ] `GET /api/v1/books/search?q=cybersecurity` → `Keamanan Siber Modern` di peringkat pertama.
- [ ] `GET /api/v1/books/search?q=artificial%20intelligence` → `Kecerdasan Buatan untuk Pemula` pertama.
- [ ] `GET /api/v1/books/:id/similar` → daftar buku lain + `recommendation.reason` `Mirip dengan ...`.
- [ ] `GET /api/v1/recommendations/home` (tanpa `sessionId`) → buku populer.
- [ ] `POST /api/v1/recommendations/session/<sid>/events` `{type:"search", query:"wawancara"}` → `201`; lalu `GET /recommendations/home?sessionId=<sid>` → alasan `Karena Anda mencari "wawancara"`.
- [ ] `like` lalu `dislike` untuk buku yang sama → event `like` tergantikan `dislike`; `DELETE .../events?book_id=<uuid>&type=dislike` menghapusnya.
- [ ] `POST /api/v1/admin/recommendations/sync` tanpa token → `401`; dengan token admin → `200`.
- [ ] Uji fallback: hentikan sidecar → `/books/search` tetap mengembalikan hasil (lexical), `/similar` mengembalikan buku sekategori, `/recommendations/home` mengembalikan buku populer; nyalakan kembali sidecar → fitur pulih dalam ≤ 30 detik.

**Frontend** (`npx next typegen && npx tsc --noEmit`, `npm.cmd run lint`, `npm.cmd run build`)
- [ ] `/dashboard` menampilkan bagian "Rekomendasi untukmu"; cold start menampilkan alasan `Populer di kalangan pembaca`.
- [ ] Cari `Interview` di dialog → `Metodologi Penelitian Kualitatif` di urutan pertama; setelah jeda, beranda/dialog "Untukmu" menampilkan alasan `Karena Anda mencari "Interview"`.
- [ ] Buka detail buku → tombol **Simpan** / **Tidak tertarik** berfungsi (klik Simpan → `Tersimpan` + `aria-pressed="true"`; klik Tidak tertarik → menggantikan Simpan; klik lagi → menghapus sinyal).
- [ ] `/catalog?q=cybersecurity` → `Keamanan Siber Modern` pertama, baris status semantik tampil; ubah ke `artificial intelligence` → `Kecerdasan Buatan untuk Pemula` pertama.
- [ ] Tambah ke keranjang (perlu login) → event `cart` tercatat di `GET /recommendations/session/<sid>`.
- [ ] Tidak ada error di konsol browser.

> Catatan: verifikasi end-to-end di lingkungan tanpa database/`.env` dilakukan memakai sidecar ONNX nyata + mock API sementara di port 8000 (di luar repo). `npm run test:routes` (suite 50 rute lama; rute rekomendasi baru belum tercakup) dan endpoint Express terhadap PostgreSQL belum dijalankan karena kredensial DB tidak tersedia. Sinyal `cart` melalui UI belum diuji karena membutuhkan login (event `cart` sudah diverifikasi lewat API sidecar).

---

## 10. Menonaktifkan / Rollback

**Menonaktifkan sementara (tanpa mengubah kode):** cukup hentikan sidecar. Backend tetap berjalan dan otomatis memakai fallback: pencarian lexical lama, buku serupa sekategori, rekomendasi populer. Frontend tetap berfungsi; bagian "Rekomendasi untukmu" menampilkan buku populer dengan alasan `Populer di LPPM Store`. Untuk menyalakan kembali: `.\run.ps1` di folder sidecar (backend pulih ≤ 30 detik atau paksa dengan `POST /admin/recommendations/sync`).

**Rollback penuh (menghapus fitur):**
1. Hentikan sidecar dan hapus folder `recommendation-service/` (tidak ada berkas lain yang bergantung padanya).
2. Backend: hapus `src/modules/recommendations/`, kembalikan `catalog.routes.ts` agar `GET /books/search` memakai `searchBooks` lexical lama (kembalikan nama `searchBooksLexical` → `searchBooks` di `semantic-search.service.ts`), hapus mount `recommendationRouter` di `src/routes/index.ts`, hapus `POST /admin/recommendations/sync` di `admin.routes.ts`, hapus `scheduleCatalogueSync()` di `admin-catalog.controller.ts` & `admin-category.controller.ts`, hapus `startRecommendationSync`/`stopRecommendationSync` di `src/index.ts`, dan hapus tiga env rekomendasi di `src/core/env.ts`. Tidak ada perubahan database yang perlu dibatalkan.
3. Frontend (di repo `LPPM_FE`): hapus `lib/shop/session.ts`, `lib/shop/recommendations.ts`, `hooks/shop/use-session-recommendations.ts`, `hooks/shop/use-session-feedback.ts`, `app/(shop)/dashboard/for-you-section.tsx`; kembalikan `app/(shop)/dashboard/page.tsx`, `hooks/shop/use-product-detail.ts`, `app/(shop)/catalog/[slug]/page.tsx`, `hooks/shop/use-catalog-page.ts`, `hooks/shop/use-product-search.ts`, `components/shop/catalog/product-search-dialog.tsx`, `hooks/shop/use-add-to-cart.ts`, `lib/shop/catalog.ts`, `components/shop/catalog/product-card.tsx`, dan `lib/types.ts` ke versi sebelum integrasi (gunakan riwayat git).

---

## 11. Troubleshooting

| Gejala | Solusi |
| --- | --- |
| Log backend `[recommendations] startup sync failed` | Sidecar belum jalan atau `RECOMMENDATION_SERVICE_URL` salah. Jalankan `.\run.ps1`, cek `GET /status`. |
| `401` dari sidecar | `SIDECAR_TOKEN` ≠ `RECOMMENDATION_SERVICE_TOKEN`. Samakan atau kosongkan keduanya untuk lokal. |
| Pencarian terasa lexical (tidak lintas bahasa) | Sidecar mati / `degraded: true`. Cek `/status`; jika `hash-fallback`, perbaiki model (lihat README sidecar). |
| Rekomendasi beranda tidak berubah setelah interaksi | Pastikan sinyal tercatat: `GET /api/v1/recommendations/session/<sid>` (sid ada di `localStorage.lppm.rec_session`). Pastikan respons `POST .../events` bukan `503`. |
| Buku yang baru diubah admin belum muncul di rekomendasi | Tunggu sinkronisasi *debounced* 1,5 detik / interval 60 detik, atau panggil `POST /api/v1/admin/recommendations/sync`. Hanya buku `published` yang disinkronkan. |
| Rekomendasi kosong padahal ada buku | Semua buku mungkin sudah disentuh di sesi tsb.; beranda otomatis fallback ke populer. Hapus sesi dengan `DELETE /api/v1/recommendations/session/<sid>`. |
| `degraded: true` di `/status` | Model ONNX gagal dimuat. Hapus `models/` dan start ulang (butuh internet), atau salin model valid ke `MODEL_DIR`. Set `ALLOW_FALLBACK=0` di produksi agar gagal keras. |
| Port 8100 terpakai | `Get-NetTCPConnection -LocalPort 8100 -State Listen \| Stop-Process -Force`, atau ubah port di `run.ps1` dan `RECOMMENDATION_SERVICE_URL`. |
| `.\setup.ps1` / `.\run.ps1` diblokir (`running scripts is disabled`) | PowerShell Execution Policy. Jalankan `powershell -ExecutionPolicy Bypass -File .\setup.ps1` lalu `powershell -ExecutionPolicy Bypass -File .\run.ps1`, atau `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. |
| Backend `npm run dev` restart terus-menerus / request kadang gagal (502/CORS) | `nodemon` mengawasi seluruh folder termasuk `recommendation-service/cache/` yang ditulis sidecar. Pastikan `nodemon.json` di root backend ada (`watch: ["src"]`), lalu restart `npm run dev`. |

---

## 12. Referensi

- [`recommendation-service/README.md`](recommendation-service/README.md) — model, setup sidecar, env, endpoint internal, cache, troubleshooting.
- [`docs/01-arsitektur.md`](docs/01-arsitektur.md) — peta modul backend (termasuk `modules/recommendations/`).
- [`docs/02-kontrak-api.md`](docs/02-kontrak-api.md) — daftar lengkap endpoint `/api/v1`.
- [`docs/04-panduan-maintenance.md`](docs/04-panduan-maintenance.md) — env backend, verifikasi, changelog.
- `LPPM_FE/docs/02-halaman-publik.md` — perilaku halaman publik & sesi rekomendasi (repo frontend).
- `LPPM_FE/docs/04-panduan-maintenance.md` — verifikasi frontend & changelog (repo frontend).
- `LPPM_FE/RECOMMENDATIONS.md` — salinan panduan ini di repo frontend.
