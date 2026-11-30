import { getCatalogData } from "@/lib/db/catalogService";
import { CatalogView } from "@/components/CatalogView";

export const revalidate = 60;

export default async function HomePage() {
  const siteName = process.env.NEXT_PUBLIC_SITE_NAME || "ShopCatalog";
  const { featured, sections, allProducts } = await getCatalogData();

  return (
    <CatalogView
      siteName={siteName}
      featured={featured}
      sections={sections}
      allProducts={allProducts}
    />
  );
}
