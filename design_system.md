# Design System — ShopCatalog (Netflix Layout × Duolingo Style)

Versi: 1.0 | Tanggal: 2026-11-30 | Acuan: `PRD.md@v1.0`

---

## 1. Prinsip Desain
1. **Struktur & Eksplorasi Ala Netflix:** Konten disusun dalam *Hero Featured Banner* di bagian atas, diikuti baris-baris kategori horizontal (*swimlanes*) yang mudah di-scroll di mobile maupun desktop, serta tampilan *grid* saat pencarian/filter aktif.
2. **Estetika Ramah & Taktil Ala Duolingo:** Permukaan terang yang bersih, sudut membulat tegas (`12px–16px`), border solid tipis, dan tombol 3D taktil (*chunky bottom border* yang terasa "ditekan" saat diklik).
3. **Mobile-First & Fokus Konversi:** Mayoritas pengunjung datang dari tautan Threads/Telegram di ponsel. Setiap kartu produk harus cepat dipindai: gambar jelas, judul singkat, kategori/harga, dan tombol CTA ke Shopee yang langsung terlihat.
4. **Kepatuhan Token:** Kode UI **dilarang** memakai nilai warna, spacing, atau radius hardcode di luar token yang didefinisikan di dokumen ini.

---

## 2. Design Tokens

### 2.1 Warna (Light-First Playful Palette)
| Token | Nilai Hex | Peran & Kontras |
|-------|-----------|-----------------|
| `--bg-canvas` | `#FFFFFF` | Latar utama halaman |
| `--bg-surface` | `#F7F7F7` | Latar sekunder / area pencarian / badge netral |
| `--bg-card` | `#FFFFFF` | Latar kartu produk |
| `--bg-hero` | `#FFF4EC` | Latar lembut untuk Hero Banner |
| `--text-primary` | `#3C3C3C` | Teks utama (rasio kontras > 10:1 di atas `#FFFFFF`) |
| `--text-secondary` | `#777777` | Subjudul, metadata, placeholder |
| `--text-inverse` | `#FFFFFF` | Teks di atas tombol berwarna |
| `--border-default` | `#E5E5E5` | Garis tepi kartu & input (2px solid) |
| `--border-strong` | `#AFAFAF` | Garis tepi hover/aktif netral |
| `--brand-primary` | `#EE4D2D` | Aksen utama Shopee (CTA Beli di Shopee) |
| `--brand-primary-shadow` | `#C83519` | Border bawah 3D tombol primary |
| `--brand-secondary` | `#58CC02` | Aksen Duolingo Green (badge "Pilihan", status sukses) |
| `--brand-secondary-shadow` | `#46A302` | Border bawah 3D tombol/badge sekunder |
| `--accent-blue` | `#1CB0F6` | Fokus keyboard, link aktif, filter terpilih |
| `--accent-blue-shadow` | `#1899D6` | Border bawah 3D elemen biru |
| `--accent-gold` | `#FFC800` | Badge unggulan / rating / "Viral" |
| `--semantic-danger` | `#FF4B4B` | Error / gagal |
| `--semantic-warning` | `#FF9600` | Peringatan / fallback notice |

### 2.2 Tipografi
- **Font Utama:** `'Nunito'`, `'Plus Jakarta Sans'`, `system-ui`, `sans-serif` (tebal, membulat, ramah ala Duolingo).
- **Skala Ukuran:**
  - `--text-hero`: `clamp(1.5rem, 3vw, 2.25rem)` / `800` (ExtraBold), line-height `1.2`
  - `--text-section`: `1.25rem` (`20px`) / `800`, line-height `1.3`
  - `--text-card-title`: `0.9375rem` (`15px`) / `700`, line-height `1.35` (maks 2 baris + `line-clamp-2`)
  - `--text-body`: `0.875rem` (`14px`) / `600`, line-height `1.5`
  - `--text-caption`: `0.75rem` (`12px`) / `700`, uppercase tracking `0.04em` untuk label/badge

### 2.3 Spacing, Radius, Shadow & Breakpoint
- **Spacing:** Skala 4px (`4`, `8`, `12`, `16`, `20`, `24`, `32`, `48`).
- **Radius:**
  - `--radius-sm`: `10px` (badge/tag kecil)
  - `--radius-md`: `14px` (tombol, input)
  - `--radius-lg`: `18px` (kartu produk)
  - `--radius-xl`: `24px` (Hero Banner)
  - `--radius-pill`: `9999px` (category pill)
- **Shadow / Tactile 3D Border (Khas Duolingo):**
  - Kartu default: `border: 2px solid var(--border-default); box-shadow: 0 4px 0 var(--border-default);`
  - Kartu hover: `transform: translateY(-2px); box-shadow: 0 6px 0 var(--border-strong);`
  - Tombol 3D: `border-bottom: 4px solid <shadow-color>;` -> saat `:active`: `transform: translateY(2px); border-bottom-width: 2px;`
- **Breakpoints:** `sm: 640px`, `md: 768px`, `lg: 1024px`, `xl: 1280px`.
- **Z-Index:** Base `0`, Card overlay/badge `10`, Carousel arrow `20`, Sticky Header `30`, Toast/Modal `50`.

---

## 3. Komponen & State

| Komponen | Varian | State Wajib |
|----------|--------|-------------|
| **TactileButton** | `primary` (Shopee Orange), `secondary` (Duolingo Green), `outline` (Putih + border) | `default`, `hover`, `active` (tertekan 2px), `disabled`, `loading` |
| **SearchBar** | Sticky/Header search input | `default`, `focus` (ring `--accent-blue`), `filled` (dengan tombol clear `×`) |
| **CategoryPill** | `default`, `active` (biru taktil) | `default`, `hover`, `active`, `focus-visible` |
| **HeroBanner** | Produk unggulan (`isFeatured`) dengan layout 2 kolom (Desktop) / bertumpuk (Mobile) ala Netflix | `loaded`, `fallback-image`, `empty` (sembunyikan jika katalog kosong) |
| **CategorySwimlane** | Baris horizontal scrollable ala Netflix dengan tombol geser kiri/kanan di desktop | `default`, `scrollable-left/right`, `loading-skeleton` |
| **ProductCard** | Kartu vertikal: Rasio gambar `1:1`, badge opsional, judul 2 baris, harga opsional, tombol CTA "Lihat di Shopee" | `default`, `hover`, `image-loading`, `image-fallback` (SVG placeholder produk rapi) |
| **EmptyState** | Ilustrasi ikon + pesan ramah + tombol reset filter | `no-products`, `no-search-results` |

---

## 4. Layout & Grid
- **Header:** Sticky top (`height: 64px`), logo brand + SearchBar + tombol reset cepat.
- **Hero Section:** Maks lebar `1280px`, padding horizontal `16px` (mobile) / `32px` (desktop).
- **Category Filter Bar:** Horizontal scrollable pill list di bawah Hero.
- **Katalog Mode Default (Netflix Swimlanes):** Setiap kategori dirender sebagai satu baris horizontal (`flex` + `overflow-x-auto` + `snap-x` di mobile; kartu lebar tetap `176px` di mobile, `220px` di desktop).
- **Katalog Mode Pencarian / Filter Aktif:** Berubah menjadi responsive CSS Grid (`grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4`).

---

## 5. Ikonografi & Aksesibilitas
- **Ikon:** Menggunakan `lucide-react` dengan stroke tebal (`strokeWidth={2.25}`) agar selaras dengan gaya chunky Duolingo.
- **Aksesibilitas:**
  - Semua gambar produk memiliki `alt={product.title}`.
  - Link CTA menggunakan `<a>` semantik dengan `target="_blank" rel="noopener noreferrer"` dan `aria-label="Buka [Nama Produk] di Shopee"`.
  - Mendukung navigasi keyboard (`Tab`, `Enter`) dengan outline fokus jelas (`2px solid var(--accent-blue)`).
  - Animasi hover/tekan menghormati `@media (prefers-reduced-motion: reduce)`.

---

## 6. Tone, Copywriting & Do/Don't
- **Bahasa:** Bahasa Indonesia santai, ramah, dan langsung ke tujuan. Contoh CTA: `"Cek di Shopee"`, `"Lihat Promo"`, `"Cari produk incaranmu..."`.
- **Do:**
  - Gunakan badge singkat (`"Viral"`, `"Hemat"`, `"Favorit"`).
  - Pastikan gambar fallback terlihat estetik (ikon tas belanja di atas latar pastel `--bg-hero`).
- **Don't:**
  - Jangan gunakan teks terlalu kecil (`< 12px`) atau kontras rendah.
  - Jangan menumpuk terlalu banyak teks di dalam kartu produk (maksimal: badge, judul 2 baris, harga, 1 tombol CTA).
