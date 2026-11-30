import { describe, expect, it } from "vitest";
import { createProductSchema, previewUrlSchema } from "./productSchema";

describe("createProductSchema", () => {
  it("accepts minimal valid payload with only Shopee affiliateUrl", () => {
    const parsed = createProductSchema.safeParse({
      affiliateUrl: "https://s.shopee.co.id/8pU12345",
    });
    expect(parsed.success).toBe(true);
  });

  it("rejects non-Shopee affiliateUrl", () => {
    const parsed = createProductSchema.safeParse({
      affiliateUrl: "https://tokopedia.com/item-1",
    });
    expect(parsed.success).toBe(false);
  });

  it("rejects non-http imageUrl", () => {
    const parsed = createProductSchema.safeParse({
      affiliateUrl: "https://s.shopee.co.id/8pU12345",
      imageUrl: "ftp://example.com/img.png",
    });
    expect(parsed.success).toBe(false);
  });
});

describe("previewUrlSchema", () => {
  it("validates Shopee URL", () => {
    expect(
      previewUrlSchema.safeParse({ url: "https://shope.ee/abc" }).success
    ).toBe(true);
    expect(
      previewUrlSchema.safeParse({ url: "https://google.com" }).success
    ).toBe(false);
  });
});
