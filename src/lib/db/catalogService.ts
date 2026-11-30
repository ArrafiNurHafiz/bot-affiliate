import { ImageStatus } from "@prisma/client";
import { prisma } from "./prisma";
import { resolveShopeeMetadata } from "@/lib/resolver/shopeeResolver";
import type {
  CreateProductInput,
  UpdateProductInput,
} from "@/lib/validation/productSchema";

export interface CatalogProductDTO {
  id: string;
  title: string;
  affiliateUrl: string;
  resolvedUrl: string | null;
  imageUrl: string | null;
  imageStatus: ImageStatus;
  priceText: string | null;
  badge: string | null;
  isFeatured: boolean;
  clickCount: number;
  category: {
    id: string;
    name: string;
    slug: string;
  };
  createdAt: string;
}

export interface CatalogCategorySection {
  id: string;
  name: string;
  slug: string;
  products: CatalogProductDTO[];
}

export function slugifyCategory(name: string): string {
  const slug = name
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "umum";
}

function serializeProduct(row: {
  id: string;
  title: string;
  affiliateUrl: string;
  resolvedUrl: string | null;
  imageUrl: string | null;
  imageStatus: ImageStatus;
  priceText: string | null;
  badge: string | null;
  isFeatured: boolean;
  clickCount: number;
  category: { id: string; name: string; slug: string };
  createdAt: Date;
}): CatalogProductDTO {
  return {
    id: row.id,
    title: row.title,
    affiliateUrl: row.affiliateUrl,
    resolvedUrl: row.resolvedUrl,
    imageUrl: row.imageUrl,
    imageStatus: row.imageStatus,
    priceText: row.priceText,
    badge: row.badge,
    isFeatured: row.isFeatured,
    clickCount: row.clickCount,
    category: {
      id: row.category.id,
      name: row.category.name,
      slug: row.category.slug,
    },
    createdAt: row.createdAt.toISOString(),
  };
}

async function upsertCategory(categoryName?: string) {
  const name = categoryName?.trim() || "Umum";
  const slug = slugifyCategory(name);
  return prisma.category.upsert({
    where: { slug },
    update: {},
    create: { name, slug },
  });
}

export async function createProductFromBot(input: CreateProductInput) {
  const needsResolution = !input.imageUrl || !input.title;
  const resolved = needsResolution
    ? await resolveShopeeMetadata(input.affiliateUrl)
    : null;

  const finalImageUrl = input.imageUrl ?? resolved?.imageUrl ?? null;
  const imageStatus: ImageStatus = input.imageUrl
    ? "manual"
    : resolved?.imageUrl
      ? "resolved"
      : "fallback";

  const finalTitle =
    input.title?.trim() ||
    resolved?.title ||
    "Produk Pilihan Shopee";

  const category = await upsertCategory(input.category);

  const created = await prisma.product.create({
    data: {
      title: finalTitle,
      affiliateUrl: input.affiliateUrl,
      resolvedUrl: resolved?.resolvedUrl ?? null,
      imageUrl: finalImageUrl,
      imageStatus,
      priceText: input.priceText ?? null,
      badge: input.badge ?? null,
      isFeatured: input.isFeatured ?? false,
      categoryId: category.id,
    },
    include: { category: true },
  });

  return {
    product: serializeProduct(created),
    resolutionNote: resolved?.reason ?? null,
  };
}

export async function updateProductFromBot(
  id: string,
  input: UpdateProductInput
) {
  const existing = await prisma.product.findUnique({ where: { id } });
  if (!existing) return null;

  let categoryId = existing.categoryId;
  if (input.category) {
    const cat = await upsertCategory(input.category);
    categoryId = cat.id;
  }

  let imageStatus = existing.imageStatus;
  if (input.imageUrl !== undefined) {
    imageStatus = input.imageUrl ? "manual" : "fallback";
  }

  const updated = await prisma.product.update({
    where: { id },
    data: {
      ...(input.title !== undefined && { title: input.title }),
      ...(input.priceText !== undefined && { priceText: input.priceText }),
      ...(input.badge !== undefined && { badge: input.badge }),
      ...(input.imageUrl !== undefined && {
        imageUrl: input.imageUrl,
        imageStatus,
      }),
      ...(input.isFeatured !== undefined && { isFeatured: input.isFeatured }),
      ...(input.affiliateUrl !== undefined && {
        affiliateUrl: input.affiliateUrl,
      }),
      categoryId,
    },
    include: { category: true },
  });

  return serializeProduct(updated);
}

export async function deleteProductById(id: string) {
  const existing = await prisma.product.findUnique({ where: { id } });
  if (!existing) return false;
  await prisma.product.delete({ where: { id } });
  return true;
}

export async function listProducts(limit = 50, offset = 0) {
  const [rows, total] = await Promise.all([
    prisma.product.findMany({
      take: limit,
      skip: offset,
      orderBy: { createdAt: "desc" },
      include: { category: true },
    }),
    prisma.product.count(),
  ]);

  return {
    items: rows.map(serializeProduct),
    total,
  };
}

export async function getCatalogData(): Promise<{
  featured: CatalogProductDTO | null;
  sections: CatalogCategorySection[];
  allProducts: CatalogProductDTO[];
}> {
  if (!process.env.DATABASE_URL) {
    return { featured: null, sections: [], allProducts: [] };
  }

  const [featuredRow, categories, productRows] = await Promise.all([
    prisma.product.findFirst({
      where: { isFeatured: true },
      orderBy: { createdAt: "desc" },
      include: { category: true },
    }),
    prisma.category.findMany({
      orderBy: [{ sortOrder: "asc" }, { name: "asc" }],
    }),
    prisma.product.findMany({
      orderBy: { createdAt: "desc" },
      include: { category: true },
    }),
  ]);

  const allProducts = productRows.map(serializeProduct);
  const featured = featuredRow
    ? serializeProduct(featuredRow)
    : (allProducts[0] ?? null);

  const byCategory = new Map<string, CatalogProductDTO[]>();
  for (const prod of allProducts) {
    const list = byCategory.get(prod.category.id) ?? [];
    list.push(prod);
    byCategory.set(prod.category.id, list);
  }

  const sections: CatalogCategorySection[] = categories
    .map((cat) => ({
      id: cat.id,
      name: cat.name,
      slug: cat.slug,
      products: byCategory.get(cat.id) ?? [],
    }))
    .filter((sec) => sec.products.length > 0);

  return { featured, sections, allProducts };
}

export async function recordClickAndGetUrl(id: string): Promise<string | null> {
  try {
    const updated = await prisma.product.update({
      where: { id },
      data: { clickCount: { increment: 1 } },
      select: { affiliateUrl: true },
    });
    return updated.affiliateUrl;
  } catch {
    return null;
  }
}

export async function getCatalogStats() {
  const [totalProducts, totalCategories, clickAgg] = await Promise.all([
    prisma.product.count(),
    prisma.category.count(),
    prisma.product.aggregate({ _sum: { clickCount: true } }),
  ]);

  return {
    totalProducts,
    totalCategories,
    totalClicks: clickAgg._sum.clickCount ?? 0,
  };
}
