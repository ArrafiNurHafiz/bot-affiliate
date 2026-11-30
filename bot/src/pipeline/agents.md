# agents.md — src/pipeline

## Peran Folder
Orkestrasi alur konten end-to-end: input mentah -> ekstraksi dokumen/video -> analisis visual -> konteks `insights_history` -> draf Nous Hermes -> simpan post.

## Scope
- **Boleh:** Koordinasi `extractors`, `ai`, dan `db`, konversi waktu WIB ke UTC (`wib_str_to_utc_iso`), serta manajemen file frame sementara.
- **Dilarang:** Mengelola UI/handler Telegram secara langsung atau memanggil Threads Graph API untuk publish.

## Dokumen Rujukan
- `/home/arrafi/RAFI/agent.md`
- `PRD.md` (FR-003, FR-004, FR-005, FR-006)
- `docs/arsitektur/arsitektur.json` (modul `pipeline`)

## Interface
- `ContentPipeline.process_submission(...)` — memproses materi baru menjadi post `PENDING_APPROVAL` dengan caption & rekomendasi jadwal.
- `ContentPipeline.regenerate_caption(...)` — membuat ulang caption untuk post yang sudah ada.
- `wib_str_to_utc_iso(wib_str)` — mengonversi string waktu WIB (`Asia/Jakarta`) ke UTC ISO-8601.

## Aturan Lokal
- Pastikan file keyframe sementara di `frames_temp_dir` dibersihkan setelah analisis visual selesai.
- Sertakan ringkasan performa dari `InsightsRepository` ke prompt copywriter bila tersedia.

## Validasi Lokal
```bash
PYTHONPATH=. ./.venv/bin/pytest -v tests/test_pipeline.py
```

## Agent Tetangga
| Agent | Folder | Hubungan | Delegasi |
| --- | --- | --- | --- |
| bot | `src/bot` | Dipanggil oleh handler Telegram | Proses submission & regenerate |
| extractors | `src/extractors` | Memanggil ekstraktor | Ekstrak teks dokumen & frame video |
| ai | `src/ai` | Memanggil Vision & Copywriter | Analisis visual & generate draf |
| db | `src/db` | Memanggil `PostRepository` & `InsightsRepository` | Simpan draf & baca insights |

## Catatan Sinkronisasi
- 2026-11-28 — Sinkron dengan `PRD.md@v1.0` dan `docs/arsitektur/arsitektur.json` (`1.0.0`).
