import { NextRequest, NextResponse } from "next/server";
import { revalidatePath } from "next/cache";
import { z } from "zod";
import { verifyBotApiKey } from "@/lib/auth/botAuth";
import { prisma } from "@/lib/db/prisma";

const MAX_IMAGE_BYTES = 4 * 1024 * 1024; // 4 MB
const ALLOWED_MIME_TYPES = new Set([
  "image/jpeg",
  "image/png",
  "image/webp",
]);

const uploadJsonSchema = z.object({
  dataBase64: z.string().min(16, "dataBase64 terlalu pendek."),
  mimeType: z
    .string()
    .trim()
    .refine((m) => ALLOWED_MIME_TYPES.has(m), "Tipe gambar harus JPEG, PNG, atau WebP.")
    .default("image/jpeg"),
});

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ id: string }> }
) {
  const auth = verifyBotApiKey(request.headers.get("authorization"));
  if (!auth.ok) {
    return NextResponse.json(
      { ok: false, error: auth.error },
      { status: auth.status ?? 401 }
    );
  }

  const { id } = await context.params;
  const existing = await prisma.product.findUnique({
    where: { id },
    select: { id: true },
  });
  if (!existing) {
    return NextResponse.json(
      { ok: false, error: "Produk tidak ditemukan." },
      { status: 404 }
    );
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json(
      { ok: false, error: "Request body harus berupa JSON valid." },
      { status: 400 }
    );
  }

  const parsed = uploadJsonSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      {
        ok: false,
        error: "Validasi gambar gagal.",
        details: parsed.error.flatten().fieldErrors,
      },
      { status: 400 }
    );
  }

  const buffer = Buffer.from(parsed.data.dataBase64, "base64");
  if (buffer.length === 0 || buffer.length > MAX_IMAGE_BYTES) {
    return NextResponse.json(
      { ok: false, error: "Ukuran gambar harus antara 1 byte dan 4 MB." },
      { status: 400 }
    );
  }

  const imageBytes = new Uint8Array(buffer);
  await prisma.productImage.upsert({
    where: { productId: id },
    update: {
      mimeType: parsed.data.mimeType,
      data: imageBytes,
    },
    create: {
      productId: id,
      mimeType: parsed.data.mimeType,
      data: imageBytes,
    },
  });

  const imageUrl = `/api/images/${id}`;
  const updated = await prisma.product.update({
    where: { id },
    data: {
      imageUrl,
      imageStatus: "manual",
    },
    include: { category: true },
  });

  revalidatePath("/");
  return NextResponse.json({
    ok: true,
    data: {
      id: updated.id,
      title: updated.title,
      imageUrl: updated.imageUrl,
      imageStatus: updated.imageStatus,
      priceText: updated.priceText,
      affiliateUrl: updated.affiliateUrl,
    },
  });
}
