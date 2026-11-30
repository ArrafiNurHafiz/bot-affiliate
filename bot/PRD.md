# PRD — Threads Auto-Poster & Views Optimizer Bot

**Versi:** 1.0 | **Tanggal:** 2026-11-28 | **Status:** Draft (Menunggu Review User)

---

## 1. Ringkasan & Tujuan
Sistem otomasi berbasis **Telegram Bot** yang berjalan 24/7 di **VPS** untuk mengubah dokumen panduan (`.pdf`/`.docx`) dan media (foto/video) dari user menjadi postingan **Threads** yang dioptimalkan untuk **memaksimalkan views**. Sistem menganalisis isi dokumen, konten visual media, dan data historis **Threads Insights** akun user, lalu menyarankan teks postingan serta jam upload terbaik untuk disetujui user sebelum dijadwalkan dan dipublikasikan otomatis melalui **Threads Graph API resmi**.

## 2. Masalah yang Diselesaikan
- Membuat caption Threads yang memancing *hook* dan *views* secara konsisten dari dokumen panduan yang panjang memakan waktu.
- Menentukan jam posting terbaik sering dilakukan secara tebak-tebakan tanpa merujuk performa *views* historis akun dan relevansi topik.
- Mengelola penjadwalan upload foto/video dari HP/desktop ke Threads secara manual kurang praktis.

## 3. Pengguna & Persona
- **Pemilik Akun (Single User):** Mengirim materi mentah (dokumen panduan + foto/video) lewat Telegram, mereview draf AI, dan menyetujui jadwal posting. Tidak memerlukan antarmuka web.

## 4. Scope

### 4.1 In-Scope (Must-Have — v1)
- Bot Telegram privat dengan autentikasi whitelist `TELEGRAM_ALLOWED_USER_ID`.
- Input dokumen panduan format `.pdf` dan `.docx`, serta input media foto (`.jpg`/`.png`) atau video (`.mp4`/`.mov`).
- Ekstraksi teks dokumen + analisis visual foto/video (ekstraksi keyframe untuk video).
- Sinkronisasi metrik **Threads Insights** historis (`views`, `likes`, `replies`, `reposts`, `quotes`) dari postingan akun user.
- Generasi teks postingan (hook-driven untuk views, maks 500 karakter sesuai batas Threads) dan rekomendasi jam upload (`Asia/Jakarta` / WIB) berbasis topik + Insights historis menggunakan AI (**Nous Hermes free** + Vision Adapter).
- Preview draf di Telegram dengan tombol interaktif: **Approve & Jadwalkan**, **Regenerate**, **Ubah Jam**, **Batal**.
- Penjadwal persisten di SQLite yang otomatis memposting ke Threads API saat waktu tiba, termasuk serving URL media sementara via HTTPS dan pembersihan file setelah publish.
- Auto-refresh *long-lived Threads access token* (60 hari) dan notifikasi status posting ke Telegram.

### 4.2 In-Scope (Nice-to-Have — v1.1)
- Perintah `/stats` di Telegram untuk melihat ringkasan top-performing jam & views 30 hari terakhir.
- Dukungan *carousel* (multi-foto/video dalam 1 post Threads).

### 4.3 Out-of-Scope (Larangan v1)
- Web dashboard / admin panel.
- Multi-user / multi-akun Threads.
- Auto-reply komentar atau DM Threads.
- Browser automation / scraping tanpa API resmi Threads.
- Pembayaran atau integrasi platform media sosial lain (Instagram/X/TikTok).

---

## 5. Kebutuhan Fungsional (Functional Requirements)

| ID | Nama Fitur | Deskripsi | Prioritas | Acceptance Criteria |
|----|------------|-----------|-----------|---------------------|
| **FR-001** | Whitelist Telegram | Bot hanya merespons pesan & callback dari `TELEGRAM_ALLOWED_USER_ID` yang terdaftar di `.env`. | Must-have | Pesan dari user ID lain diabaikan/ditolak tanpa membocorkan info sistem; tercatat di log sebagai warning. |
| **FR-002** | Sesi Input Materi | User memulai sesi dengan `/newpost`, lalu mengirim dokumen panduan (`.pdf`/`.docx`) dan 1 media (foto atau video). | Must-have | Bot memvalidasi ekstensi & ukuran file; menyimpan file sementara dengan ID sesi unik; memberi prompt jika salah satu input belum dikirim. |
| **FR-003** | Ekstraksi Dokumen | Sistem mengekstrak teks bersih dari file `.pdf` dan `.docx` sebagai konteks panduan konten. | Must-have | Teks dari PDF dan DOCX berhasil diekstrak; file kosong/korup/terproteksi password menghasilkan pesan error yang jelas ke Telegram. |
| **FR-004** | Analisis Visual Media | Sistem menganalisis isi foto atau keyframe video (ekstraksi via `ffmpeg`) menjadi deskripsi visual terstruktur. | Must-have | Foto/video menghasilkan ringkasan visual (objek, suasana, teks di gambar, konteks) yang masuk ke prompt copywriting. |
| **FR-005** | Sync Threads Insights | Sistem mengambil daftar postingan terbaru & metrik `views` + timestamp publikasi dari Threads API dan menyimpannya ke SQLite. | Must-have | Data performa historis tersimpan per post beserta jam tayang (WIB) dan tersedia sebagai ringkasan konteks untuk AI. |
| **FR-006** | AI Copywriting & Jam Optimal | Sistem mengirim konteks dokumen + visual + ringkasan Insights ke **Nous Hermes** untuk menghasilkan caption (<= 500 karakter) dan rekomendasi jam upload + alasan. | Must-have | Output AI selalu terstruktur (JSON valid: `caption`, `recommended_time_wib`, `reason`, `hook_angle`); panjang caption <= 500 karakter. |
| **FR-007** | Approval Workflow | Bot mengirim preview caption, rekomendasi jam, dan alasan ke Telegram dengan tombol **Approve**, **Regenerate**, **Ubah Jam**, **Batal**. | Must-have | Klik **Regenerate** membuat variasi baru; **Ubah Jam** menerima input `YYYY-MM-DD HH:MM` atau `HH:MM` WIB; **Batal** menghapus sesi & file sementara; **Approve** mengubah status menjadi `SCHEDULED`. |
| **FR-008** | Scheduler & Auto-Publish | Scheduler persisten memantau antrean `SCHEDULED` dan mempublikasikan post ke Threads API tepat waktu (membuat container media -> polling status -> publish). | Must-have | Postingan terbit otomatis di Threads; status berubah menjadi `PUBLISHED` dengan `threads_post_id` & permalink; notifikasi terkirim ke Telegram; media sementara dibersihkan. |
| **FR-009** | Refresh Token Otomatis | Job berkala me-refresh *long-lived Threads token* sebelum kedaluwarsa (60 hari) dan memberi peringatan ke Telegram jika gagal. | Must-have | Token diperbarui otomatis setiap siklus (mis. tiap 30 hari); kegagalan refresh langsung mengirim alert ke user di Telegram. |

---

## 6. Kebutuhan Non-Fungsional (Non-Functional Requirements)

| ID | Kategori | Kriteria |
|----|----------|----------|
| **NFR-001** | Keamanan | Semua kredensial (`TELEGRAM_BOT_TOKEN`, `THREADS_ACCESS_TOKEN`, `AI_API_KEY`, `MEDIA_SIGNING_SECRET`) disimpan di `.env`, tidak pernah di-commit atau di-log. |
| **NFR-002** | Keamanan Media URL | Endpoint media sementara di VPS menggunakan token/signature acak dan hanya aktif selama proses container upload Threads (atau kedaluwarsa otomatis), tidak mengekspos directory listing. |
| **NFR-003** | Reliabilitas | Jadwal posting disimpan di SQLite sehingga tetap bertahan jika service/VPS restart; job gagal melakukan retry terbatas (maks 3x dengan backoff) lalu melapor ke Telegram. |
| **NFR-004** | Performa & Batas Ukuran | Proses analisis dokumen + media + AI selesai < 45 detik untuk dokumen normal (< 10 MB) dan video pendek (< 100 MB). |
| **NFR-005** | Observability | Logging terstruktur ke file/stdout (`INFO`/`WARNING`/`ERROR`) tanpa mencetak token atau isi penuh secret. |
| **NFR-006** | Zona Waktu | Seluruh tampilan dan penjadwalan user menggunakan `Asia/Jakarta` (WIB), disimpan sebagai UTC ISO-8601 di database. |

---

## 7. Alur Pengguna (User Flow)
1. User mengirim `/newpost` ke Telegram Bot.
2. Bot meminta file dokumen panduan (`.pdf` atau `.docx`). User mengirim dokumen.
3. Bot mengonfirmasi dokumen diterima dan meminta foto atau video. User mengirim media.
4. Bot mengirim status *"Sedang menganalisis dokumen, media, dan data Insights..."*.
5. Pipeline AI memproses: ekstrak teks dokumen -> analisis visual media -> baca agregasi Insights historis -> panggil Nous Hermes -> validasi format & panjang karakter.
6. Bot mengirim pesan Preview berisi: draf teks Threads, rekomendasi waktu upload (WIB), dan alasan pemilihan jam, beserta 4 tombol inline: **Approve**, **Regenerate**, **Ubah Jam**, **Batal**.
7. Setelah user menekan **Approve**, job masuk ke antrean `SCHEDULED` di SQLite.
8. Saat waktu tiba, worker menayangkan media di URL HTTPS sementara -> memanggil Threads API untuk membuat container & publish -> menghapus file sementara -> mengirim link postingan ke Telegram.

---

## 8. Model Data (Ringkas — SQLite)
- **`posts`**: `id`, `telegram_chat_id`, `doc_filename`, `doc_summary`, `media_path`, `media_type` (`IMAGE`/`VIDEO`), `media_description`, `caption`, `scheduled_at_utc`, `ai_reason`, `status` (`DRAFT`/`PENDING_APPROVAL`/`SCHEDULED`/`PUBLISHING`/`PUBLISHED`/`FAILED`/`CANCELLED`), `threads_container_id`, `threads_post_id`, `permalink`, `retry_count`, `error_message`, `created_at`, `updated_at`.
- **`insights_history`**: `id`, `threads_post_id` (unique), `published_at_utc`, `published_hour_wib`, `published_day_wib`, `media_type`, `caption_snippet`, `views`, `likes`, `replies`, `reposts`, `quotes`, `synced_at_utc`.
- **`auth_tokens`**: `id`, `provider` (`threads`), `access_token_encrypted`, `expires_at_utc`, `updated_at_utc`.

---

## 9. Autentikasi & Otorisasi
- **Telegram:** Whitelist tunggal berbasis `TELEGRAM_ALLOWED_USER_ID` di middleware bot.
- **Threads API:** OAuth 2.0 Meta for Developers -> *Long-Lived User Access Token* (60 hari) dengan scope `threads_basic`, `threads_content_publish`, `threads_manage_insights`.
- **Media Server:** URL bertanda tangan (*HMAC signature* + *expiry timestamp*) untuk akses file media oleh server Meta.

---

## 10. Integrasi & Dependensi Eksternal
1. **Telegram Bot API** — Antarmuka interaksi user (menerima dokumen, foto/video, dan tombol approval).
2. **Threads Graph API (Meta)** — Publikasi konten (`/{user-id}/threads`, `/{user-id}/threads_publish`) dan pengambilan metrik (`/{media-id}/insights`, `/{user-id}/threads`).
3. **AI Provider Adapter**:
   - **Copywriting & Scheduling:** Nous Hermes (`my4-flash` / free tier endpoint via OpenAI-compatible API).
   - **Vision Adapter:** Model vision free-tier (mis. Gemini Flash free tier) untuk mendeskripsikan foto/keyframe video bila endpoint Nous yang dipakai bersifat text-only.
4. **Reverse Proxy HTTPS (Caddy / Nginx)** di VPS — Menyajikan temporary media URL agar dapat diunduh oleh server Meta.

---

## 11. Asumsi, Risiko & Known Issues
- **Asumsi 1 (Model Nous & Vision):** Jika model `Nous Hermes` free tier yang dipakai user tidak menerima input gambar/video langsung, sistem otomatis memakai Vision Adapter terpisah (mis. Gemini Free Tier) untuk mengubah foto/keyframe video menjadi teks deskriptif sebelum dikirim ke Nous.
- **Asumsi 2 (Domain/HTTPS di VPS):** Threads API mewajibkan URL media publik berbasis HTTPS (bukan IP mentah atau file lokal). VPS diasumsikan memiliki domain/subdomain dengan SSL (mis. Let's Encrypt via Caddy/Nginx) atau tunnel HTTPS aktif.
- **Risiko 1 (Rate Limit Free Tier AI):** Model free tier memiliki batas RPM/RPD. Mitigasi: batasi ukuran teks dokumen (ringkas/potong jika terlalu panjang), cache hasil ekstraksi dokumen & visual saat user menekan **Regenerate** agar tidak memanggil ulang Vision API.
- **Risiko 2 (Riwayat Akun Baru):** Jika akun Threads masih sangat baru atau belum punya cukup postingan historis, Insights kosong. Mitigasi: sistem fallback ke heuristik *prime time* audiens Indonesia (mis. 07:30, 12:00, 18:30, 20:30 WIB) sambil tetap mencatat Insights setelah postingan berjalan.

---

## 12. Kriteria Sukses (Terukur)
1. **End-to-End Posting:** 100% alur `/newpost` -> PDF/DOCX + foto/video -> preview -> Approve -> terbit di Threads berjalan tanpa intervensi manual di luar klik Approve.
2. **Kualitas Format Output:** 100% caption hasil AI lolos validasi panjang <= 500 karakter sebelum dikirim ke user/Threads.
3. **Ketepatan Jadwal:** Postingan terbit dalam toleransi <= 60 detik dari waktu `scheduled_at_utc` yang disetujui.
4. **Feedback Loop Insights:** Data `views` dari postingan yang sudah terbit berhasil ditarik otomatis ke tabel `insights_history` dan muncul dalam konteks prompt penentuan jam upload berikutnya.
5. **Keamanan:** 0 secret di repository git, 0 akses berhasil dari Telegram User ID di luar whitelist.

---

## 13. Riwayat Perubahan
- **v1.0 (2026-11-28):** Draft awal PRD disusun berdasarkan `docs/interview_notes.md`.
