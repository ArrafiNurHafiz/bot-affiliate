# agents.md — src/extractors

## Peran Folder
Ekstraksi konten mentah dari file dokumen (PDF/DOCX) menjadi teks bersih dan ekstraksi keyframe gambar dari video menggunakan `ffmpeg`.

## Scope
- **Boleh:** Parsing `.pdf` (`pypdf`), `.docx` (`python-docx`), dan eksekusi subprocess `ffmpeg` untuk frame video.
- **Dilarang:** Memanggil API LLM/Threads, menyentuh database, atau mengeksekusi shell string mentah tanpa argumen list.

## Dokumen Rujukan
- `/home/arrafi/RAFI/agent.md`
- `PRD.md` (FR-003, FR-004)
- `docs/arsitektur/arsitektur.json` (modul `extractors`)

## Interface
- `extract_document_text(file_path)` — mengembalikan teks dari file PDF atau DOCX; melempar `DocumentExtractionError` jika format tidak didukung atau gagal baca.
- `extract_video_keyframes(video_path, output_dir, ...)` — mengekstrak keyframe gambar via `ffmpeg`; melempar `VideoExtractionError` jika gagal.

## Aturan Lokal
- Gunakan `subprocess` dengan daftar argumen eksplisit (bukan `shell=True`) saat memanggil `ffmpeg`.
- Validasi ekstensi dan keberadaan file sebelum ekstraksi.
- Bersihkan atau batasi output keyframe sesuai kebutuhan `VisionAnalyzer`.

## Validasi Lokal
```bash
PYTHONPATH=. ./.venv/bin/pytest -v tests/test_extractors.py
```

## Agent Tetangga
| Agent | Folder | Hubungan | Delegasi |
| --- | --- | --- | --- |
| pipeline | `src/pipeline` | Dipanggil pada tahap awal | Ekstraksi teks dokumen & frame video |

## Catatan Sinkronisasi
- 2026-11-28 — Sinkron dengan `PRD.md@v1.0` dan `docs/arsitektur/arsitektur.json` (`1.0.0`).
