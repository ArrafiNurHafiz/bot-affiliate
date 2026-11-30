import type { Metadata } from "next";
import { Nunito } from "next/font/google";
import "./globals.css";

const nunito = Nunito({
  subsets: ["latin"],
  weight: ["600", "700", "800"],
  variable: "--font-nunito",
  display: "swap",
});

const siteName = process.env.NEXT_PUBLIC_SITE_NAME || "ShopCatalog";

export const metadata: Metadata = {
  title: `${siteName} — Katalog Produk Pilihan Shopee`,
  description:
    "Temukan produk pilihan terbaik di Shopee. Klik produk untuk langsung menuju halaman resmi Shopee.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="id" className={nunito.variable}>
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
