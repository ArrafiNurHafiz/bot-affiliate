"use client";

import { useState } from "react";
import { ShoppingBag } from "lucide-react";

interface ProductImageProps {
  src: string | null;
  alt: string;
  className?: string;
}

export function ProductImage({ src, alt, className = "" }: ProductImageProps) {
  const [hasError, setHasError] = useState(false);

  if (!src || hasError) {
    return (
      <div
        className={`flex flex-col items-center justify-center bg-[var(--bg-hero)] text-[var(--brand-primary)] ${className}`}
        role="img"
        aria-label={alt}
      >
        <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[var(--bg-card)] border-2 border-[var(--border-default)] shadow-[0_3px_0_var(--border-default)]">
          <ShoppingBag className="h-7 w-7" strokeWidth={2.25} />
        </div>
        <span className="mt-2 px-3 text-center text-xs font-bold text-[var(--text-secondary)]">
          Produk Shopee
        </span>
      </div>
    );
  }

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={alt}
      loading="lazy"
      decoding="async"
      onError={() => setHasError(true)}
      className={`object-cover ${className}`}
    />
  );
}
