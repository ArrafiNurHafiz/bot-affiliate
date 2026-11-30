import { afterEach, describe, expect, it } from "vitest";
import { verifyBotApiKey } from "./botAuth";

describe("verifyBotApiKey", () => {
  const originalKey = process.env.BOT_API_KEY;

  afterEach(() => {
    process.env.BOT_API_KEY = originalKey;
  });

  it("returns 500 when BOT_API_KEY is missing or too short", () => {
    delete process.env.BOT_API_KEY;
    expect(verifyBotApiKey("Bearer some-token")).toEqual({
      ok: false,
      status: 500,
      error: "Server API key is not configured.",
    });

    process.env.BOT_API_KEY = "short";
    expect(verifyBotApiKey("Bearer short").status).toBe(500);
  });

  it("returns 401 for missing or malformed Authorization header", () => {
    process.env.BOT_API_KEY = "super-secret-bot-api-key-123456";
    expect(verifyBotApiKey(null).status).toBe(401);
    expect(verifyBotApiKey("Basic abcdef").status).toBe(401);
  });

  it("returns 401 when token does not match", () => {
    process.env.BOT_API_KEY = "super-secret-bot-api-key-123456";
    expect(verifyBotApiKey("Bearer wrong-secret-bot-api-key-12345").status).toBe(401);
    expect(verifyBotApiKey("Bearer short").status).toBe(401);
  });

  it("returns ok: true when Bearer token matches exactly", () => {
    process.env.BOT_API_KEY = "super-secret-bot-api-key-123456";
    expect(verifyBotApiKey("Bearer super-secret-bot-api-key-123456")).toEqual({
      ok: true,
    });
  });
});
