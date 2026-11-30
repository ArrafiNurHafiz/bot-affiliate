# Catatan Wawancara Kebutuhan — Threads Auto-Poster Bot

**Tanggal:** 2026-11-28  
**Mode:** Mode A (Proyek Baru)  
**Status:** Disetujui User (siap dijadikan dasar PRD & Arsitektur)

---

## Ringkasan Keputusan per Topik

| # | Topik | Hasil Kesepakatan |
|---|-------|-------------------|
| 1 | **Tujuan & Masalah** | Mengotomasi pembuatan caption Threads yang menarik dan penjadwalan jam upload optimal berbasis dokumen panduan + media (foto/video) untuk memaksimalkan **views** di Threads. |
| 2 | **Pengguna** | Single-user (pemilik akun pribadi), diakses lewat Telegram Bot dengan pembatasan whitelist `TELEGRAM_ALLOWED_USER_ID`. |
| 3 | **Alur Utama (End-to-End)** | User kirim `/newpost` -> kirim dokumen panduan (`.pdf` / `.docx`) -> kirim foto atau video -> AI mengolah dokumen + analisis visual media + data historis Threads Insights -> bot kirim preview (caption + rekomendasi jam upload + alasan) -> user klik **Approve** / **Regenerate** / **Ubah Jam** / **Batal** -> jika Approve, sistem menjadwalkan dan auto-post ke Threads saat jamnya tiba -> notifikasi hasil ke Telegram. |
| 4 | **Integrasi Threads** | Menggunakan **Threads Graph API resmi** (Meta for Developers, gratis). User belum memiliki app/token dan meminta panduan setup. |
| 5 | **AI Provider & Analisis Media** | Menggunakan **Nous Hermes** (free tier, preferensi `my4-flash` / OpenRouter/Nous free) untuk copywriting & penentuan jam upload, dikombinasikan dengan **analisis visual foto/video** (menggunakan adapter vision free-tier / keyframe extraction jika model Nous yang aktif bersifat text-only). |
| 6 | **Penentuan Jam Upload** | Kombinasi analisis topik konten + **data Threads Insights historis akun** user (jam dengan views tertinggi) dalam zona waktu WIB (`Asia/Jakarta`, UTC+7). |
| 7 | **Platform & Hosting** | Dijalankan 24/7 di **VPS** milik user. Stack bebas (dipilih **Python** agar optimal untuk parsing PDF/DOCX, ekstraksi frame video, Telegram Bot, FastAPI media server, dan SQLite scheduler). |
| 8 | **Keamanan & Kontrol** | Whitelist `TELEGRAM_ALLOWED_USER_ID`, tidak ada akses publik ke bot, token & API key disimpan di `.env`, file media hanya diekspos sementara via HTTPS signed/unguessable URL saat upload ke Threads API lalu dibersihkan. |
| 9 | **Out-of-Scope (v1)** | Web dashboard, multi-akun Threads, auto-reply komentar/DM, A/B testing otomatis pasca-posting, dan scraping/browser automation tanpa API resmi. |
