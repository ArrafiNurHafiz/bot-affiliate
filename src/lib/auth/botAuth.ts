import { timingSafeEqual } from "node:crypto";

export interface AuthResult {
  ok: boolean;
  status?: 401 | 500;
  error?: string;
}

/**
 * Verifies the Bearer token from a Bot Telegram VPS request using
 * constant-time comparison to prevent timing side-channel attacks.
 */
export function verifyBotApiKey(authHeader: string | null): AuthResult {
  const expectedKey = process.env.BOT_API_KEY;
  if (!expectedKey || expectedKey.length < 16) {
    return {
      ok: false,
      status: 500,
      error: "Server API key is not configured.",
    };
  }

  if (!authHeader || !authHeader.startsWith("Bearer ")) {
    return {
      ok: false,
      status: 401,
      error: "Missing or invalid Authorization header.",
    };
  }

  const providedKey = authHeader.slice("Bearer ".length).trim();
  const expectedBuf = Buffer.from(expectedKey, "utf8");
  const providedBuf = Buffer.from(providedKey, "utf8");

  if (expectedBuf.length !== providedBuf.length) {
    return {
      ok: false,
      status: 401,
      error: "Unauthorized API key.",
    };
  }

  if (!timingSafeEqual(expectedBuf, providedBuf)) {
    return {
      ok: false,
      status: 401,
      error: "Unauthorized API key.",
    };
  }

  return { ok: true };
}
