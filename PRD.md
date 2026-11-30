# PRD — Katalog Affiliate Shopee (ShopCatalog)

Versi: 1.0 | Tanggal: 2026-11-30 | Status: Draft (Menunggu Review User)

---

## 1. Ringkasan & Tujuan
Website katalog produk affiliate Shopee yang terintegrasi langsung dengan **Bot Telegram di VPS** (yang juga melakukan auto-posting ke Threads). Pengunjung dapat menjelajahi produk melalui tata letak ala **Netflix** (hero unggulan + baris kategori horizontal) dengan gaya visual ramah & taktil ala **Duolingo**, lalu mengklik produk untuk langsung diarahkan ke halaman Shopee melalui link affiliate.

---

## 2. Masalah yang Diselesaikan
1. **Link affiliate di Threads/sosmed cepat tenggelam:** Pengunjung membutuhkan satu halaman katalog terpusat yang rapi dan mudah dicari.
2. **Input manual di web admin merepotkan:** Karena user sudah mengoperasikan Bot Telegram di VPS untuk posting ke Threads, penambahan produk ke katalog web cukup dikirim lewat API oleh bot yang sama.
3. **Preview visual produk:** Gambar produk harus tampil otomatis dari link Shopee tanpa user harus mengunggah gambar secara manual setiap saat.

---

## 3. Pengguna & Persona
| Persona | Deskripsi | Hak Akses |
|---------|-----------|-----------|
| **Pengunjung Publik** | Pengguna dari Threads, Telegram, atau media sosial lain yang mencari produk rekomendasi (mayoritas mobile). | Melihat katalog, mencari/filter produk, klik menuju Shopee. |
| **Bot Telegram (VPS)** | Layanan otomasi milik pemilik yang berjalan di VPS dan memanggil API website. | CRUD produk & kategori melalui REST API terautentikasi (`API Key`). |

---

## 4. Scope

### 4.1 In-Scope (Must-Have)
- **Katalog Publik (Layout Netflix + Style Duolingo):**
  - Hero banner produk unggulan/terbaru.
  - Baris kategori horizontal (*swimlanes*) dan tampilan grid saat filter/pencarian aktif.
  - Pencarian produk berdasarkan judul/kata kunci dan filter kategori.
  - Kartu produk menampilkan gambar otomatis, judul, kategori, harga/label opsional, dan tombol CTA taktil ke Shopee.
- **Redirect & Click Tracking:**
  - Endpoint/mekanisme redirect (`/go/[id]` atau link langsung dengan pencatatan klik) yang mencatat jumlah klik dan mengarahkan pengunjung ke `affiliateUrl`.
- **Auto-Image & Metadata Resolver:**
  - Resolve shortlink Shopee (`s.shopee.co.id`, `shope.ee`, `shopee.co.id`) untuk mengambil `og:image` dan `og:title` secara otomatis saat produk dibuat/di-refresh.
  - Fallback gambar placeholder yang rapi jika Shopee memblokir scraping, serta dukungan `imageUrl` opsional dari Bot Telegram.
- **Bot Ingestion REST API:**
  - Endpoint `POST /api/v1/products`, `GET /api/v1/products`, `PATCH /api/v1/products/[id]`, `DELETE /api/v1/products/[id]`, dan `POST /api/v1/preview` yang diproteksi Bearer API Key.
- **Deployment Vercel:**
  - Kompatibel dengan Vercel Serverless Functions + PostgreSQL.

### 4.2 In-Scope (Nice-to-Have)
- Endpoint `POST /api/v1/products/[id]/refresh-image` agar bot bisa memicu pengambilan ulang gambar jika sebelumnya gagal.
- Statistik ringkas jumlah produk & total klik via `GET /api/v1/stats` untuk dipantau lewat Bot Telegram.

### 4.3 Out-of-Scope (Dilarang di v1)
- **Halaman Admin Web / Dashboard Login:** Semua manajemen data dilakukan oleh Bot Telegram via API.
- Keranjang belanja, checkout, atau payment gateway di dalam website.
- Registrasi/login untuk pengunjung publik.
- Scraping massal terjadwal terhadap seluruh toko Shopee.

---

## 5. Kebutuhan Fungsional

| ID | Nama Fitur | Prioritas | Deskripsi & Acceptance Criteria |
|----|------------|-----------|---------------------------------|
| **FR-001** | **Tambah Produk via API Bot** | Must | Bot VPS mengirim `POST /api/v1/products` dengan `affiliateUrl` (wajib), `title` (opsional jika berhasil di-resolve), `category` (opsional, default `"Umum"`), `priceText` (opsional), `imageUrl` (opsional), `isFeatured` (opsional).<br>**AC:** Mengembalikan `201 Created` dengan data produk; jika `title`/`imageUrl` kosong, server otomatis mencoba mengekstrak dari `affiliateUrl`; menolak `401` jika API key tidak valid dan `400` jika URL tidak valid/bukan domain yang diizinkan. |
| **FR-002** | **Auto-Fetch Gambar & Metadata Link Shopee** | Must | Server melakukan HTTP resolve redirect pada `affiliateUrl` (hanya domain whitelist Shopee) untuk mendapatkan URL kanonik dan membaca meta tags (`og:image`, `og:title`).<br>**AC:** Jika `og:image` valid ditemukan, disimpan sebagai `imageUrl` dengan `imageStatus = "resolved"`. Jika diblokir WAF/timeout (maks 5 detik), produk tetap tersimpan dengan `imageStatus = "fallback"` dan menampilkan gambar fallback default tanpa membuat request gagal. |
| **FR-003** | **Update & Hapus Produk via API Bot** | Must | Bot VPS dapat mengubah (`PATCH /api/v1/products/[id]`) atau menghapus (`DELETE /api/v1/products/[id]`) produk.<br>**AC:** Mengembalikan `200 OK` saat berhasil, `404` jika ID tidak ada, `401` jika tanpa API Key valid. |
| **FR-004** | **Tampilan Katalog Ala Netflix + Style Duolingo** | Must | Halaman utama menampilkan Hero produk unggulan (`isFeatured` atau terbaru) dan daftar kategori dalam baris horizontal yang bisa di-scroll.<br>**AC:** Responsif di mobile (`>= 360px`) dan desktop (`>= 1280px`); kartu produk memiliki gambar dengan aspect-ratio konsisten, judul terpotong rapi (maks 2 baris), dan tombol CTA bergaya taktil Duolingo. |
| **FR-005** | **Pencarian & Filter Kategori** | Must | Pengunjung dapat mengetik kata kunci di kolom pencarian dan memilih pil kategori.<br>**AC:** Menampilkan hasil yang cocok dalam grid responsif; menampilkan empty state yang ramah jika tidak ada produk cocok. |
| **FR-006** | **Redirect ke Shopee & Hitung Klik** | Must | Mengklik kartu produk atau tombol CTA mengarahkan user ke `/go/[id]` yang menambah `clickCount` secara atomik di database lalu mengirim `302 Redirect` ke `affiliateUrl`.<br>**AC:** `clickCount` bertambah +1 setiap klik valid; user diarahkan ke link Shopee di tab baru (`target="_blank" rel="noopener noreferrer"`). |
| **FR-007** | **Endpoint Preview Link untuk Bot** | Should | `POST /api/v1/preview` menerima `{ url }` dan mengembalikan hasil ekstraksi `{ resolvedUrl, title, imageUrl, status }` tanpa menyimpan ke DB, agar bot bisa menampilkan preview sebelum posting ke Threads/katalog. |

---

## 6. Kebutuhan Non-Fungsional

| ID | Kategori | Target |
|----|----------|--------|
| **NFR-001** | **Keamanan (Auth & SSRF)** | Endpoint mutasi (`/api/v1/*`) wajib memvalidasi `Authorization: Bearer <BOT_API_KEY>` dengan perbandingan *constant-time*. Link resolver wajib memvalidasi whitelist hostname (`shopee.co.id`, `s.shopee.co.id`, `shope.ee`, `*.shp.ee`, `*.shopee.co.id`) dan memblokir IP privat/loopback (anti-SSRF). |
| **NFR-002** | **Performa** | Halaman katalog menggunakan ISR / caching Next.js agar TTFB cepat (`< 500ms` dari cache CDN Vercel); gambar eksternal memiliki `loading="lazy"` dan fallback error handling di client. |
| **NFR-003** | **Reliabilitas** | Jika link resolver Shopee gagal/timeout (`5000ms`), penambahan produk dari Bot Telegram tetap berhasil dengan status `fallback` (tidak memblokir workflow bot posting ke Threads). |
| **NFR-004** | **Aksesibilitas** | Kontras teks memenuhi WCAG AA, seluruh tombol/kartu dapat diakses keyboard, `alt` text gambar terisi dari judul produk. |
| **NFR-005** | **Kesesuaian Deployment** | Zero stateful filesystem dependency; seluruh state persisten tersimpan di PostgreSQL dan env vars Vercel. |

---

## 7. Alur Pengguna & Bot
1. **Alur Bot Telegram (VPS):**
   User kirim link affiliate Shopee ke Bot Telegram -> Bot memanggil `POST /api/v1/products` (dengan `Authorization: Bearer <KEY>`) -> Server me-resolve link & mengambil gambar + judul otomatis -> Data tersimpan di PostgreSQL -> Server membalas `201` dengan URL katalog & detail produk -> Bot lanjut posting ke Threads.
2. **Alur Pengunjung Publik:**
   Pengunjung membuka link katalog dari bio/postingan Threads -> Melihat Hero banner & baris kategori ala Netflix dengan gaya Duolingo -> Mencari atau memilih produk -> Klik CTA -> `/go/[id]` mencatat klik -> User diarahkan ke aplikasi/web Shopee.

---

## 8. Model Data (Ringkas)
- **Category:** `id`, `name`, `slug` (unique), `sortOrder`, `createdAt`
- **Product:** `id`, `title`, `affiliateUrl`, `resolvedUrl`, `imageUrl`, `imageStatus` (`resolved` | `manual` | `fallback`), `priceText` (opsional), `badge` (opsional, mis. `"Viral"`, `"Diskon"`), `isFeatured` (boolean), `clickCount` (integer, default 0), `categoryId` (FK), `createdAt`, `updatedAt`

---

## 9. Autentikasi & Otorisasi
- **Publik:** Read-only (`GET /`, `GET /go/[id]`). Tidak ada endpoint admin UI.
- **Bot API:** Header `Authorization: Bearer <BOT_API_KEY>` dicocokkan dengan `process.env.BOT_API_KEY` di server pada setiap request `POST`, `PATCH`, `DELETE`, dan `GET /api/v1/stats`.

---

## 10. Integrasi & Dependensi
- **Bot Telegram (VPS milik user):** Klien eksternal yang memanggil REST API website.
- **Shopee Link / OpenGraph:** Sumber metadata gambar dan judul otomatis (melalui HTTP fetch berbatas timeout & whitelist domain).
- **Vercel:** Platform hosting Next.js (Frontend + Serverless API Routes).
- **PostgreSQL (Neon / Supabase):** Penyimpanan persisten via Prisma ORM.

---

## 11. Asumsi, Risiko & Known Issues
- **Risiko Utama — Anti-Bot/WAF Shopee:** Shopee dapat memblokir request server dari IP datacenter Vercel (`403`/`captcha`). **Mitigasi:**
  1. Timeout pendek (`5s`) dan graceful fallback ke gambar placeholder menarik.
  2. API mengizinkan bot mengirim `imageUrl` secara eksplisit (misal jika VPS bot mengambil gambar/screenshot atau user mengirim foto di Telegram).
  3. Mendukung endpoint refresh gambar (`PATCH` / `refresh-image`).
- **Gambar CDN Shopee (`down-id.img.susercontent.com`):** Gunakan tag `<img>` standar atau konfigurasi `next/image` `remotePatterns` yang mengizinkan domain CDN Shopee serta `onError` fallback di UI.

---

## 12. Kriteria Sukses (Terukur)
1. Bot Telegram di VPS berhasil menambahkan produk hanya dengan mengirim `affiliateUrl` dan mendapatkan response `201`.
2. Gambar produk otomatis tampil di katalog untuk link yang mengembalikan `og:image`, dan tampil rapi dengan fallback jika link diblokir WAF.
3. Klik produk mengarahkan pengunjung ke `affiliateUrl` Shopee dan `clickCount` di DB bertambah tepat +1.
4. Aplikasi ter-build bersih (`next build` exit code 0) dan siap dideploy ke Vercel.

---

## 13. Riwayat Perubahan
| Versi | Tanggal | Perubahan |
|-------|---------|-----------|
| 1.0 | 2026-11-30 | Dokumen PRD awal disusun berdasarkan wawancara Mode A. |
