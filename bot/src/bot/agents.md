# agents.md — src/bot

## Peran Folder
Antarmuka Telegram Bot (aiogram 3.x): autentikasi whitelist single-user, penerimaan materi (`/newpost`, dokumen, foto/video), dan tombol approval interaktif.

## Scope
- **Boleh:** Handler command/callback Telegram, FSM state (`NewPostState`), middleware whitelist user ID, format pesan preview & inline keyboard.
- **Dilarang:** Menulis query SQL mentah langsung, memanggil API AI/Threads secara langsung, atau menyimpan token/secret di kode.

## Dokumen Rujukan
- `/home/arrafi/RAFI/agent.md`
- `PRD.md` (FR-001, FR-002, FR-007)
- `docs/arsitektur/arsitektur.json` (modul `bot`)

## Interface
- `create_router(pipeline, post_repo, media_dir)` — mendaftarkan handler `/start`, `/newpost`, `/queue`, `/cancel`, upload media, dan callback approval.
- `WhitelistMiddleware`, `is_authorized_user()` — memblokir user di luar `TELEGRAM_ALLOWED_USER_ID`.
- `build_preview_keyboard()`, `format_preview_message()`, `parse_wib_time_input()`, `NewPostState`.

## Aturan Lokal
- Semua handler dan callback wajib melewati `WhitelistMiddleware`.
- Validasi input jam manual mengikuti format WIB (`YYYY-MM-DD HH:MM`) lalu konversi ke UTC ISO.
- Download file media disimpan di bawah `media_dir` yang dikonfigurasi.

## Validasi Lokal
```bash
PYTHONPATH=. ./.venv/bin/pytest -v tests/test_bot.py
```

## Agent Tetangga
| Agent | Folder | Hubungan | Delegasi |
| --- | --- | --- | --- |
| pipeline | `src/pipeline` | Memanggil `process_submission()` & `regenerate_caption()` | Pemrosesan materi & AI draft |
| db | `src/db` | Menggunakan `PostRepository` | Baca/ubah status & jadwal post |
| scheduler | `src/scheduler` | Menerima callback `notify_fn` | Kirim notifikasi hasil publish |

## Catatan Sinkronisasi
- 2026-11-28 — Sinkron dengan `PRD.md@v1.0` dan `docs/arsitektur/arsitektur.json` (`1.0.0`).
