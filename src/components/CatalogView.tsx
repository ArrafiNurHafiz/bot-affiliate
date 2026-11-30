"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Search, ShoppingBag, X } from "lucide-react";
import type {
  CatalogCategorySection,
  CatalogProductDTO,
} from "@/lib/db/catalogService";
import { HeroBanner } from "./HeroBanner";
import { CategorySwimlane } from "./CategorySwimlane";
import { ProductCard } from "./ProductCard";

interface CatalogViewProps {
  siteName: string;
  featured: CatalogProductDTO | null;
  sections: CatalogCategorySection[];
  allProducts: CatalogProductDTO[];
}

export function CatalogView({
  siteName,
  featured,
  sections,
  allProducts,
}: CatalogViewProps) {
  const [query, setQuery] = useState("");
  const [activeCategory, setActiveCategory] = useState<string>("all");
  const searchInputRef = useRef<HTMLInputElement>(null);

  const heroPool = useMemo(() => {
    const withImage = allProducts.filter((p) => Boolean(p.imageUrl));
    if (withImage.length > 0) return withImage;
    if (allProducts.length > 0) return allProducts;
    return featured ? [featured] : [];
  }, [allProducts, featured]);

  const [heroIndex, setHeroIndex] = useState(0);

  useEffect(() => {
    if (heroPool.length <= 1) return;
    setHeroIndex(Math.floor(Math.random() * heroPool.length));
    const timer = window.setInterval(() => {
      setHeroIndex((prev) => {
        if (heroPool.length <= 1) return 0;
        let next = Math.floor(Math.random() * heroPool.length);
        if (next === prev) {
          next = (prev + 1) % heroPool.length;
        }
        return next;
      });
    }, 10000);
    return () => window.clearInterval(timer);
  }, [heroPool]);

  const activeHero = heroPool[heroIndex] ?? featured;

  const isFiltered = query.trim().length > 0 || activeCategory !== "all";

  const filteredProducts = useMemo(() => {
    const q = query.trim().toLowerCase();
    return allProducts.filter((item) => {
      const matchesCategory =
        activeCategory === "all" || item.category.slug === activeCategory;
      const matchesQuery =
        !q ||
        item.title.toLowerCase().includes(q) ||
        item.category.name.toLowerCase().includes(q) ||
        (item.badge?.toLowerCase().includes(q) ?? false);
      return matchesCategory && matchesQuery;
    });
  }, [allProducts, activeCategory, query]);

  const resetFilters = () => {
    setQuery("");
    setActiveCategory("all");
  };

  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg-canvas)]">
      {/* Sticky Header */}
      <header className="sticky top-0 z-30 border-b-2 border-[var(--border-default)] bg-[var(--bg-canvas)]/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-3 px-4 sm:px-8">
          <button
            type="button"
            onClick={resetFilters}
            className="flex shrink-0 items-center gap-2 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent-blue)]"
          >
            <span className="flex h-9 w-9 items-center justify-center rounded-[var(--radius-sm)] border-2 border-[var(--brand-primary-shadow)] bg-[var(--brand-primary)] text-[var(--text-inverse)] shadow-[0_2px_0_var(--brand-primary-shadow)]">
              <ShoppingBag className="h-5 w-5" strokeWidth={2.5} />
            </span>
            <span className="text-lg font-extrabold tracking-tight text-[var(--text-primary)]">
              {siteName}
            </span>
          </button>

          <div className="relative flex-1 max-w-md">
            <Search
              className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)]"
              strokeWidth={2.5}
            />
            <input
              ref={searchInputRef}
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Cari produk incaranmu..."
              aria-label="Cari produk"
              className="w-full rounded-[var(--radius-md)] border-2 border-[var(--border-default)] bg-[var(--bg-surface)] py-2 pl-10 pr-9 text-sm font-bold text-[var(--text-primary)] placeholder:text-[var(--text-secondary)] focus:border-[var(--accent-blue)] focus:bg-[var(--bg-card)] focus:outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label="Hapus pencarian"
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-full p-1 text-[var(--text-secondary)] hover:bg-[var(--border-default)]"
              >
                <X className="h-3.5 w-3.5" strokeWidth={2.5} />
              </button>
            )}
          </div>
        </div>
      </header>

      <main className="flex-1 pb-14">
        {/* Hero Banner always visible in default view (featured product or brand welcome) */}
        {!isFiltered && (
          <HeroBanner
            siteName={siteName}
            product={activeHero}
            onFocusSearch={() => searchInputRef.current?.focus()}
          />
        )}

        {/* Category Pills */}
        {sections.length > 0 && (
          <nav
            aria-label="Filter kategori"
            className="mx-auto max-w-7xl px-4 pt-5 sm:px-8"
          >
            <div className="no-scrollbar flex items-center gap-2 overflow-x-auto pb-2">
              <button
                type="button"
                onClick={() => setActiveCategory("all")}
                className={`shrink-0 rounded-[var(--radius-pill)] border-2 px-4 py-1.5 text-xs sm:text-sm font-extrabold transition ${
                  activeCategory === "all"
                    ? "border-[var(--accent-blue-shadow)] bg-[var(--accent-blue)] text-[var(--text-inverse)] shadow-[0_3px_0_var(--accent-blue-shadow)]"
                    : "border-[var(--border-default)] bg-[var(--bg-card)] text-[var(--text-primary)] hover:border-[var(--border-strong)]"
                }`}
              >
                Semua
              </button>
              {sections.map((sec) => {
                const isActive = activeCategory === sec.slug;
                return (
                  <button
                    key={sec.id}
                    type="button"
                    onClick={() => setActiveCategory(sec.slug)}
                    className={`shrink-0 rounded-[var(--radius-pill)] border-2 px-4 py-1.5 text-xs sm:text-sm font-extrabold transition ${
                      isActive
                        ? "border-[var(--accent-blue-shadow)] bg-[var(--accent-blue)] text-[var(--text-inverse)] shadow-[0_3px_0_var(--accent-blue-shadow)]"
                        : "border-[var(--border-default)] bg-[var(--bg-card)] text-[var(--text-primary)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    {sec.name}
                  </button>
                );
              })}
            </div>
          </nav>
        )}

        {/* Content Area */}
        {allProducts.length === 0 ? (
          <section className="mx-auto max-w-lg px-4 py-16 text-center">
            <div className="duo-card p-8">
              <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-[var(--bg-hero)] text-[var(--brand-primary)]">
                <ShoppingBag className="h-8 w-8" strokeWidth={2.25} />
              </div>
              <h2 className="mt-4 text-xl font-extrabold text-[var(--text-primary)]">
                Katalog Masih Kosong
              </h2>
              <p className="mt-2 text-sm font-semibold text-[var(--text-secondary)]">
                Kirim link produk Shopee melalui Bot Telegram untuk mulai
                mengisi katalog secara otomatis.
              </p>
            </div>
          </section>
        ) : isFiltered ? (
          <section className="mx-auto max-w-7xl px-4 pt-5 sm:px-8">
            <div className="mb-4 flex items-center justify-between">
              <p className="text-sm font-extrabold text-[var(--text-secondary)]">
                Menampilkan {filteredProducts.length} produk
              </p>
              <button
                type="button"
                onClick={resetFilters}
                className="text-xs sm:text-sm font-extrabold text-[var(--accent-blue)] hover:underline"
              >
                Reset Filter
              </button>
            </div>

            {filteredProducts.length === 0 ? (
              <div className="duo-card mx-auto max-w-md p-8 text-center">
                <h2 className="text-lg font-extrabold text-[var(--text-primary)]">
                  Produk tidak ditemukan
                </h2>
                <p className="mt-1.5 text-sm font-semibold text-[var(--text-secondary)]">
                  Coba kata kunci lain atau pilih kategori berbeda.
                </p>
                <button
                  type="button"
                  onClick={resetFilters}
                  className="duo-btn-primary mt-4 px-5 py-2 text-sm font-extrabold"
                >
                  Tampilkan Semua
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 sm:gap-4">
                {filteredProducts.map((product) => (
                  <ProductCard key={product.id} product={product} />
                ))}
              </div>
            )}
          </section>
        ) : (
          <div className="mt-6 space-y-8">
            {sections.map((section) => (
              <CategorySwimlane
                key={section.id}
                section={section}
                onSelectCategory={(slug) => setActiveCategory(slug)}
              />
            ))}
          </div>
        )}
      </main>

      <footer className="border-t-2 border-[var(--border-default)] bg-[var(--bg-surface)] py-6 text-center text-xs font-bold text-[var(--text-secondary)]">
        <p>
          {siteName} • Klik produk untuk langsung menuju halaman resmi Shopee.
        </p>
      </footer>
    </div>
  );
}
