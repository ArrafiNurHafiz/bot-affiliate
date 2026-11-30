# agents.md — src/scheduler

## Peran Folder
Job periodik APScheduler untuk mengeksekusi publish post yang sudah jatuh tempo (`SCHEDULED`), sinkronisasi Threads Insights, dan auto-refresh token Threads.

## Scope
- **Boleh:** Orkestrasi job `run_due_posts()`, `run_insights_sync()`, `run_token_refresh()`, pembentukan signed media URL, dan notifikasi status via `notify_fn`.
- **Dilarang:** Mendefinisikan route FastAPI atau handler Telegram langsung; memblokir event loop dengan I/O sinkron.

## Dokumen Rujukan
- `/home/arrafi/RAFI/agent.md`
- `PRD.md` (FR-005, FR-008, FR-009)
- `docs/arsitektur/arsitektur.json` (modul `scheduler`)

## Interface
- `run_due_posts(post_repo, token_repo, threads_client, settings, notify_fn)` — mempublikasikan post `SCHEDULED` yang sudah melewati `scheduled_at_utc`.
- `run_insights_sync(insights_repo, token_repo, threads_client, settings)` — menarik metrik performa post terbaru ke `insights_history`.
- `run_token_refresh(token_repo, threads_client, settings, notify_fn)` — me-refresh long-lived token sebelum kedaluwarsa.

## Aturan Lokal
- Jika publish gagal, ubah status post ke `FAILED` dan beri tahu user melalui `notify_fn` tanpa mematikan loop scheduler.
- Gunakan `sign_media_token` dari `src/media_server` untuk membentuk URL HTTPS media sementara saat publish foto/video.

## Validasi Lokal
```bash
PYTHONPATH=. ./.venv/bin/pytest -v tests/test_scheduler.py
```

## Agent Tetangga
| Agent | Folder | Hubungan | Delegasi |
| --- | --- | --- | --- |
| db | `src/db` | Menggunakan repository | Ambil post jatuh tempo, simpan insights & token |
| threads | `src/threads` | Menggunakan `ThreadsClient` | Publish ke Threads, tarik insights, refresh token |
| media_server | `src/media_server` | Menggunakan `sign_media_token()` | Generate signed URL untuk media |
| bot | `src/bot` | Memanggil `notify_fn` | Kirim notifikasi sukses/gagal ke user |

## Catatan Sinkronisasi
- 2026-11-28 — Sinkron dengan `PRD.md@v1.0` dan `docs/arsitektur/arsitektur.json` (`1.0.0`).
