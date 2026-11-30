# agents.md — src/ai

## Peran Folder
Adapter AI untuk analisis visual media (`VisionAnalyzer`) dan pembuatan draf caption Threads + rekomendasi jam upload WIB (`NousCopywriter`).

## Scope
- **Boleh:** Client HTTP async ke endpoint OpenAI-compatible (Vision & Nous Hermes), konstruksi prompt, parsing & validasi output draf.
- **Dilarang:** Akses langsung ke SQLite, Telegram Bot, atau Threads Graph API; hardcode API key.

## Dokumen Rujukan
- `/home/arrafi/RAFI/agent.md`
- `PRD.md` (FR-004, FR-006)
- `docs/arsitektur/arsitektur.json` (modul `ai`, `ADR-003`)

## Interface
- `VisionAnalyzer.analyze_images(...)` — menganalisis foto atau keyframe video menjadi ringkasan visual; melempar `VisionAnalysisError` saat gagal.
- `NousCopywriter.generate_draft(...)` — menghasilkan `CopywriterDraft` (caption `<= 500` karakter + rekomendasi waktu upload WIB); melempar `CopywriterError` saat gagal.

## Aturan Lokal
- Caption hasil copywriter wajib divalidasi panjangnya (`<= 500` karakter sesuai batas Threads).
- Gunakan `httpx.AsyncClient` dengan timeout yang jelas dan error handling eksplisit.
- Tangani ketiadaan `VISION_API_KEY` secara aman (graceful skip/fallback di pemanggil).

## Validasi Lokal
```bash
PYTHONPATH=. ./.venv/bin/pytest -v tests/test_ai.py
```

## Agent Tetangga
| Agent | Folder | Hubungan | Delegasi |
| --- | --- | --- | --- |
| pipeline | `src/pipeline` | Dipanggil saat membuat/regenerate draf | Analisis visual & copywriting caption |

## Catatan Sinkronisasi
- 2026-11-28 — Sinkron dengan `PRD.md@v1.0` dan `docs/arsitektur/arsitektur.json` (`1.0.0`).
