# Panduan Setup Threads Graph API (Gratis) untuk VPS

Panduan ini membantu Anda menyiapkan kredensial resmi **Threads Graph API** dari nol agar bot dapat memposting foto/video dan membaca data **Threads Insights** historis akun Anda.

---

## Prasyarat
1. Akun **Threads** aktif (profil publik atau akun kreator/bisnis yang terhubung).
2. Akun **Meta for Developers** (daftar gratis di `https://developers.facebook.com`).
3. **Domain / Subdomain** yang mengarah ke VPS Anda dengan **HTTPS aktif** (misalnya `https://media.domainanda.com` via Caddy atau Nginx + Certbot), karena Meta mewajibkan `image_url` / `video_url` diakses lewat HTTPS publik.

---

## Langkah 1: Buat App di Meta for Developers
1. Buka [Meta for Developers](https://developers.facebook.com/apps/) dan login.
2. Klik **Create App**.
3. Pilih use case: **Access the Threads API** (jika diminta memilih tipe app terlebih dahulu, pilih *Other* -> *Threads API*).
4. Isi nama app (mis. `Threads AutoPoster`), email kontak, lalu klik **Create App**.

---

## Langkah 2: Aktifkan Permissions (Scope) & Test User
1. Di dashboard App, masuk ke menu **Use cases -> Customize** (atau **Threads API -> Settings**).
2. Pastikan permission berikut aktif:
   - `threads_basic` (membaca profil & daftar post)
   - `threads_content_publish` (membuat container & mempublikasikan post)
   - `threads_manage_insights` (membaca metrik `views`, `likes`, `replies`, `reposts`, `quotes`)
3. Masuk ke **App Roles -> Roles** -> tambahkan akun Instagram/Threads Anda sebagai **Threads Tester**.
4. Buka aplikasi/web Threads Anda -> **Settings -> Account -> Website permissions -> Invites** -> **Accept** undangan sebagai Threads Tester.

---

## Langkah 3: Catat App ID, App Secret, & Redirect URI
1. Di menu **Threads API -> Settings** (atau **App Settings -> Basic**), catat:
   - `THREADS_APP_ID`
   - `THREADS_APP_SECRET`
2. Pada bagian **Redirect Callback URLs**, tambahkan URL callback FastAPI di VPS Anda, misalnya:
   ```text
   https://media.domainanda.com/oauth/threads/callback
   ```

---

## Langkah 4: Dapatkan Long-Lived Access Token (60 Hari)
Saat implementasi nanti, kita akan menyediakan endpoint/CLI helper di bot untuk melakukan 3 tahap OAuth secara otomatis:
1. Buka URL otorisasi Meta:
   `https://threads.net/oauth/authorize?client_id={THREADS_APP_ID}&redirect_uri={REDIRECT_URI}&scope=threads_basic,threads_content_publish,threads_manage_insights&response_type=code`
2. Tukar `code` menjadi *short-lived token* via `POST https://graph.threads.net/oauth/access_token`.
3. Tukar *short-lived token* menjadi **long-lived token (berlaku 60 hari)** via `GET https://graph.threads.net/access_token?grant_type=th_exchange_token&client_secret={THREADS_APP_SECRET}&access_token={SHORT_LIVED_TOKEN}`.

> **Catatan:** Setelah tersimpan di database SQLite, scheduler bot akan otomatis menjalankan endpoint `refresh_access_token` setiap ~30 hari agar token tidak pernah kedaluwarsa.

---

## Langkah 5: Variabel `.env` yang Nanti Dibutuhkan
Saat fase implementasi dimulai, Anda hanya perlu mengisi nilai berikut di file `.env` pada VPS:
```env
# Telegram
TELEGRAM_BOT_TOKEN=...
TELEGRAM_ALLOWED_USER_ID=...

# Threads API
THREADS_APP_ID=...
THREADS_APP_SECRET=...
THREADS_USER_ID=...
THREADS_REDIRECT_URI=https://media.domainanda.com/oauth/threads/callback

# Public Media URL (VPS)
PUBLIC_BASE_URL=https://media.domainanda.com
MEDIA_SIGNING_SECRET=...

# AI Providers
NOUS_API_KEY=...
NOUS_BASE_URL=...
NOUS_MODEL=my4-flash
VISION_API_KEY=...
VISION_MODEL=...
```
