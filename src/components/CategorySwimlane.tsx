"use client";

import { useRef } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import type { CatalogCategorySection } from "@/lib/db/catalogService";
import { ProductCard } from "./ProductCard";

interface CategorySwimlaneProps {
  section: CatalogCategorySection;
  onSelectCategory: (slug: string) => void;
}

export function CategorySwimlane({
  section,
  onSelectCategory,
}: CategorySwimlaneProps) {
  const trackRef = useRef<HTMLDivElement>(null);

  const scrollByAmount = (direction: "left" | "right") => {
    if (!trackRef.current) return;
    const distance = direction === "left" ? -360 : 360;
    trackRef.current.scrollBy({ left: distance, behavior: "smooth" });
  };

  return (
    <section
      aria-labelledby={`cat-${section.slug}`}
      className="mx-auto max-w-7xl px-4 sm:px-8"
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <h2
            id={`cat-${section.slug}`}
            className="text-lg sm:text-xl font-extrabold text-[var(--text-primary)]"
          >
            {section.name}
          </h2>
          <span className="rounded-[var(--radius-pill)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-xs font-extrabold text-[var(--text-secondary)]">
            {section.products.length}
          </span>
        </div>

        <button
          type="button"
          onClick={() => onSelectCategory(section.slug)}
          className="text-xs sm:text-sm font-extrabold text-[var(--accent-blue)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent-blue)]"
        >
          Lihat Semua
        </button>
      </div>

      <div className="relative group">
        <button
          type="button"
          onClick={() => scrollByAmount("left")}
          aria-label={`Geser kiri kategori ${section.name}`}
          className="duo-btn-outline absolute -left-3 top-1/2 z-20 hidden -translate-y-1/2 p-2 md:group-hover:flex items-center justify-center"
        >
          <ChevronLeft className="h-5 w-5" strokeWidth={2.5} />
        </button>

        <div
          ref={trackRef}
          className="no-scrollbar flex gap-3.5 overflow-x-auto pb-2 snap-x snap-mandatory sm:gap-4"
        >
          {section.products.map((product) => (
            <ProductCard key={product.id} product={product} compact />
          ))}
        </div>

        <button
          type="button"
          onClick={() => scrollByAmount("right")}
          aria-label={`Geser kanan kategori ${section.name}`}
          className="duo-btn-outline absolute -right-3 top-1/2 z-20 hidden -translate-y-1/2 p-2 md:group-hover:flex items-center justify-center"
        >
          <ChevronRight className="h-5 w-5" strokeWidth={2.5} />
        </button>
      </div>
    </section>
  );
}
