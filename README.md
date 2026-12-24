# LPPM Store — Blueprint Backend

Dokumentasi arsitektur, tech stack, kontrak API, dan panduan perawatan backend **LPPM Store (UPNVJ Press)** di dalam repo `LPPM-BE`. Baca juga [aturan agent](AGENTS.md) sebelum mengubah kode.

## Indeks Dokumentasi (`docs/`)

| Dokumen | Fokus Bahasan |
| --- | --- |
| [docs/01-arsitektur.md](docs/01-arsitektur.md) | Tech stack, alur request HTTP end-to-end, dan peta folder `src/` (`core/`, `db/`, `routes/`, `modules/`) |
| [docs/02-kontrak-api.md](docs/02-kontrak-api.md) | Prefix `/api/v1`, format respons, siklus status domain, contoh payload, dan daftar endpoint (50 route teruji) |
| [docs/03-database-dan-storage.md](docs/03-database-dan-storage.md) | ERD 21 tabel PostgreSQL (`src/db/schema.ts`), RLS `backend_only_deny_client`, indeks `pg_trgm`, bucket Storage, dan benchmark DB |
| [docs/04-panduan-maintenance.md](docs/04-panduan-maintenance.md) | Konfigurasi `.env`, perintah verifikasi wajib, checklist PR/perubahan, dan changelog |

> **Fitur rekomendasi:** semantic search lintas bahasa, buku serupa, dan rekomendasi sesi berjalan di atas sidecar FastAPI [`recommendation-service`](recommendation-service/README.md) (model `paraphrase-multilingual-MiniLM-L12-v2` via ONNX lokal). Panduan integrasi, env, endpoint, fallback, dan rollback ada di [`RECOMMENDATIONS.md`](RECOMMENDATIONS.md).

## Tech Stack Ringkas

- **API Server:** Node.js `20+`, Express `5.2.1`, TypeScript `5.9.3`, Zod `4.3.6`
- **Database & Storage:** PostgreSQL `17.11` (Supabase `ap-southeast-2`), Drizzle ORM `0.45.4`, `postgres.js` (`max = 8/10`, `prepare: false`), Supabase Storage (`pengajuan-media`, `produk-media`)
- **Rekomendasi:** sidecar FastAPI `recommendation-service` (`onnxruntime` + `tokenizers`, `127.0.0.1:8100`) untuk hybrid semantic search, buku serupa, dan rekomendasi sesi; fallback lexical/kategori/populer tetap di Express
- **Keamanan & Performa:** `jsonwebtoken`, `bcryptjs`, `helmet`, `cors`, `authUserCache` TTL `60s`, query paralel `Promise.all`, GIN `pg_trgm`

## Menjalankan & Memverifikasi Secara Cepat

1. Jalankan `npm ci` dan siapkan `.env` (rincian variabel ada di [docs/04-panduan-maintenance.md](docs/04-panduan-maintenance.md)).
2. (Opsional, untuk fitur rekomendasi penuh) Jalankan sidecar di terminal terpisah: `cd recommendation-service`, `.\setup.ps1`, lalu `.\run.ps1` (`http://127.0.0.1:8100`). Tanpa sidecar, backend tetap jalan dengan fallback lexical/kategori/populer.
3. Jalankan `npm run dev` untuk development atau `npm run build` lalu `npm run start` untuk runtime terkompilasi pada port `8001`.
4. Periksa health check: `GET http://localhost:8001/api/v1/health`.
5. Jalankan suite integrasi route: `npm run test:routes` (`50` route unik `/api/v1` dalam transaksi rollback DB nyata; rute rekomendasi baru belum tercakup suite ini).
