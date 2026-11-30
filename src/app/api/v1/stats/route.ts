import { NextRequest, NextResponse } from "next/server";
import { verifyBotApiKey } from "@/lib/auth/botAuth";
import { getCatalogStats } from "@/lib/db/catalogService";

export async function GET(request: NextRequest) {
  const auth = verifyBotApiKey(request.headers.get("authorization"));
  if (!auth.ok) {
    return NextResponse.json(
      { ok: false, error: auth.error },
      { status: auth.status ?? 401 }
    );
  }

  const stats = await getCatalogStats();
  return NextResponse.json({ ok: true, data: stats });
}
