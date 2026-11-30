# Interview Notes — Katalog Affiliate Shopee

Tanggal: 2026-11-30
Mode: Mode A (Proyek Baru)
Status: Disetujui oleh User (dasar penyusunan PRD, Design System, dan Arsitektur)

---

## Ringkasan Jawaban Wawancara

| # | Topik | Hasil / Keputusan |
|---|-------|-------------------|
| 1 | **Tujuan & Masalah** | Membuat website katalog produk affiliate Shopee yang otomatis menampilkan gambar produk dari link affiliate, dan mengarahkan pengunjung ke Shopee saat produk diklik. |
| 2 | **Pengelolaan Data** | **Tidak ada halaman Admin Web.** Seluruh pengelolaan produk (tambah, ubah, hapus) diatur sepenuhnya melalui **Bot Telegram** yang berjalan di VPS milik user (bot juga bertugas posting ke Threads), terhubung ke website via **REST API terproteksi**. |
| 3 | **Gambar Otomatis dari Link** | User menyerahkan pendekatan teknis terbaik (*rekomendasi agent*). Dipilih: **Server-side Link Resolver & Metadata Extractor** (resolve shortlink `s.shopee.co.id` / `shope.ee` -> ekstrak `og:image` / `og:title` / JSON-LD) dengan **proteksi SSRF**, **dukungan `image_url` opsional** dari bot, dan **fallback placeholder/retry** jika Shopee WAF memblokir fetch. |
| 4 | **Hosting & Platform** | Wajib dapat di-host di **Vercel** (serverless). |
| 5 | **Stack Teknologi** | Bebas sesuai rekomendasi: **Next.js (App Router, TypeScript) + Tailwind CSS + PostgreSQL (Neon/Supabase via Prisma ORM)**. |
| 6 | **Tampilan & Referensi** | **Layout & Tata Letak:** mengambil referensi dari **Netflix** (Hero banner produk unggulan, baris/carousel kategori horizontal, kartu produk interaktif). **Style & Estetika:** mengambil referensi dari **Duolingo** (playful, kontras tinggi, sudut membulat `12px–16px`, tombol taktil 3D dengan border bawah, tipografi ramah). |
| 7 | **Bahasa UI** | Bahasa Indonesia. |

---

## Asumsi yang Dicatat
1. Bot Telegram di VPS mampu melakukan HTTP `POST`/`PATCH`/`DELETE` request dengan header `Authorization: Bearer <API_KEY>` ke endpoint website di Vercel.
2. Pengunjung publik tidak memerlukan akun/login untuk melihat katalog atau mengklik produk ke Shopee.
3. Database menggunakan PostgreSQL serverless (seperti Neon atau Supabase) yang kompatibel dengan Vercel Functions.
