import { NextRequest, NextResponse } from "next/server";
import { revalidatePath } from "next/cache";
import { verifyBotApiKey } from "@/lib/auth/botAuth";
import { createProductSchema } from "@/lib/validation/productSchema";
import {
  createProductFromBot,
  listProducts,
} from "@/lib/db/catalogService";

export async function GET(request: NextRequest) {
  const auth = verifyBotApiKey(request.headers.get("authorization"));
  if (!auth.ok) {
    return NextResponse.json(
      { ok: false, error: auth.error },
      { status: auth.status ?? 401 }
    );
  }

  const { searchParams } = new URL(request.url);
  const limit = Math.min(Math.max(Number(searchParams.get("limit") ?? 50), 1), 100);
  const offset = Math.max(Number(searchParams.get("offset") ?? 0), 0);

  const data = await listProducts(limit, offset);
  return NextResponse.json({ ok: true, data });
}

export async function POST(request: NextRequest) {
  const auth = verifyBotApiKey(request.headers.get("authorization"));
  if (!auth.ok) {
    return NextResponse.json(
      { ok: false, error: auth.error },
      { status: auth.status ?? 401 }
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

  const parsed = createProductSchema.safeParse(body);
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

  try {
    const result = await createProductFromBot(parsed.data);
    revalidatePath("/");
    return NextResponse.json(
      {
        ok: true,
        data: result.product,
        resolutionNote: result.resolutionNote,
      },
      { status: 201 }
    );
  } catch (err) {
    console.error("[POST /api/v1/products] Error:", err);
    return NextResponse.json(
      { ok: false, error: "Gagal menyimpan produk ke database." },
      { status: 500 }
    );
  }
}
