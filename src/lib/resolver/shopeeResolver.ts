const ALLOWED_EXACT_HOSTS = new Set([
  "shopee.co.id",
  "s.shopee.co.id",
  "shope.ee",
  "shp.ee",
]);

const ALLOWED_SUFFIXES = [".shopee.co.id", ".shp.ee", ".shope.ee"];

const FETCH_TIMEOUT_MS = 5000;
const MAX_REDIRECTS = 5;
const MAX_HTML_BYTES = 512 * 1024; // 512 KB cap to bound memory

export interface ShopeeMetadataResult {
  resolvedUrl: string;
  title: string | null;
  imageUrl: string | null;
  status: "resolved" | "fallback";
  reason?: string;
}

/**
 * Validates that a URL is an HTTPS/HTTP URL pointing strictly to an
 * allowed Shopee domain (blocks SSRF to internal/private networks).
 */
export function isAllowedShopeeUrl(rawUrl: string): boolean {
  let parsed: URL;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return false;
  }

  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return false;
  }

  if (parsed.username || parsed.password) {
    return false;
  }

  const host = parsed.hostname.toLowerCase();
  if (ALLOWED_EXACT_HOSTS.has(host)) {
    return true;
  }

  return ALLOWED_SUFFIXES.some((suffix) => host.endsWith(suffix));
}

function decodeHtmlEntities(input: string): string {
  return input
    .replace(/&amp;/gi, "&")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .trim();
}

function extractMetaContent(html: string, keys: string[]): string | null {
  const metaTagRegex = /<meta\s+[^>]*>/gi;
  const tags = html.match(metaTagRegex) ?? [];

  for (const tag of tags) {
    const propMatch = tag.match(/(?:property|name)=["']([^"']+)["']/i);
    if (!propMatch) continue;

    const attrName = propMatch[1].toLowerCase();
    if (!keys.includes(attrName)) continue;

    const contentMatch = tag.match(/content=["']([^"']*)["']/i);
    if (contentMatch && contentMatch[1].trim()) {
      return decodeHtmlEntities(contentMatch[1]);
    }
  }

  return null;
}

function extractTitleTag(html: string): string | null {
  const match = html.match(/<title[^>]*>([^<]+)<\/title>/i);
  if (!match?.[1]) return null;
  const cleaned = decodeHtmlEntities(match[1]);
  // Ignore generic Shopee bot/login titles
  if (/^(shopee|login|captcha|attention required)/i.test(cleaned)) {
    return null;
  }
  return cleaned;
}

function normalizeImageUrl(rawImage: string | null, baseUrl: string): string | null {
  if (!rawImage) return null;
  const candidate = rawImage.startsWith("//") ? `https:${rawImage}` : rawImage;
  try {
    const parsed = new URL(candidate, baseUrl);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

/**
 * Extracts OpenGraph image and title from an HTML document.
 * Exported for unit testing without network calls.
 */
export function parseShopeeHtmlMetadata(
  html: string,
  baseUrl: string
): { title: string | null; imageUrl: string | null } {
  const rawImage = extractMetaContent(html, [
    "og:image",
    "og:image:secure_url",
    "twitter:image",
  ]);
  const rawTitle =
    extractMetaContent(html, ["og:title", "twitter:title"]) ??
    extractTitleTag(html);

  const imageUrl = normalizeImageUrl(rawImage, baseUrl);
  const title =
    rawTitle && !/^(shopee|login|access denied)/i.test(rawTitle)
      ? rawTitle
      : null;

  return { title, imageUrl };
}

/**
 * Resolves a Shopee affiliate link (including shortlinks) and extracts
 * product image and title. Never throws on upstream WAF/timeout; returns
 * a safe fallback result instead.
 */
export async function resolveShopeeMetadata(
  rawUrl: string
): Promise<ShopeeMetadataResult> {
  if (!isAllowedShopeeUrl(rawUrl)) {
    return {
      resolvedUrl: rawUrl,
      title: null,
      imageUrl: null,
      status: "fallback",
      reason: "URL domain is not in the Shopee whitelist.",
    };
  }

  let currentUrl = rawUrl;

  try {
    for (let hop = 0; hop <= MAX_REDIRECTS; hop++) {
      const response = await fetch(currentUrl, {
        method: "GET",
        redirect: "manual",
        signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
        headers: {
          "User-Agent":
            "Mozilla/5.0 (compatible; ShopCatalogBot/1.0; +https://vercel.app)",
          Accept: "text/html,application/xhtml+xml",
          "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
        },
      });

      if (response.status >= 300 && response.status < 400) {
        const location = response.headers.get("location");
        if (!location) break;

        const nextUrl = new URL(location, currentUrl).toString();
        if (!isAllowedShopeeUrl(nextUrl)) {
          return {
            resolvedUrl: currentUrl,
            title: null,
            imageUrl: null,
            status: "fallback",
            reason: "Redirect target left the Shopee domain whitelist.",
          };
        }
        currentUrl = nextUrl;
        continue;
      }

      if (!response.ok) {
        return {
          resolvedUrl: currentUrl,
          title: null,
          imageUrl: null,
          status: "fallback",
          reason: `Upstream returned HTTP ${response.status}.`,
        };
      }

      const contentType = response.headers.get("content-type") ?? "";
      if (!contentType.includes("text/html")) {
        return {
          resolvedUrl: currentUrl,
          title: null,
          imageUrl: null,
          status: "fallback",
          reason: "Upstream response was not HTML.",
        };
      }

      const text = (await response.text()).slice(0, MAX_HTML_BYTES);
      const { title, imageUrl } = parseShopeeHtmlMetadata(text, currentUrl);

      if (imageUrl) {
        return {
          resolvedUrl: currentUrl,
          title,
          imageUrl,
          status: "resolved",
        };
      }

      return {
        resolvedUrl: currentUrl,
        title,
        imageUrl: null,
        status: "fallback",
        reason: "No og:image found (possible JS-rendered or WAF page).",
      };
    }

    return {
      resolvedUrl: currentUrl,
      title: null,
      imageUrl: null,
      status: "fallback",
      reason: "Exceeded maximum redirect hops.",
    };
  } catch (err) {
    return {
      resolvedUrl: currentUrl,
      title: null,
      imageUrl: null,
      status: "fallback",
      reason: err instanceof Error ? err.message : "Unknown fetch error.",
    };
  }
}
