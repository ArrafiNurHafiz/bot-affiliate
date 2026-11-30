"""Application configuration loaded from environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the Threads Auto-Poster service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    TELEGRAM_BOT_TOKEN: str
    TELEGRAM_ALLOWED_USER_ID: int

    THREADS_APP_ID: str = ""
    THREADS_APP_SECRET: str = ""
    THREADS_USER_ID: str = "me"
    THREADS_REDIRECT_URI: str = ""

    PUBLIC_BASE_URL: str
    MEDIA_SIGNING_SECRET: str

    NOUS_API_KEY: str
    NOUS_BASE_URL: str = "https://openrouter.ai/api/v1"
    NOUS_MODEL: str = "nousresearch/hermes-3-llama-3.1-405b:free"

    VISION_API_KEY: str = ""
    VISION_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    VISION_MODEL: str = "gemini-2.0-flash"

    DB_PATH: str = "data/threads.db"
    MEDIA_DIR: str = "media"
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Facebook Page publishing (News Autoposter): Page feed via Graph API v21.0.
    FB_PAGE_ID: str = ""
    FB_PAGE_TOKEN: str = ""
    FB_POST_ENABLED: bool = True
    # News feature gate: when False, /berita, run_news_fetch and the FB-only
    # publishing path are skipped (news handled by the dedicated News bot).
    NEWS_FEATURE_ENABLED: bool = True
    # Engagement suite gate (insights sync, recycle, reply boost, A/B eval,
    # weekly dashboard, daily evaluation): off for the News-only bot.
    ENABLE_ENGAGEMENT_SUITE: bool = True

    # Niche Scouter: learn from viral posts of inspiration accounts (same niche).
    INSPIRATION_ACCOUNTS: str = ""
    NICHE_KEYWORDS: str = ""

    # Affiliate mode (RapyShop katalog Shopee): /produk flow via REST API.
    AFFILIATE_FEATURE_ENABLED: bool = True
    RAPYSHOP_BASE_URL: str = ""   # e.g. https://shop-beta-seven-56.vercel.app
    RAPYSHOP_API_KEY: str = ""    # Bearer BOT_API_KEY of the RapyShop deployment
    RAPYSHOP_WEBSITE_URL: str = "https://shop.rapydev.my.id/"  # Public website URL to promote in posts

    # Buzzer era features (/newpost brief flow, /abtest, niche scouter, auto-recycle).
    # Lyra has pivoted to a pure affiliate bot — disabled by default.
    BUZZER_FEATURES_ENABLED: bool = False

    # Growth tools v3: auto-reply boost, followup threads, posting velocity.
    # Auto-Reply Boost: auto-reply to replies on fresh posts (30-60 min window).
    AUTO_REPLY_ENABLED: bool = True
    AUTO_REPLY_MAX: int = 3  # max auto-replies published per post per window
    # Auto-Followup Thread: chain 1-3 continuation threads right after publish.
    AUTO_FOLLOWUP_ENABLED: bool = True
    AUTO_FOLLOWUP_COUNT: int = 1
    # Posting Velocity: reschedule scheduled posts into proven peak WIB slots.
    VELOCITY_ENABLED: bool = True

    # Catalog autopilot: periodically auto-post katalog products to Threads.
    # Verification: a product link that resolves to Shopee's error page (or
    # fails preview) is treated as dead/habis and skipped.
    AUTO_CATALOG_POST_ENABLED: bool = True
    AUTO_CATALOG_POST_MAX_PER_DAY: int = 4
    AUTO_CATALOG_POST_MIN_GAP_MINUTES: int = 120
    AUTO_CATALOG_POST_REPEAT_DAYS: int = 7  # re-post same product after N days

    # Consistency: daily posting target + evaluation report hour (WIB).
    DAILY_POST_TARGET: int = 3
    DAILY_REPORT_HOUR_WIB: int = 21

    # News Autoposter: RSS sources, per-run draft cap, and sensitive-topic skip list.
    NEWS_SOURCES: str = (
        "https://www.cnnindonesia.com/nasional/rss,"
        "https://www.cnnindonesia.com/internasional/rss,"
        "https://www.cnbcindonesia.com/market/rss,"
        "https://www.antaranews.com/rss/terkini"
    )
    NEWS_MAX_DRAFTS_PER_RUN: int = 6
    NEWS_SKIP_KEYWORDS: str = (
        "pemilu,pilpres,presiden,capres,cawapres,wapres,parlemen,dpr,dprd,mpr,"
        "partai,politik,politisi,caleg,kampanye,menteri,gerindra,pdip,golkar,"
        "gubernur,wagub,prabowo,fpi,tragedi,sara,etnis,ras,agama,palestina,"
        "israel,perang,hamas,konflik,terorisme,bom"
    )
