# ShopCatalog — Katalog Affiliate Shopee

Website katalog produk affiliate Shopee dengan tata letak ala **Netflix** (Hero Banner + kategori horizontal) dan gaya visual **Duolingo** (kartu membulat, tombol taktil 3D), terintegrasi langsung dengan **Bot Telegram di VPS** melalui REST API dan siap dideploy ke **Vercel**.

---

## Fitur Utama
- **Katalog Publik (Netflix × Duolingo):** Hero produk unggulan, baris kategori horizontal (*swimlanes*), pencarian instan, dan filter kategori.
- **Auto-Fetch Gambar dari Link Shopee:** Saat bot mengirim link Shopee (`s.shopee.co.id`, `shope.ee`, `shopee.co.id`), server otomatis me-resolve redirect dan mengekstrak `og:image` serta `og:title` (dengan proteksi anti-SSRF & fallback aman jika diblokir WAF Shopee).
- **Click Tracking & Redirect:** Mengklik produk mengarahkan ke `/go/[id]`, menambah `clickCount` secara atomik di PostgreSQL, lalu `302 Redirect` ke link affiliate Shopee.
- **Bot Ingestion API:** Manajemen penuh (tambah, ubah, hapus, preview, statistik) melalui REST API terproteksi Bearer Token (`BOT_API_KEY`) tanpa halaman admin web.

---

## Setup Lokal & Vercel

1. **Salin environment variables:**
   ```bash
   cp .env.example .env
   ```
   Isi `DATABASE_URL` (PostgreSQL dari Neon / Supabase) dan `BOT_API_KEY` (string acak minimal 32 karakter).

2. **Install & migrasi database:**
   ```bash
   npm install
   npx prisma db push
   ```

3. **Jalankan development server:**
   ```bash
   npm run dev
   ```

4. **Deploy ke Vercel:**
   - Hubungkan repo ke Vercel.
   - Tambahkan `DATABASE_URL`, `BOT_API_KEY`, dan `NEXT_PUBLIC_SITE_NAME` di **Vercel Environment Variables**.
   - Build command default (`npm run build` / `prisma generate && next build`) akan berjalan otomatis.

---

## Integrasi Bot Telegram (VPS)

Semua endpoint `/api/v1/*` wajib menyertakan header:
```http
Authorization: Bearer <BOT_API_KEY>
Content-Type: application/json
```

### 1. Tambah Produk (`POST /api/v1/products`)
Cukup kirim `affiliateUrl` — judul dan gambar otomatis diambil jika tidak diisi:
```json
{
  "affiliateUrl": "https://s.shopee.co.id/xxxxx",
  "category": "Elektronik",
  "priceText": "Rp 149.000",
  "badge": "Viral",
  "isFeatured": false
}
```
Jika Anda ingin mengirim gambar/judul manual dari bot, tambahkan `"title"` dan/atau `"imageUrl"`.

### 2. Preview Link (`POST /api/v1/preview`)
```json
{ "url": "https://s.shopee.co.id/xxxxx" }
```

### 3. Update / Hapus Produk
- `PATCH /api/v1/products/:id`
- `DELETE /api/v1/products/:id`
- `GET /api/v1/products`
- `GET /api/v1/stats`
