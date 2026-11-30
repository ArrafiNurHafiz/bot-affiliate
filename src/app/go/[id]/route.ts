import { NextRequest, NextResponse } from "next/server";
import { recordClickAndGetUrl } from "@/lib/db/catalogService";

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const targetUrl = await recordClickAndGetUrl(id);

  if (!targetUrl) {
    return NextResponse.redirect(new URL("/", request.url), 302);
  }

  return NextResponse.redirect(targetUrl, 302);
}
