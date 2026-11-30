import { z } from "zod";
import { isAllowedShopeeUrl } from "@/lib/resolver/shopeeResolver";

export const createProductSchema = z.object({
  affiliateUrl: z
    .string()
    .trim()
    .url("affiliateUrl harus berupa URL yang valid.")
    .refine(isAllowedShopeeUrl, {
      message: "affiliateUrl harus berasal dari domain Shopee yang diizinkan.",
    }),
  title: z.string().trim().min(2).max(200).optional(),
  category: z.string().trim().min(1).max(60).optional(),
  priceText: z.string().trim().max(40).optional(),
  badge: z.string().trim().max(24).optional(),
  imageUrl: z
    .string()
    .trim()
    .url("imageUrl harus berupa URL yang valid.")
    .refine(
      (val) => val.startsWith("https://") || val.startsWith("http://"),
      "imageUrl harus menggunakan protokol http atau https."
    )
    .optional(),
  isFeatured: z.boolean().optional(),
});

export const updateProductSchema = z.object({
  title: z.string().trim().min(2).max(200).optional(),
  category: z.string().trim().min(1).max(60).optional(),
  priceText: z.string().trim().max(40).nullable().optional(),
  badge: z.string().trim().max(24).nullable().optional(),
  imageUrl: z
    .string()
    .trim()
    .url("imageUrl harus berupa URL yang valid.")
    .refine(
      (val) => val.startsWith("https://") || val.startsWith("http://"),
      "imageUrl harus menggunakan protokol http atau https."
    )
    .nullable()
    .optional(),
  isFeatured: z.boolean().optional(),
  affiliateUrl: z
    .string()
    .trim()
    .url()
    .refine(isAllowedShopeeUrl, {
      message: "affiliateUrl harus berasal dari domain Shopee yang diizinkan.",
    })
    .optional(),
});

export const previewUrlSchema = z.object({
  url: z
    .string()
    .trim()
    .url("url harus berupa URL yang valid.")
    .refine(isAllowedShopeeUrl, {
      message: "url harus berasal dari domain Shopee yang diizinkan.",
    }),
});

export type CreateProductInput = z.infer<typeof createProductSchema>;
export type UpdateProductInput = z.infer<typeof updateProductSchema>;
