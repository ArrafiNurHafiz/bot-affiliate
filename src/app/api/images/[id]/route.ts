import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/db/prisma";

export async function GET(
  _request: NextRequest,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const image = await prisma.productImage.findUnique({
    where: { productId: id },
    select: { mimeType: true, data: true },
  });

  if (!image) {
    return NextResponse.json(
      { ok: false, error: "Gambar tidak ditemukan." },
      { status: 404 }
    );
  }

  return new NextResponse(Buffer.from(image.data), {
    status: 200,
    headers: {
      "Content-Type": image.mimeType,
      "Cache-Control": "public, max-age=31536000, immutable",
    },
  });
}
