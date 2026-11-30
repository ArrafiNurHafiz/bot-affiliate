# agents.md — src/db

## Peran Folder
Lapisan persistensi SQLite: inisialisasi skema tabel dan repository untuk `posts`, `insights_history`, dan `auth_tokens`.

## Scope
- **Boleh:** Definisi skema SQLite (`init_db`), query terparameter pada repository, migrasi/indeks tabel lokal.
- **Dilarang:** Logika bisnis AI/pipeline, pemanggilan HTTP eksternal, atau logging nilai `access_token` mentah.

## Dokumen Rujukan
- `/home/arrafi/RAFI/agent.md`
- `PRD.md` (FR-002, FR-005, FR-007, FR-008, FR-009)
- `docs/arsitektur/arsitektur.json` (modul `db`)

## Interface
- `init_db(db_path)` — inisialisasi koneksi SQLite, WAL mode, dan tabel `posts`, `insights_history`, `auth_tokens`.
- `PostRepository` — CRUD dan transisi status post (`DRAFT`, `PENDING_APPROVAL`, `SCHEDULED`, `PUBLISHED`, `FAILED`, `CANCELLED`).
- `InsightsRepository` — simpan & agregasi metrik historis Threads.
- `TokenRepository` — simpan, baca, dan update long-lived token.

## Aturan Lokal
- Selalu gunakan parameterized query (`?`) untuk mencegah SQL injection.
- Simpan seluruh timestamp dalam format UTC ISO-8601.
- Pastikan indeks tersedia untuk kolom query utama (`status`, `scheduled_at_utc`).

## Validasi Lokal
```bash
PYTHONPATH=. ./.venv/bin/pytest -v tests/test_db.py
```

## Agent Tetangga
| Agent | Folder | Hubungan | Delegasi |
| --- | --- | --- | --- |
| bot | `src/bot` | Dipanggil oleh handler Telegram | Baca antrean & update status approval |
| pipeline | `src/pipeline` | Dipanggil saat proses draf | Simpan draf & baca agregasi insights |
| media_server | `src/media_server` | Dipanggil saat verifikasi media | Cek kepemilikan/status media |
| scheduler | `src/scheduler` | Dipanggil oleh job periodik | Ambil post jatuh tempo & token aktif |

## Catatan Sinkronisasi
- 2026-11-28 — Sinkron dengan `PRD.md@v1.0` dan `docs/arsitektur/arsitektur.json` (`1.0.0`).
