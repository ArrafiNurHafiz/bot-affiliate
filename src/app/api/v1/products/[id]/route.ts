import { NextRequest, NextResponse } from "next/server";
import { revalidatePath } from "next/cache";
import { verifyBotApiKey } from "@/lib/auth/botAuth";
import { updateProductSchema } from "@/lib/validation/productSchema";
import {
  deleteProductById,
  updateProductFromBot,
} from "@/lib/db/catalogService";

export async function PATCH(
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
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json(
      { ok: false, error: "Request body harus berupa JSON valid." },
      { status: 400 }
    );
  }

  const parsed = updateProductSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      {
        ok: false,
        error: "Validasi input gagal.",
        details: parsed.error.flatten().fieldErrors,
      },
      { status: 400 }
    );
  }

  const updated = await updateProductFromBot(id, parsed.data);
  if (!updated) {
    return NextResponse.json(
      { ok: false, error: "Produk tidak ditemukan." },
      { status: 404 }
    );
  }

  revalidatePath("/");
  return NextResponse.json({ ok: true, data: updated });
}

export async function DELETE(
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
  const deleted = await deleteProductById(id);
  if (!deleted) {
    return NextResponse.json(
      { ok: false, error: "Produk tidak ditemukan." },
      { status: 404 }
    );
  }

  revalidatePath("/");
  return NextResponse.json({ ok: true, data: { id, deleted: true } });
}
