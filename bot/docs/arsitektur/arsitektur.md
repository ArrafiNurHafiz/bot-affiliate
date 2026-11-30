# Arsitektur Sistem — Threads Auto-Poster & Views Optimizer

**Versi:** 1.0 | **Acuan PRD:** `PRD.md@v1.0` | **Tanggal:** 2026-11-28

---

## 1. Gambaran Umum
Sistem dirancang sebagai aplikasi **monolith modular berbasis Python** yang berjalan 24/7 di VPS Linux. Pendekatan ini menghindari kompleksitas *distributed microservices* (tidak butuh broker terpisah seperti Redis/RabbitMQ) karena target penggunanya adalah **single-user** dengan volume posting harian/mingguan.

Visualisasi interaktif arsitektur tersedia di [arsitektur.html](file:///home/arrafi/Proyek/threads/docs/arsitektur/arsitektur.html) (dihasilkan melalui **Archify** dari [arsitektur.archify.json](file:///home/arrafi/Proyek/threads/docs/arsitektur/arsitektur.archify.json)).

---

## 2. Alur Data Utama
1. **Input & Validasi (`src/bot`):** Middleware whitelist memverifikasi `TELEGRAM_ALLOWED_USER_ID`. User memulai `/newpost`, mengunggah `.pdf`/`.docx`, lalu mengunggah foto atau video.
2. **Ekstraksi & Analisis (`src/pipeline` -> `src/extractors` & `src/ai`):**
   - `extractors` mengekstrak teks bersih dari PDF/DOCX dan mengambil keyframe video via `ffmpeg`.
   - `ai` menjalankan **Vision Adapter** untuk mendeskripsikan isi foto/keyframe secara terstruktur.
   - `pipeline` membaca ringkasan performa dari `insights_history` (jam WIB dengan rata-rata `views` tertinggi).
   - `ai` memanggil **Nous Hermes** untuk menghasilkan caption (<= 500 karakter, fokus *hook* untuk *views*) dan rekomendasi jam upload + alasannya.
3. **Human-in-the-Loop Approval (`src/bot`):** Bot mengirim preview ke Telegram. User memilih **Approve**, **Regenerate**, **Ubah Jam**, atau **Batal**. Hasil ekstraksi dokumen & visual di-cache di database agar **Regenerate** tidak memanggil ulang Vision API.
4. **Penjadwalan & Publikasi (`src/scheduler`, `src/media_server`, `src/threads`):**
   - Saat waktu jadwal tiba, `scheduler` meminta `media_server` membuat **signed HTTPS URL** berbatas waktu.
   - `threads` memanggil `POST /{user-id}/threads` dengan `image_url`/`video_url` tersebut -> melakukan polling status container hingga `FINISHED` -> memanggil `POST /{user-id}/threads_publish`.
   - File media sementara dihapus setelah publish sukses, lalu bot mengirim notifikasi & permalink ke Telegram.
5. **Feedback Loop Insights & Token (`src/scheduler` -> `src/threads`):**
   - Job periodik menarik metrik `views`, `likes`, `replies`, `reposts`, `quotes` ke SQLite (`insights_history`).
   - Job pemeliharaan me-refresh *long-lived Threads access token* sebelum masa berlaku 60 hari habis.

---

## 3. Keputusan Arsitektur (ADR) & Trade-off

### ADR-001: Python + SQLite + APScheduler (bukan Node.js + PostgreSQL + Redis)
- **Alasan:** Library manipulasi dokumen (`pypdf`, `python-docx`) dan media (`ffmpeg`) di Python sangat matang. SQLite dengan mode WAL sudah lebih dari cukup untuk beban single-user dan menjaga jejak memori VPS tetap rendah.
- **Trade-off:** Tidak cocok jika nanti diperluas menjadi SaaS ribuan pengguna bersamaan; namun untuk single-user VPS, ini paling cepat dibangun dan mudah dirawat.

### ADR-002: Threads Graph API Resmi + Temporary Signed HTTPS Media Server
- **Alasan:** Gratis, resmi, aman dari blokir *anti-bot*, dan menyediakan endpoint **Threads Insights** yang dibutuhkan untuk optimasi jam tayang berbasis data historis.
- **Konsekuensi Infrastruktur:** Karena Threads API menarik media dari URL publik, VPS wajib memiliki domain/subdomain HTTPS (via Caddy/Nginx) yang meneruskan request `/media/{token}` ke `FastAPI` internal. URL dilindungi HMAC signature + expiry pendek agar file pribadi tidak bisa diakses sembarang pihak.

### ADR-003: Hybrid AI Pipeline (Vision Adapter + Nous Hermes Copywriter)
- **Alasan:** User menginginkan **Nous Hermes (free tier)** sekaligus analisis isi foto/video. Karena mayoritas endpoint gratis Nous Hermes bersifat *text-only*, pemisahan antara **Vision Adapter** (ekstraksi konteks gambar/keyframe) dan **Text Copywriter** (Nous Hermes) menjaga fleksibilitas: jika suatu saat endpoint Nous sudah mendukung multimodal penuh, cukup ubah adapter di `src/ai` tanpa mengubah pipeline lain.
