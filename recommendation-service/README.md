# LPPM Recommendation Service (Sidecar)

Layanan internal **FastAPI** untuk *semantic search* dan *session recommendation* **LPPM Store**. Layanan ini hanya dipanggil oleh backend Express di repo ini (`src/modules/recommendations`) melalui `RECOMMENDATION_SERVICE_URL` (default `http://127.0.0.1:8100`).

Database LPPM tetap menjadi sumber kebenaran: backend mendorong buku `published` ke `POST /internal/sync`, lalu mem-proxy hasil pencarian/kemiripan/rekomendasi ke endpoint publik `/api/v1` dengan envelope respons yang sama seperti modul lain. Sidecar tidak pernah terhubung langsung ke PostgreSQL/Supabase.

Panduan integrasi lengkap (arsitektur, endpoint publik, env backend, checklist verifikasi) ada di [`../RECOMMENDATIONS.md`](../RECOMMENDATIONS.md).

## Model & Cara Kerja

- **Model:** [`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) — 384 dimensi, 50+ bahasa (cocok untuk query bahasa Inggris atas buku berbahasa Indonesia dan sebaliknya).
- **Runtime lokal:** menjalankan ekspor ONNX terkuantisasi `model_quint8_avx2.onnx` (±118 MB) + `tokenizer.json` dengan `onnxruntime` + `tokenizers` di CPU. **Tanpa PyTorch, tanpa token Hugging Face, tanpa jaringan setelah unduhan pertama.**
- **Satu ruang vektor untuk buku dan query:** dokumen buku di-embed dari teks `judul`, `kategori`, `kataKunci`, `penulis`, dan `deskripsi` (urutan itu agar bagian paling identik tetap masuk batas 128 token model). Query pencarian dan query sesi di-embed dengan model yang sama.
- **Hybrid search:** `skor = SEMANTIC_WEIGHT × cosine + (1 − SEMANTIC_WEIGHT) × lexical overlap` (default `0.75` / `0.25`).
- **Buku serupa:** *nearest neighbour* cosine dari vektor buku sumber.
- **Rekomendasi sesi:** profil vektor berbobot dari query pencarian dan buku yang dilihat/disimpan/dimasukkan keranjang/tidak disukai, dengan peluruhan eksponensial dan MMR untuk keragaman (detail di bawah).

## Prasyarat

- **Python 3.11+** (diuji pada Python 3.12), `pip` tersedia.
- **±150 MB ruang disk** untuk model di folder `models/` (diunduh otomatis oleh `setup.ps1`, atau saat start pertama).
- **PowerShell** (Windows) untuk skrip `setup.ps1` / `run.ps1`. Di shell lain jalankan perintah manual di bawah.

## Menjalankan

```powershell
cd recommendation-service
.\setup.ps1   # sekali saja: buat .venv, pasang requirements.txt, unduh model ke .\models
.\run.ps1     # jalankan uvicorn di http://127.0.0.1:8100
```

- `setup.ps1` membuat `.venv`, menjalankan `pip install -r requirements.txt`, lalu menjalankan `download_model.py` untuk mengunduh `model_quint8_avx2.onnx` + `tokenizer.json` ke `./models` dan memverifikasi model bisa dimuat. Folder `models/`, `.venv/`, dan `cache/` ada di dalam `recommendation-service/` dan sudah masuk `.gitignore` (tidak di-commit).
- `run.ps1` menjalankan `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100`.
- Jika model sudah ada di `./models`, `setup.ps1` / `download_model.py` memakai ulang berkas tersebut tanpa mengunduh ulang. Start pertama tanpa `setup.ps1` juga akan mengunduh model otomatis.
- Verifikasi: `Invoke-RestMethod http://127.0.0.1:8100/status` → `ready: true`, `backend: "onnx-local"`, `degraded: false`.

Perintah manual (tanpa skrip):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_model.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

## Konfigurasi (`.env`)

Salin `.env.example` menjadi `.env` bila ingin mengubah default. Semua nilai default sudah bekerja tanpa `.env`. Path relatif (`MODEL_DIR`, `CACHE_DIR`) dihitung dari folder `recommendation-service/`; path absolut juga diterima.

| Variabel | Default | Keterangan |
| --- | --- | --- |
| `EMBEDDING_BACKEND` | `auto` | `auto` / `local` / `onnx` → model ONNX lokal (disarankan). `hf` → Hugging Face Inference API (butuh `HF_TOKEN`). `hash` → fallback kata kunci offline (untuk tes; bukan semantik). |
| `EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | ID model Hugging Face untuk unduhan model & nama backend `hf`. |
| `MODEL_DIR` | `models` | Folder tempat `model_quint8_avx2.onnx` + `tokenizer.json` disimpan/dibaca. |
| `ONNX_MODEL_FILE` | `model_quint8_avx2.onnx` | Nama berkas ONNX di dalam `MODEL_DIR`. |
| `EMBED_BATCH_SIZE` | `32` | Ukuran batch saat embedding katalog/query (backend `hf`). |
| `EMBED_TIMEOUT_SECONDS` | `60` | Timeout request ke Hugging Face (backend `hf`). |
| `HF_TOKEN` | *(kosong)* | Hanya untuk `EMBEDDING_BACKEND=hf` (alias: `HUGGINGFACEHUB_API_TOKEN`). |
| `HF_ENDPOINT` | `https://router.huggingface.co/hf-inference/models` | Base URL Inference API (backend `hf`). |
| `CACHE_DIR` | `cache` | Folder snapshot katalog, cache embedding, dan sesi. |
| `SEMANTIC_WEIGHT` | `0.75` | Porsi skor semantik pada hybrid search (`0`–`1`); sisanya lexical overlap. |
| `ALLOW_FALLBACK` | `1` | `1` → jika backend embedding gagal saat start, turun ke `hash-fallback` dan lapor `degraded: true` di `/status`. `0` → gagal keras (disarankan untuk produksi). |
| `SESSION_TTL_HOURS` | `24` | Umur sesi tanpa aktivitas sebelum dibersihkan. |
| `RECENCY_HALF_LIFE_MINUTES` | `30` | Waktu paruh peluruhan bobot event sesi (30 menit → event 30 menit lalu berbobot setengahnya). |
| `SESSION_MAX_EVENTS` | `100` | Maksimum event yang disimpan per sesi (event terlama dibuang). |
| `SIDECAR_TOKEN` | *(kosong)* | Opsional. Bila diisi, semua rute selain `/health` mewajibkan header `X-Sidecar-Token` yang sama. Isi nilai yang sama di `RECOMMENDATION_SERVICE_TOKEN` backend. |

Variabel backend Express yang terkait (lihat `src/core/env.ts`):

| Variabel | Default | Keterangan |
| --- | --- | --- |
| `RECOMMENDATION_SERVICE_URL` | `http://127.0.0.1:8100` | Alamat sidecar. |
| `RECOMMENDATION_SERVICE_TOKEN` | *(kosong)* | Dikirim sebagai `X-Sidecar-Token` bila diisi. |
| `RECOMMENDATION_SYNC_INTERVAL_MS` | `60000` | Interval sinkronisasi katalog berkala (ms). |

## Sinkronisasi Katalog

1. Saat backend start, `startRecommendationSync()` memanggil `POST /internal/sync` dengan seluruh buku `published` (judul, slug, deskripsi, penulis, daftar penulis, kategori, kata kunci, tahun terbit, ISBN, harga, cover, dan `popularity` = total unit pesanan `paid`).
2. Setiap `RECOMMENDATION_SYNC_INTERVAL_MS` backend mengulang sinkronisasi sebagai jaring pengaman.
3. Setelah mutasi admin pada buku/kategori (buat/ubah/hapus/ubah status/diskon massal/bulk delete kategori), backend menjadwalkan sinkronisasi *debounced* `1,5 detik` (`scheduleCatalogueSync()`).
4. Admin dapat memaksa sinkronisasi lewat `POST /api/v1/admin/recommendations/sync` (wajib token admin).
5. Sidecar menyimpan snapshot buku terakhir ke `cache/catalogue.json` dan memuatnya saat start, sehingga restart tidak membutuhkan sinkronisasi ulang. Embedding di-cache berdasarkan teks dokumen (`cache/embeddings.json`), jadi buku yang tidak berubah tidak di-embed ulang.

Jika sidecar mati, backend tetap berjalan: `ensureCatalogueSynced()` mencoba ulang maksimal tiap 30 detik dan setiap fitur memakai fallback (lihat [`../RECOMMENDATIONS.md`](../RECOMMENDATIONS.md)).

## Endpoint Internal

Semua rute berada di bawah `api = APIRouter(dependencies=[Depends(require_token)])` kecuali `GET /health`. Bila `SIDECAR_TOKEN` diisi, sertakan header `X-Sidecar-Token`. `session_id` wajib cocok `^[A-Za-z0-9_-]{6,64}$` (selain itu `422`).

| Metode & Path | Body / Query | Respons |
| --- | --- | --- |
| `GET /health` | — | `{ ready, books }` (tanpa token; untuk health check) |
| `GET /status` | — | `{ ready, books, dimensions, backend, model, degraded, message, semantic_weight, last_sync }` |
| `POST /internal/sync` | `{ books: [SidecarBook, ...] }` | `{ count, embedded, cached, last_sync }`; `422` bila buku tidak valid, `502` bila embedding gagal |
| `GET /search` | `q` (maks. 300), `genre?`, `limit` (1–50, default 12), `hybrid` (default `true`) | `{ count, query, hybrid, results: [Hit, ...] }` |
| `GET /similar/{book_id}` | `genre?`, `limit` (1–20, default 6) | `{ count, results: [Hit, ...] }`; `404` bila `book_id` tidak dikenal |
| `GET /sessions/{session_id}` | — | `{ session_id, events: [Event, ...] }` |
| `POST /sessions/{session_id}/events` | `{ type, book_id?, query? }` | `{ session_id, events }` (daftar event terbaru); `422` tipe/field salah, `404` buku tidak dikenal |
| `DELETE /sessions/{session_id}/events/{event_id}` | — | `{ session_id, events }` |
| `DELETE /sessions/{session_id}/events` | `book_id`, `type?` | `{ session_id, events }` — hapus semua event buku tsb. (opsional per tipe) |
| `DELETE /sessions/{session_id}` | — | `{ session_id, events: [] }` |
| `POST /sessions/{session_id}/recommend` | `{ limit (1–20, default 8), genre?, diversify (default true) }` | `{ count, session_id, events, results: [Hit, ...] }` |

Bentuk data:

```jsonc
// Hit
{
  "book_id": "uuid-buku",
  "score": 0.7123,
  "semantic": 0.6541,
  "lexical": 0.75,
  "reason": "Karena Anda mencari \"wawancara\"", // atau "Mirip dengan ...", "Populer di kalangan pembaca"
  "matched_in": ["judul", "deskripsi"],          // hanya pencarian hybrid
  "matched_terms": ["wawancara"]                 // kosong = murni semantik
}

// Event
{
  "id": "a1b2c3d4e5",
  "type": "search",            // search | view | cart | like | dislike
  "timestamp": 1797752687.616, // epoch detik (server-side)
  "book_id": null,
  "query": "wawancara"
}
```

`SidecarBook` yang dikirim backend: `{ id, slug?, judul, deskripsi, penulis, daftarPenulis[], kategori, kataKunci[], tahunTerbit?, isbn?, harga, coverUrl?, popularity }`.

## Logika Rekomendasi Sesi

- **Event:** `search` (menyimpan `query`), `view`, `cart`, `like`, `dislike` (menyimpan `book_id`). Timestamp selalu dari sisi server.
- **Bobot sinyal:** `search 0.75`, `view 1.0`, `cart 1.3`, `like 1.6`, `dislike −1.4`.
- **Peluruhan recency:** `bobot × 0.5^(umur / half_life)` dengan `half_life = RECENCY_HALF_LIFE_MINUTES` (default 30 menit).
- **Profil:** jumlah berbobot vektor query pencarian dan vektor buku yang berinteraksi, dinormalisasi L2, lalu dicocokkan cosine ke seluruh katalog.
- **Eksklusi:** semua buku yang pernah disentuh di sesi (view/cart/like/dislike) tidak direkomendasikan lagi.
- **Keragaman:** MMR dengan `diversity = 0.25` (`0.75 × relevansi − 0.25 × redundansi`) bila `diversify: true`.
- **Fallback:** jika belum ada sinyal positif atau profil nol, kembalikan buku populer (diurutkan `popularity`, `year`) di luar buku yang sudah disentuh.
- **Dedupe & batas:** event identik dalam 600 detik hanya memperbarui timestamp; `like` dan `dislike` saling menggantikan untuk buku yang sama; maks. `SESSION_MAX_EVENTS` event per sesi; sesi kedaluwarsa setelah `SESSION_TTL_HOURS`; maks. 500 sesi (yang terlama dibuang).
- **Alasan (bahasa Indonesia):** `Karena Anda mencari "..."`, `Karena Anda menyimpan <judul>`, `Karena Anda menambahkan <judul> ke keranjang`, `Karena Anda melihat <judul>`, `Mirip dengan <judul>`, `Populer di kalangan pembaca`. Dislike tidak pernah dijadikan alasan.

## Berkas Cache (`cache/`)

| Berkas | Isi |
| --- | --- |
| `cache/catalogue.json` | Snapshot `SidecarBook[]` terakhir dari `/internal/sync`; dimuat saat start. |
| `cache/embeddings.json` | Cache vektor per teks dokumen/query, dikunci oleh model (`model@384`). |
| `cache/sessions.json` | Event sesi per `session_id` (bertahan setelah restart). |

Folder `cache/`, `models/`, `.venv/`, `.env`, dan `__pycache__/` sudah masuk `.gitignore` — jangan di-commit.

## Peta Berkas

| Berkas | Tanggung jawab |
| --- | --- |
| `app/main.py` | Aplikasi FastAPI, lifespan (muat model + snapshot + sesi), seluruh rute, validasi `session_id`, cek token. |
| `app/config.py` | `Settings` dari environment / `.env`. |
| `app/embeddings.py` | `OnnxEmbedder` (unduh model + mean pooling), `HfApiEmbedder`, `HashEmbedder`, `EmbeddingCache`, `create_embedder`. |
| `app/catalog.py` | Model `Book` (`from_lppm`), `document_text()`, indeks lexical, matriks vektor `Catalog`. |
| `app/recommend.py` | `search` (hybrid), `similar_books`, `popular`, `recommend_from_session`, `EVENT_WEIGHTS`, MMR, alasan. |
| `app/sessions.py` | `SessionStore`: event log per sesi, TTL, dedupe, batas ukuran, persistensi JSON. |
| `setup.ps1`, `run.ps1`, `download_model.py` | Setup `.venv` + dependensi + unduh/verifikasi model, dan menjalankan uvicorn di `127.0.0.1:8100`. |
| `requirements.txt` | `fastapi`, `uvicorn[standard]`, `httpx`, `numpy`, `python-dotenv`, `onnxruntime`, `tokenizers`, `pytest`. |

## Troubleshooting

| Gejala | Penyebab & solusi |
| --- | --- |
| `run.ps1` → "No .venv found" | Jalankan `.\setup.ps1` terlebih dahulu. |
| `GET /status` → `ready: false` | Model masih diunduh/dimuat saat start; tunggu, lalu cek log uvicorn. |
| `degraded: true`, `backend: "hash-fallback"` | Backend ONNX gagal dimuat (model rusak/tidak bisa diunduh). Cek `message` di `/status`, hapus `models/` lalu start ulang, atau salin model yang valid ke `MODEL_DIR`. Jangan pakai mode ini untuk produksi. |
| Unduhan model gagal / offline | Salin `model_quint8_avx2.onnx` + `tokenizer.json` dari mesin lain ke `recommendation-service/models/` (atau folder `MODEL_DIR`), lalu jalankan ulang `.\setup.ps1` / `.\run.ps1`. |
| `.\setup.ps1` / `.\run.ps1` diblokir (`running scripts is disabled`) | PowerShell Execution Policy. Jalankan `powershell -ExecutionPolicy Bypass -File .\setup.ps1` lalu `powershell -ExecutionPolicy Bypass -File .\run.ps1`, atau `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. |
| `401 Invalid or missing sidecar token` | `SIDECAR_TOKEN` diisi tetapi header `X-Sidecar-Token` tidak cocok; samakan dengan `RECOMMENDATION_SERVICE_TOKEN` di backend. |
| `422` pada `/internal/sync` | Payload buku tidak valid (mis. field wajib kosong). Cek log backend `[recommendations]`. |
| Backend log "Layanan rekomendasi sedang tidak tersedia" | Sidecar belum jalan / port salah. Jalankan `.\run.ps1` dan cocokkan `RECOMMENDATION_SERVICE_URL`. |
| `Address already in use` (port 8100) | Hentikan proses lain di port 8100: `Get-NetTCPConnection -LocalPort 8100 -State Listen \| Stop-Process -Force`. |
| Pencarian terasa lambat setelah sync | Embedding buku baru berjalan saat sync (hanya buku baru/berubah yang di-embed); sinkronisasi berikutnya memakai cache. |
| Sesi hilang setelah restart | Pastikan folder `cache/` dapat ditulis; event disimpan ke `cache/sessions.json`. |

## Catatan Keamanan

- Sidecar adalah layanan **internal**: bind ke `127.0.0.1` (atau jaringan privat) dan jangan diekspos ke publik. Semua akses publik melewati backend Express yang memvalidasi Zod dan envelope `/api/v1`.
- Untuk deployment multi-host, isi `SIDECAR_TOKEN` di kedua sisi dan batasi akses jaringan ke host backend saja.
- Sidecar tidak menyimpan data pribadi: hanya ID sesi anonim acak dari `localStorage` browser (`lppm.rec_session`), query pencarian, dan ID buku.
