# agents.md — src/threads

## Peran Folder
Client async untuk Meta Threads Graph API: pertukaran & refresh long-lived token, pembuatan media container, polling status container, publish post, dan penarikan Insights.

## Scope
- **Boleh:** Request HTTP ke Threads Graph API (`httpx.AsyncClient`), polling status container media, parsing response & error API.
- **Dilarang:** Menyimpan state ke SQLite secara langsung, menjalankan scheduler, atau me-log `access_token` mentah.

## Dokumen Rujukan
- `/home/arrafi/RAFI/agent.md`
- `PRD.md` (FR-005, FR-008, FR-009)
- `docs/arsitektur/arsitektur.json` (modul `threads`, `ADR-002`)
- `docs/setup_threads_api.md`

## Interface
- `ThreadsClient` — method `exchange_code_for_long_lived_token()`, `refresh_long_lived_token()`, `create_container()`, `get_container_status()`, `publish_container()`, `publish_post()`, `fetch_user_threads()`, `fetch_thread_insights()`.
- `ThreadsAPIError` — exception terstruktur untuk kegagalan HTTP/Graph API.

## Aturan Lokal
- Semua request menggunakan `httpx.AsyncClient` yang di-inject.
- Polling status container memiliki batas percobaan/timeout yang jelas sebelum melempar `ThreadsAPIError`.
- Jangan sertakan token sensitif dalam pesan exception atau log.

## Validasi Lokal
```bash
PYTHONPATH=. ./.venv/bin/pytest -v tests/test_threads.py
```

## Agent Tetangga
| Agent | Folder | Hubungan | Delegasi |
| --- | --- | --- | --- |
| scheduler | `src/scheduler` | Dipanggil oleh job periodik | Publish post, sync insights, refresh token |

## Catatan Sinkronisasi
- 2026-11-28 — Sinkron dengan `PRD.md@v1.0` dan `docs/arsitektur/arsitektur.json` (`1.0.0`).
