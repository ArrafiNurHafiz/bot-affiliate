import { describe, expect, it } from "vitest";
import {
  isAllowedShopeeUrl,
  parseShopeeHtmlMetadata,
} from "./shopeeResolver";

describe("isAllowedShopeeUrl", () => {
  it("accepts valid Shopee affiliate and product URLs", () => {
    expect(isAllowedShopeeUrl("https://s.shopee.co.id/abc123")).toBe(true);
    expect(isAllowedShopeeUrl("https://shopee.co.id/product/123/456")).toBe(true);
    expect(isAllowedShopeeUrl("https://shope.ee/xyz999")).toBe(true);
    expect(isAllowedShopeeUrl("https://id.shp.ee/test")).toBe(true);
  });

  it("rejects non-Shopee domains, private IPs, and non-HTTP protocols", () => {
    expect(isAllowedShopeeUrl("https://evil.com/shopee.co.id")).toBe(false);
    expect(isAllowedShopeeUrl("http://127.0.0.1:8080/admin")).toBe(false);
    expect(isAllowedShopeeUrl("http://169.254.169.254/latest/meta-data")).toBe(false);
    expect(isAllowedShopeeUrl("http://localhost:3000")).toBe(false);
    expect(isAllowedShopeeUrl("file:///etc/passwd")).toBe(false);
    expect(isAllowedShopeeUrl("https://user:pass@shopee.co.id/test")).toBe(false);
  });
});

describe("parseShopeeHtmlMetadata", () => {
  it("extracts og:image and og:title from HTML meta tags", () => {
    const html = `
      <!doctype html>
      <html>
        <head>
          <meta property="og:title" content="Keyboard Mekanikal Wireless &amp; RGB" />
          <meta property="og:image" content="https://down-id.img.susercontent.com/file/id-11134207-7r98o" />
        </head>
      </html>
    `;
    const result = parseShopeeHtmlMetadata(html, "https://shopee.co.id/item");
    expect(result).toEqual({
      title: "Keyboard Mekanikal Wireless & RGB",
      imageUrl: "https://down-id.img.susercontent.com/file/id-11134207-7r98o",
    });
  });

  it("ignores generic Shopee login/captcha titles and invalid image protocols", () => {
    const html = `
      <html>
        <head>
          <title>Shopee Indonesia | Jual Beli di Ponsel dan Online</title>
          <meta property="og:image" content="javascript:alert(1)" />
        </head>
      </html>
    `;
    const result = parseShopeeHtmlMetadata(html, "https://shopee.co.id/item");
    expect(result).toEqual({
      title: null,
      imageUrl: null,
    });
  });
});
