import { ExternalLink } from "lucide-react";
import type { CatalogProductDTO } from "@/lib/db/catalogService";
import { ProductImage } from "./ProductImage";

interface ProductCardProps {
  product: CatalogProductDTO;
  compact?: boolean;
}

export function ProductCard({ product, compact = false }: ProductCardProps) {
  return (
    <article
      className={`duo-card flex flex-col justify-between overflow-hidden ${
        compact ? "w-[176px] sm:w-[216px] shrink-0 snap-start" : "w-full"
      }`}
    >
      <div>
        <div className="relative aspect-square w-full overflow-hidden border-b-2 border-[var(--border-default)] bg-[var(--bg-surface)]">
          <ProductImage
            src={product.imageUrl}
            alt={product.title}
            className="h-full w-full"
          />
          {product.badge && (
            <span className="absolute left-2.5 top-2.5 z-10 rounded-[var(--radius-sm)] border-2 border-[var(--text-primary)] bg-[var(--accent-gold)] px-2 py-0.5 text-[11px] font-extrabold uppercase tracking-wide text-[var(--text-primary)]">
              {product.badge}
            </span>
          )}
        </div>

        <div className="p-3">
          <p className="text-[11px] font-extrabold uppercase tracking-wider text-[var(--accent-blue)]">
            {product.category.name}
          </p>
          <h3 className="mt-1 line-clamp-2 min-h-[2.625rem] text-[15px] font-bold leading-[1.35] text-[var(--text-primary)]">
            {product.title}
          </h3>
          {product.priceText && (
            <p className="mt-1.5 text-sm font-extrabold text-[var(--brand-primary)]">
              {product.priceText}
            </p>
          )}
        </div>
      </div>

      <div className="px-3 pb-3 pt-1">
        <a
          href={`/go/${product.id}`}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Buka ${product.title} di Shopee`}
          className="duo-btn-primary flex w-full items-center justify-center gap-1.5 px-3 py-2 text-xs sm:text-sm font-extrabold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent-blue)]"
        >
          <span>Cek di Shopee</span>
          <ExternalLink className="h-3.5 w-3.5" strokeWidth={2.5} />
        </a>
      </div>
    </article>
  );
}
