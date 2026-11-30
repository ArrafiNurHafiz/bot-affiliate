# Arsitektur Sistem — ShopCatalog (Katalog Affiliate Shopee)

Acuan: `PRD.md@v1.0` | `arsitektur.json@v1.0.0` | Visualisasi: [arsitektur.html](arsitektur.html)

---

## 1. Gambaran Umum
Sistem dirancang sebagai aplikasi **fullstack Next.js (App Router, TypeScript)** yang berjalan serverless di **Vercel**, terhubung ke database **PostgreSQL** (Neon/Supabase) melalui **Prisma ORM**.

Tidak ada halaman Admin Web; seluruh operasi manajemen data (tambah, ubah, hapus produk) dilakukan oleh **Bot Telegram di VPS milik user** melalui REST API `/api/v1/*` yang diamankan dengan `BOT_API_KEY`.

---

## 2. Alur Data Utama

1. **Alur Ingesti dari Bot Telegram (VPS):**
   - Bot mengirim `POST /api/v1/products` berisi `affiliateUrl` (dan field opsional seperti `title`, `category`, `priceText`, `imageUrl`, `isFeatured`).
   - `auth_guard` memverifikasi header `Authorization: Bearer <BOT_API_KEY>`.
   - Jika `imageUrl` atau `title` belum disediakan bot, `shopee_resolver` memvalidasi domain whitelist Shopee, mengikuti redirect shortlink (`s.shopee.co.id` / `shope.ee`), dan mengekstrak `og:image` serta `og:title` (timeout 5 detik).
   - `catalog_service` menyimpan data ke PostgreSQL dan memicu revalidasi cache halaman katalog (`revalidatePath('/')`).

2. **Alur Pengunjung Publik:**
   - Pengunjung membuka `/` dari tautan Threads/sosmed dan melihat katalog dengan **layout Netflix** (Hero Banner + baris kategori horizontal) dan **style Duolingo** (kartu membulat, tombol taktil 3D).
   - Saat pengunjung mengklik produk, browser menuju `/go/[id]`.
   - `redirect_handler` menambah `clickCount` secara atomik di PostgreSQL lalu mengirim `302 Found` ke `affiliateUrl` Shopee.

---

## 3. Keputusan Arsitektur (ADR)

| ID | Keputusan | Alasan & Trade-off |
|----|-----------|---------------------|
| **ADR-001** | **Next.js App Router + PostgreSQL di Vercel** | Satu repositori, deploy otomatis di Vercel, mendukung SSR/ISR untuk performa cepat. Trade-off: butuh koneksi PostgreSQL cloud (bukan SQLite lokal) karena Vercel bersifat serverless/stateless. |
| **ADR-002** | **Bot-Driven API (Tanpa Admin Web)** | Menghilangkan kompleksitas login/session admin web dan langsung menyatu dengan alur kerja bot VPS yang sudah memposting ke Threads. |
| **ADR-003** | **Shopee Link Resolver dengan Whitelist & Fallback** | Mengambil gambar otomatis dari `og:image` saat link masuk. Karena Shopee dapat memblokir IP datacenter dengan WAF/403, resolver dibatasi timeout 5s dan otomatis fallback ke placeholder/manual `imageUrl` agar bot tidak gagal posting. |

---

## 4. Kontrak API Bot Telegram (`/api/v1/*`)
Semua endpoint mutasi wajib menyertakan header:
`Authorization: Bearer <BOT_API_KEY>`

- `POST /api/v1/products` — Tambah produk baru (auto-resolve gambar & judul jika kosong).
- `GET /api/v1/products` — Daftar produk untuk sinkronisasi/cek oleh bot.
- `PATCH /api/v1/products/[id]` — Update produk atau ganti `imageUrl` manual.
- `DELETE /api/v1/products/[id]` — Hapus produk dari katalog.
- `POST /api/v1/preview` — Cek hasil ekstraksi gambar/judul dari link Shopee tanpa menyimpan ke database.
- `GET /api/v1/stats` — Ringkasan total produk dan total klik.
