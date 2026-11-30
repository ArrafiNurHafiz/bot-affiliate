# agents.md — src/media_server

## Peran Folder
Server FastAPI minimal untuk menyajikan file media lokal lewat temporary signed HTTPS URL bagi server Meta saat publish, serta endpoint callback OAuth Threads.

## Scope
- **Boleh:** Pembuatan & verifikasi HMAC signed token (`signing.py`), endpoint `/media/{post_id}`, `/oauth/threads/callback`, dan `/health`.
- **Dilarang:** Menyajikan direktori file tanpa token bertanda tangan (signed token) atau mengekspos path traversal di luar `MEDIA_DIR`.

## Dokumen Rujukan
- `/home/arrafi/RAFI/agent.md`
- `PRD.md` (FR-008)
- `docs/arsitektur/arsitektur.json` (modul `media_server`, `ADR-002`)

## Interface
- `create_fastapi_app(settings, post_repo, on_oauth_code)` — membuat instance aplikasi FastAPI.
- `sign_media_token(post_id, secret, ttl_seconds)` — membuat token HMAC dengan masa berlaku terbatas.
- `verify_media_token(token, post_id, secret)` — memvalidasi signature dan expiry; melempar `InvalidMediaTokenError` jika tidak valid.

## Aturan Lokal
- Semua akses `/media/{post_id}` wajib lolos verifikasi HMAC token dan cek keberadaan file di dalam `MEDIA_DIR`.
- Gunakan perbandingan konstan (`hmac.compare_digest`) saat verifikasi signature.

## Validasi Lokal
```bash
PYTHONPATH=. ./.venv/bin/pytest -v tests/test_media_server.py
```

## Agent Tetangga
| Agent | Folder | Hubungan | Delegasi |
| --- | --- | --- | --- |
| db | `src/db` | Menggunakan `PostRepository` | Lookup `media_path` berdasarkan `post_id` |
| scheduler | `src/scheduler` | Menggunakan `sign_media_token()` | Membentuk `PUBLIC_BASE_URL` media saat publish |

## Catatan Sinkronisasi
- 2026-11-28 — Sinkron dengan `PRD.md@v1.0` dan `docs/arsitektur/arsitektur.json` (`1.0.0`).
