import { NextRequest, NextResponse } from "next/server";
import { verifyBotApiKey } from "@/lib/auth/botAuth";
import { previewUrlSchema } from "@/lib/validation/productSchema";
import { resolveShopeeMetadata } from "@/lib/resolver/shopeeResolver";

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

  const parsed = previewUrlSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      {
        ok: false,
        error: "Validasi URL gagal.",
        details: parsed.error.flatten().fieldErrors,
      },
      { status: 400 }
    );
  }

  const preview = await resolveShopeeMetadata(parsed.data.url);
  return NextResponse.json({ ok: true, data: preview });
}
