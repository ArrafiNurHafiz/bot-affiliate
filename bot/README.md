# Threads Auto-Poster Bot

Bot Telegram single-user untuk mengelola materi konten (teks, PDF/DOCX, foto, video), membuat draf caption Threads (`<= 500` karakter) beserta rekomendasi jam upload optimal (WIB) menggunakan Vision AI + Nous Hermes + data historis Threads Insights, lalu menjadwalkan publikasi otomatis melalui Meta Threads Graph API.

## Dokumentasi Terkait
- [Product Requirements Document (PRD.md)](PRD.md)
- [Diagram & Peta Arsitektur (arsitektur.html)](docs/arsitektur/arsitektur.html)
- [Panduan Setup Threads API (setup_threads_api.md)](docs/setup_threads_api.md)
- [Status Proyek (STATUS.md)](docs/STATUS.md)

## Persyaratan Sistem
- **Python 3.12+**
- **`ffmpeg`** (diperlukan untuk ekstraksi keyframe video sebelum analisis visual)
- **Domain HTTPS / Reverse Proxy** (misalnya **Caddy** atau **Nginx**) yang meneruskan traffic HTTPS publik ke server FastAPI lokal (`HOST:PORT`, default `127.0.0.1:8000`) untuk melayani temporary signed media URL dan OAuth callback Threads API.

## Instalasi (Lokal / VPS)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Lengkapi variabel di `.env` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_ID`, `THREADS_APP_ID`, `THREADS_APP_SECRET`, `THREADS_REDIRECT_URI`, `PUBLIC_BASE_URL`, `MEDIA_SIGNING_SECRET`, `NOUS_API_KEY`, dan opsional `VISION_API_KEY`). Lihat [docs/setup_threads_api.md](docs/setup_threads_api.md) untuk detail OAuth Meta Threads.

## Menjalankan Aplikasi (Development)

```bash
PYTHONPATH=. ./.venv/bin/python -m src.main
```

## Menjalankan Pengujian

```bash
PYTHONPATH=. ./.venv/bin/pytest -v
```

## Menjalankan di Production (systemd)

1. Salin repo ke direktori deploy (mis. `/opt/threads-autoposter`), buat `.venv`, install dependencies, dan siapkan `.env`.
2. Sesuaikan `User`, `WorkingDirectory`, `EnvironmentFile`, `Environment`, dan `ExecStart` pada [deploy/threads-autoposter.service](deploy/threads-autoposter.service).
3. Pasang dan aktifkan service:

```bash
sudo cp deploy/threads-autoposter.service /etc/systemd/system/threads-autoposter.service
sudo systemctl daemon-reload
sudo systemctl enable --now threads-autoposter
sudo journalctl -u threads-autoposter -f
```
