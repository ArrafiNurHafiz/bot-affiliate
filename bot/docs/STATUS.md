# Status Proyek — Threads Auto-Poster Bot

**Terakhir Diperbarui:** 2026-11-28  
**Mode Aktif:** Mode A (Implementasi Selesai — Siap Deploy & Konfigurasi VPS)  
**Fase Saat Ini:** Implementasi Task 1–9 selesai dan terverifikasi (`docs/superpowers/plans/2026-11-28-threads-autoposter.md`)

---

## Keputusan Terakhir
- **Integrasi Threads:** Menggunakan Threads Graph API resmi (Meta Developer, gratis).
- **AI Stack:** Nous Hermes (free tier) + Hybrid Vision Adapter untuk analisis foto/video + pembacaan Threads Insights historis.
- **Kontrol & Keamanan:** Single-user Telegram Bot dengan whitelist `TELEGRAM_ALLOWED_USER_ID` dan alur persetujuan (*Approve / Regenerate / Ubah Jam / Batal*) sebelum posting.
- **Target Deployment:** VPS Linux (24/7) dengan Python + SQLite + HTTPS reverse proxy (untuk temporary media URL Threads API) + `systemd`.

## Pekerjaan Selesai
- [x] Wawancara kebutuhan awal (`docs/interview_notes.md`)
- [x] Penyusunan `PRD.md`
- [x] Penyusunan `/docs/arsitektur/` (`arsitektur.json`, `arsitektur.md`, `arsitektur.archify.json`, `arsitektur.html`)
- [x] Panduan setup Threads API (`docs/setup_threads_api.md`)
- [x] Rencana implementasi teknis (`docs/superpowers/plans/2026-11-28-threads-autoposter.md`)
- [x] Task 1–8: Implementasi seluruh modul (`config`, `db`, `extractors`, `ai`, `pipeline`, `threads`, `media_server`, `scheduler`, `bot`, `main.py`) beserta unit & integration tests
- [x] Task 9: Pembuatan `agents.md` di semua 8 folder modul, `deploy/threads-autoposter.service`, `README.md`, serta pembaruan `docs/arsitektur/arsitektur.json` dan `docs/STATUS.md`

## Pekerjaan Tertunda
- [ ] Setup `.env` dan OAuth token Threads di VPS
- [ ] Konfigurasi HTTPS reverse proxy (Caddy/Nginx) dan aktivasi `systemd` service di VPS

## Known Issues / Risiko Terbuka
1. **Model Nous Free & Vision:** Mayoritas model Nous Hermes bersifat text-only; perlu fallback Vision Adapter (mis. Gemini Free Tier) + `ffmpeg` keyframe extractor agar analisis foto/video tetap berjalan.
2. **Public Media URL untuk Threads API:** Threads Graph API mewajibkan `image_url` / `video_url` dapat diakses via HTTPS publik saat proses pembuatan media container. VPS wajib memiliki domain/subdomain HTTPS (atau tunnel) yang melayani direktori media sementara.
3. **Token Lifecycle:** Long-lived Threads user token berlaku 60 hari dan wajib di-refresh otomatis sebelum kedaluwarsa.


## Views-Optimizer Upgrade (2026-11-29)
- [x] Copywriter v2: hook framework + 4 kandidat + virality_score + rejected_angles
- [x] Best-Time Engine (`src/scheduler/best_time.py`): override jadwal dari heatmap jam views akun sendiri (aktif saat insights historis tersedia)
- [x] Learning Loop: hook_angle/virality_score disimpan per post, performa per-angle masuk ke prompt copywriter, laporan performa 24 jam via Telegram (`perf_reported`)
- [x] Auto-Recycle: job harian mendaur post top performer (>={500} views, >=3 hari) jadi draft text-only angle baru, butuh approve manual (`recycled_from`)
- [x] Pesan Telegram dirombak: HTML + emoji, bahasa Indonesia (parse_mode=HTML, dynamic content di-escape)


## Niche Scouter (2026-11-29)
- [x] Belajar dari post viral akun inspirasi di niche sama via r.jina.ai reader (`src/ai/niche_scouter.py`), tabel `niche_trends`
- [x] Job 12 jam `run_niche_scout` + notifikasi Telegram; trending hooks diinjeksi ke prompt copywriter (teknik dipelajari, bukan disalin)
- [x] Config: `INSPIRATION_ACCOUNTS`, `NICHE_KEYWORDS` di .env (harus diisi user)


## Brief Compliance Enforcement (2026-11-29)
- [x] Prompt rule 2 diperkuat: hashtag/mention/keyword WAJIB dari dokumen harus verbatim; tanpa aturan tag = tanpa tag
- [x] `extract_required_tokens()` + retry regenerasi + `_force_append_tokens()` di copywriter — caption dijamin memuat token wajib dari brief

## Engagement Suite (2026-11-29)
- **A/B Testing**: command `/abtest` di Telegram — kirim brief + media, bot buat 2 draft dengan hook berbeda (dipaksa 2), ditag `ab_group=AB-<hex>` di DB. Job `run_ab_evaluation` (tiap 6 jam) membandingkan pasangan yang sudah tayang ≥24 jam, kirim 🧪 pemenang (views/replies/hook) + `mark_ab_reported`.
- **Reply-Boost**: notifikasi publish kini menyertakan pengingat balas reply 30 menit pertama; job `run_reply_boost` (tiap 15 menit) menagih post berumur 30-45 menit dengan <3 reply (`list_reply_boost_candidates`).
- **Edit Caption**: tombol "Edit Caption" (callback `editcap:<id>`) di preview → state `waiting_edit_caption` → `PostRepository.update_caption` (hanya PENDING_APPROVAL/SCHEDULED, auto-truncate >500).
- **Weekly Dashboard**: job `run_weekly_dashboard` Senin 09:00 WIB — total views/replies 7 hari, post terbaik, delta vs minggu lalu (+/-), top 3 hook angle.
- Schema: kolom `ab_group`, `ab_reported` (migrasi otomatis). Test: 91 passed.


## Growth Tools v3 (2026-11-29)
- [x] Auto-Reply Boost: `run_reply_boost` auto-balas reply eksternal post berumur 30-45 menit (AI `generate_auto_reply`, fallback canned text, kolom `auto_replied`, reminder lama kalau belum ada reply)
- [x] Auto-Followup Thread: selesai publish non-news, `generate_followup_threads` diposting sebagai rantai balasan di post sendiri (`followup_post_ids`; kegagalan tidak mengganggu publish utama)
- [x] Hashtag Optimizer: `get_hashtag_performance()` (avg views per hashtag) → prompt copywriter + tips di evaluasi harian
- [x] Posting Velocity: job per jam `run_posting_velocity` — deficit target harian → reschedule SCHEDULED ke jam peak heatmap (`reschedule_post`) + nudge /newpost; tidak pernah auto-approve
- [x] Config: `AUTO_REPLY_ENABLED`, `AUTO_REPLY_MAX`, `AUTO_FOLLOWUP_ENABLED`, `AUTO_FOLLOWUP_COUNT`, `VELOCITY_ENABLED`
- Test suite: 120 passed (111 baseline + 9 baru di `tests/test_growth_tools.py`); service sudah direstart & polling Lyra normal


## Catalog Autopilot (2026-11-30)
- [x] `run_catalog_autopost` per 30 menit: ambil produk katalog → verifikasi link Shopee via preview resolver (`error_page` = mati/habis → state `dead`, skip permanen) → produk hidup langsung dijadwalkan & tayang (autopilot, tanpa approval) → laporan per post ke Telegram
- [x] Dedupe: tabel `affiliate_product_state` (posted/dead), repeat per 7 hari, cap 4 post/hari, gap min 2 jam, 1 post per run
- Test suite: 136 passed; job terdaftar di scheduler & service polling normal


## Pivot Affiliate (2026-11-30) — Lyra = Bot Affiliate Murni
- [x] Buzzer dihentikan: `BUZZER_FEATURES_ENABLED=false` → `/newpost` & `/abtest` menolak dengan pesan "pakai /produk", menu /start jadi "🛒 Tambah Produk", job Niche Scouter & Auto-Recycle tidak lagi dijadwalkan
- [x] Fitur growth (Best-Time, Auto-Reply Boost, Auto-Followup, Hashtag Optimizer, Posting Velocity, Learning Loop, dashboard) tetap aktif untuk konten affiliate
- Test suite: 129 passed; service restart & polling Lyra normal, 0 error


## Affiliate Mode (2026-11-30)
- [x] Pivot buzzer → affiliate: `/produk <link shopee>` di Lyra → produk masuk katalog RapyShop (REST API, RapystoreClient) → caption affiliate AI → PENDING_APPROVAL → approve → tayang Threads
- [x] Regenerate draft affiliate tetap di jalur affiliate (`source_affiliate`); config `AFFILIATE_FEATURE_ENABLED`, `RAPYSHOP_BASE_URL`, `RAPYSHOP_API_KEY`
- Test suite: 129 passed (120 baseline + 9 baru di `tests/test_affiliate.py`)


## News Autoposter (2026-11-29)
- [x] `src/ai/news_fetcher.py`: fetch 4 RSS default (CNN Nasional/Internasional, CNBC Market, Antara Terkini) via urllib + UA Mozilla, parse xml.etree (RSS & Atom), isi artikel penuh dari paragraf `<p>` dalam `<article>` (fallback `<body>`), strip HTML, maks ~6000 char
- [x] Dedupe state: tabel `news_seen` (link PRIMARY KEY) di SQLite + `NewsRepository` (`is_seen`/`mark_seen`, idempoten); link ditandai seen hanya setelah draft berhasil dibuat
- [x] Filter topik sensitif: skip keyword politik/SARA di judul (`DEFAULT_SKIP_KEYWORDS` / `NEWS_SKIP_KEYWORDS`)
- [x] `ContentPipeline.create_news_drafts()`: reuse jalur `_generate_and_save_draft` (seperti `recycle_top_posts`) — draft TEXT-only, status PENDING_APPROVAL, kolom baru `source_news=1` (migrasi otomatis), caption dijamin ada baris `Sumber: <source>`; gagal generate → draft di-CANCELLED & lanjut kandidat berikutnya
- [x] Telegram `/berita [N]` (default 3, maks 10; hanya admin via whitelist) + job scheduler `run_news_fetch` tiap 4 jam (maks `NEWS_MAX_DRAFTS_PER_RUN`), semua tetap butuh approve manual, tanpa auto-approve
- [x] Config baru: `NEWS_SOURCES`, `NEWS_MAX_DRAFTS_PER_RUN` (default 6), `NEWS_SKIP_KEYWORDS` (bisa dioverride .env)
- [x] Notifikasi Telegram pola HTML + `html.escape` ( tidak ada perubahan alur approval/publish/scheduler lain)
- Test suite: 104 passed (91 baseline + 13 test baru di `tests/test_news.py`: parse feed fixture, skip keyword, dedupe state, penyisipan draft)
- Service TIDAK direstart — tinggal `systemctl restart threads-autoposter` setelah review


## Facebook Cross-Post untuk Draft Berita (2026-11-29)
- [x] `src/facebook/publisher.py`: `publish_to_facebook(caption, published=True)` — POST Graph API v21.0 `/{FB_PAGE_ID}/feed` dengan `FB_PAGE_TOKEN` (dari .env), return `{post_id, url}`; error Graph API (error.message/error.code) → exception `FacebookGraphError`
- [x] Integrasi approval: draft berita (`source_news=1`) yang di-approve user dan berhasil tayang di Threads otomatis di-cross-post ke Facebook Page oleh job `run_due_posts` (scheduler) — bukan di handler approve (approve hanya menjadwalkan; FB dijalankan saat publish Threads sukses). Kegagalan FB tidak membatalkan status Threads: hanya log error + notifikasi Telegram singkat; `fb_post_id` disimpan di kolom baru (migrasi otomatis pola `ab_group`)
- [x] Draft non-berita tidak terpengaruh; flag `FB_POST_ENABLED` (default true) mematikan jalur FB
- [x] Config: `FB_PAGE_ID`, `FB_PAGE_TOKEN`, `FB_POST_ENABLED` di `src/config.py` (nilai di .env, tidak diubah)
- Test: 111 passed (104 baseline + 7 baru di `tests/test_facebook.py`: publisher sukses/draft/error Graph, integrasi approve berita → fb_post_id terisi, non-berita skip FB, gagal FB tidak gagalkan Threads)
- Live test: `publish_to_facebook('Tes integrasi Lyra x Facebook', published=False)` → post_id `1416515001552067_122093916357574223` (draft unpublished, tidak dihapus)
- Service TIDAK direstart — tinggal `systemctl restart threads-autoposter` setelah review

## News → Facebook ONLY (2026-11-29)
- [x] **Perubahan alur:** draft berita (`source_news=1`) kini tayang di FACEBOOK SAJA — jalur Threads dilewati total (tidak ada container/publish Threads sama sekali). Cross-post FB setelah Threads dihapus.
- [x] `run_due_posts` (`src/scheduler/jobs.py`): jika `post.source_news` → helper baru `_publish_news_to_facebook()` → `publish_to_facebook()` → `set_fb_post_id` + `mark_published_facebook()` (status PUBLISHED, permalink = URL FB) → notifikasi Telegram HTML-escaped menyebut **Raps News**. Non-berita: alur Threads lama tanpa perubahan, TIDAK pernah ke FB.
- [x] Kegagalan FB meniru pola kegagalan Threads: `mark_failed(increment_retry=True)`, notifikasi hanya saat retry habis (3x) atau error permanen (HTTP 400/401/403). Jika `FB_POST_ENABLED=false`, post berita dibiarkan SCHEDULED (dicoba lagi run berikutnya), tetap tidak pernah ke Threads.
- [x] Token Threads tidak lagi jadi prasyarat global `run_due_posts` — post berita bisa tayang walau token Threads kosong; post non-berita tetap skip bila token kosong.
- [x] Repo: method baru `PostRepository.mark_published_facebook(post_id, permalink)`.
- Test: 111 passed — test berita kini assert `threads_client.publish_media_post` TIDAK dipanggil, FB dipanggil sekali, status PUBLISHED, `fb_post_id` + permalink FB terisi; gagal FB → FAILED.
- Service TIDAK direstart — tinggal `systemctl restart threads-autoposter` setelah review
