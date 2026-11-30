import { ExternalLink, Sparkles } from "lucide-react";
import type { CatalogProductDTO } from "@/lib/db/catalogService";
import { ProductImage } from "./ProductImage";

interface HeroBannerProps {
  product: CatalogProductDTO;
}

export function HeroBanner({ product }: HeroBannerProps) {
  return (
    <section
      aria-label="Produk Unggulan"
      className="mx-auto max-w-7xl px-4 pt-5 sm:px-8 sm:pt-7"
    >
      <div className="overflow-hidden rounded-[var(--radius-xl)] border-2 border-[var(--border-default)] bg-[var(--bg-hero)] p-5 shadow-[0_6px_0_var(--border-default)] sm:p-8">
        <div className="grid grid-cols-1 items-center gap-6 md:grid-cols-12">
          <div className="md:col-span-7 space-y-3 sm:space-y-4">
            <div className="inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border-2 border-[var(--brand-secondary-shadow)] bg-[var(--brand-secondary)] px-3 py-1 text-xs font-extrabold uppercase tracking-wide text-[var(--text-inverse)]">
              <Sparkles className="h-3.5 w-3.5" strokeWidth={2.5} />
              <span>Pilihan Unggulan • {product.category.name}</span>
            </div>

            <h1 className="text-[clamp(1.5rem,3vw,2.25rem)] font-extrabold leading-[1.2] text-[var(--text-primary)]">
              {product.title}
            </h1>

            {product.priceText && (
              <p className="text-lg font-extrabold text-[var(--brand-primary)] sm:text-xl">
                {product.priceText}
              </p>
            )}

            <p className="max-w-xl text-sm font-semibold leading-relaxed text-[var(--text-secondary)]">
              Klik tombol di bawah untuk langsung melihat detail, ulasan, dan
              promo terbaru produk ini di aplikasi atau situs resmi Shopee.
            </p>

            <div className="pt-1">
              <a
                href={`/go/${product.id}`}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`Buka ${product.title} di Shopee`}
                className="duo-btn-primary inline-flex items-center justify-center gap-2 px-6 py-3 text-sm sm:text-base font-extrabold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent-blue)]"
              >
                <span>Beli di Shopee Sekarang</span>
                <ExternalLink className="h-4 w-4" strokeWidth={2.5} />
              </a>
            </div>
          </div>

          <div className="md:col-span-5 flex justify-center">
            <div className="aspect-square w-full max-w-[280px] overflow-hidden rounded-[var(--radius-lg)] border-2 border-[var(--border-default)] bg-[var(--bg-card)] shadow-[0_6px_0_var(--border-default)]">
              <ProductImage
                src={product.imageUrl}
                alt={product.title}
                className="h-full w-full"
              />
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
