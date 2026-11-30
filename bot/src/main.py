"""Application entrypoint wiring database, AI pipeline, media server, scheduler, and Telegram bot."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path

from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import httpx
import uvicorn

from src.ai.copywriter import NousCopywriter
from src.ai.vision import VisionAnalyzer
from src.affiliate.rapystore import RapystoreClient
from src.bot.handlers import create_router
from src.bot.middleware import WhitelistMiddleware
from src.config import Settings
from src.db.repositories import (
    AffiliateProductRepository,
    InsightsRepository,
    LearningRepository,
    NicheTrendsRepository,
    PostRepository,
    TokenRepository,
)
from src.db.schema import init_db
from src.media_server.app import create_fastapi_app
from src.pipeline.service import ContentPipeline
from src.scheduler.jobs import (
    run_ab_evaluation,
    run_daily_evaluation,
    run_due_posts,
    run_insights_sync,
    run_niche_scout,
    run_reply_boost,
    run_posting_velocity,
    run_catalog_autopost,
    run_token_refresh,
    run_top_post_recycle,
    run_news_fetch,
    run_weekly_dashboard,
)
from src.threads.client import ThreadsClient

logger = logging.getLogger(__name__)


async def main() -> None:
    """Initialize all services and run the FastAPI server, scheduler, and Telegram bot."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = Settings()
    conn = init_db(settings.DB_PATH)
    post_repo = PostRepository(conn)
    insights_repo = InsightsRepository(conn)
    token_repo = TokenRepository(conn)
    niche_repo = NicheTrendsRepository(conn)
    learning_repo = LearningRepository(conn)
    niche_keywords = [k.strip() for k in settings.NICHE_KEYWORDS.split(",") if k.strip()]
    daily_target = max(1, settings.DAILY_POST_TARGET)

    http_client = httpx.AsyncClient(timeout=60.0)
    vision_analyzer = VisionAnalyzer(
        api_key=settings.VISION_API_KEY,
        base_url=settings.VISION_BASE_URL,
        model=settings.VISION_MODEL,
        http_client=http_client,
    )
    copywriter = NousCopywriter(
        api_key=settings.NOUS_API_KEY,
        base_url=settings.NOUS_BASE_URL,
        model=settings.NOUS_MODEL,
        http_client=http_client,
    )
    pipeline = ContentPipeline(
        post_repo=post_repo,
        insights_repo=insights_repo,
        vision_analyzer=vision_analyzer,
        copywriter=copywriter,
        frames_temp_dir=str(Path(settings.MEDIA_DIR) / "frames"),
        niche_repo=niche_repo,
        niche_keywords=niche_keywords,
        rapystore_client=RapystoreClient(
            base_url=settings.RAPYSHOP_BASE_URL,
            api_key=settings.RAPYSHOP_API_KEY,
            http_client=http_client,
        ),
        rapystore_base_url=settings.RAPYSHOP_BASE_URL,
        website_url=settings.RAPYSHOP_WEBSITE_URL,
        learning_repo=learning_repo,
    )
    threads_client = ThreadsClient(http_client=http_client)

    async def on_oauth_code(code: str) -> str:
        token_payload = await threads_client.exchange_code_for_long_lived_token(
            app_id=settings.THREADS_APP_ID,
            app_secret=settings.THREADS_APP_SECRET,
            redirect_uri=settings.THREADS_REDIRECT_URI,
            code=code,
        )
        access_token = str(token_payload["access_token"])
        expires_in = int(token_payload.get("expires_in", 5184000))
        expires_at_utc = (
            datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        ).isoformat()
        token_repo.save_token("threads", access_token, expires_at_utc)
        logger.info("Stored long-lived Threads OAuth token")
        return "Threads OAuth token saved successfully"

    fastapi_app = create_fastapi_app(
        settings=settings,
        post_repo=post_repo,
        on_oauth_code=on_oauth_code,
    )
    uvicorn_config = uvicorn.Config(
        fastapi_app,
        host=settings.HOST,
        port=settings.PORT,
        log_level="info",
    )
    uvicorn_server = uvicorn.Server(uvicorn_config)

    async def on_set_token(raw_token: str) -> str:
        token_value = raw_token.strip()
        expires_in = 5184000
        try:
            exchange_resp = await http_client.get(
                "https://graph.threads.net/access_token",
                params={
                    "grant_type": "th_exchange_token",
                    "client_secret": settings.THREADS_APP_SECRET,
                    "access_token": token_value,
                },
            )
            if exchange_resp.status_code == 200:
                payload = exchange_resp.json()
                token_value = str(payload.get("access_token", token_value))
                expires_in = int(payload.get("expires_in", expires_in))
        except Exception:
            logger.warning("Short-lived token exchange failed; storing provided token as-is")

        expires_at_utc = (
            datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        ).isoformat()
        token_repo.save_token("threads", token_value, expires_at_utc)
        logger.info("Stored Threads token via /settoken")
        return "Threads token saved! Bot is ready to publish and sync insights."

    bot = Bot(token=settings.TELEGRAM_BOT_TOKEN)
    dp = Dispatcher()
    whitelist = WhitelistMiddleware(settings.TELEGRAM_ALLOWED_USER_ID)
    dp.message.middleware(whitelist)
    dp.callback_query.middleware(whitelist)
    dp.include_router(
        create_router(
            pipeline=pipeline,
            post_repo=post_repo,
            media_dir=settings.MEDIA_DIR,
            on_set_token=on_set_token,
            insights_repo=insights_repo,
            daily_target=daily_target,
            news_enabled=settings.NEWS_FEATURE_ENABLED,
            affiliate_enabled=settings.AFFILIATE_FEATURE_ENABLED
            and bool(settings.RAPYSHOP_BASE_URL and settings.RAPYSHOP_API_KEY),
            buzzer_enabled=settings.BUZZER_FEATURES_ENABLED,
            public_base_url=settings.PUBLIC_BASE_URL,
        )
    )

    from aiogram.types import BotCommand, BotCommandScopeChat

    # Register the "/" command menu so Telegram autocompletes only active commands.
    affiliate_active = settings.AFFILIATE_FEATURE_ENABLED and bool(
        settings.RAPYSHOP_BASE_URL and settings.RAPYSHOP_API_KEY
    )
    bot_commands = [
        *(
            [
                BotCommand(command="produk", description="🛒 Tambah produk Shopee ke katalog + draft"),
                BotCommand(command="pilih", description="📦 Pilih produk dari katalog untuk dijadwalkan"),
                BotCommand(command="ganti", description="🔄 Ganti produk/link yang stoknya habis (#nomor)"),
            ]
            if affiliate_active
            else []
        ),
        *(
            [
                BotCommand(command="newpost", description="🆕 Buat post terjadwal dari PDF/DOCX + media"),
                BotCommand(command="abtest", description="🧪 A/B test 2 varian caption"),
            ]
            if settings.BUZZER_FEATURES_ENABLED
            else []
        ),
        *(
            [BotCommand(command="berita", description="📰 Buat draft dari berita RSS terbaru")]
            if settings.NEWS_FEATURE_ENABLED
            else []
        ),
        BotCommand(command="queue", description="📋 Lihat antrian post terjadwal"),
        BotCommand(command="quota", description="🎯 Cek kuota posting hari ini"),
        BotCommand(command="stats", description="📊 Jam & hook angle terbaik"),
        BotCommand(command="settoken", description="🔑 Simpan token Threads API"),
        BotCommand(command="cancel", description="🚫 Batalkan alur berjalan"),
        BotCommand(command="help", description="📖 Panduan lengkap fitur"),
        BotCommand(command="start", description="🏠 Menu utama bot"),
    ]
    try:
        await bot.set_my_commands(bot_commands)
        await bot.set_my_commands(
            bot_commands,
            scope=BotCommandScopeChat(chat_id=settings.TELEGRAM_ALLOWED_USER_ID),
        )
        logger.info("Telegram command menu registered")
    except Exception:
        logger.warning("Failed to register Telegram command menu", exc_info=True)

    async def notify_fn(chat_id: int, text: str) -> None:
        try:
            await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML")
        except Exception:
            # Fallback to plain text if the HTML is invalid (e.g. raw error strings)
            await bot.send_message(chat_id=chat_id, text=text)

    scheduler = AsyncIOScheduler(timezone=timezone.utc)
    scheduler.add_job(
        run_due_posts,
        "interval",
        seconds=60,
        kwargs={
            "post_repo": post_repo,
            "token_repo": token_repo,
            "threads_client": threads_client,
            "settings": settings,
            "notify_fn": notify_fn,
            "copywriter": copywriter,
        },
    )
    if settings.ENABLE_ENGAGEMENT_SUITE:
        scheduler.add_job(
            run_insights_sync,
            "interval",
            hours=2,
            kwargs={
                "insights_repo": insights_repo,
                "token_repo": token_repo,
                "threads_client": threads_client,
                "settings": settings,
                "post_repo": post_repo,
                "notify_fn": notify_fn,
                "learning_repo": learning_repo,
                "copywriter": copywriter,
            },
        )

        scheduler.add_job(
            run_top_post_recycle,
            "interval",
            hours=24,
            kwargs={
                "pipeline": pipeline,
                "notify_fn": notify_fn,
                "chat_id": settings.TELEGRAM_ALLOWED_USER_ID,
            },
        ) if settings.BUZZER_FEATURES_ENABLED else None

        scheduler.add_job(
            run_token_refresh,
            "interval",
            hours=24,
            kwargs={
                "token_repo": token_repo,
                "threads_client": threads_client,
                "settings": settings,
                "notify_fn": notify_fn,
            },
        )

    if settings.NEWS_FEATURE_ENABLED:
        scheduler.add_job(
            run_news_fetch,
            "interval",
            hours=4,
            kwargs={
                "pipeline": pipeline,
                "notify_fn": notify_fn,
                "chat_id": settings.TELEGRAM_ALLOWED_USER_ID,
                "max_drafts": settings.NEWS_MAX_DRAFTS_PER_RUN,
            },
        )

    scheduler.add_job(
        run_niche_scout,
        "interval",
        hours=12,
        kwargs={
            "niche_repo": niche_repo,
            "settings": settings,
            "notify_fn": notify_fn,
        },
    ) if settings.BUZZER_FEATURES_ENABLED else None

    if settings.ENABLE_ENGAGEMENT_SUITE:
        scheduler.add_job(
            run_daily_evaluation,
            "cron",
            hour=settings.DAILY_REPORT_HOUR_WIB,
            minute=30,
            timezone=ZoneInfo("Asia/Jakarta"),
            kwargs={
                "post_repo": post_repo,
                "insights_repo": insights_repo,
                "settings": settings,
                "notify_fn": notify_fn,
            },
        )

        scheduler.add_job(
            run_reply_boost,
            "interval",
            minutes=15,
            kwargs={
                "post_repo": post_repo,
                "notify_fn": notify_fn,
                "token_repo": token_repo,
                "threads_client": threads_client,
                "copywriter": copywriter,
                "settings": settings,
            },
        )
        scheduler.add_job(
            run_posting_velocity,
            "interval",
            hours=1,
            kwargs={
                "post_repo": post_repo,
                "insights_repo": insights_repo,
                "settings": settings,
                "notify_fn": notify_fn,
            },
        )
        affiliate_client = pipeline._rapystore_client
        if (
            settings.AFFILIATE_FEATURE_ENABLED
            and settings.AUTO_CATALOG_POST_ENABLED
            and getattr(affiliate_client, "is_configured", lambda: False)()
        ):
            scheduler.add_job(
                run_catalog_autopost,
                "interval",
                minutes=20,
                kwargs={
                    "post_repo": post_repo,
                    "insights_repo": insights_repo,
                    "affiliate_repo": AffiliateProductRepository(conn),
                    "rapystore_client": affiliate_client,
                    "pipeline": pipeline,
                    "settings": settings,
                    "notify_fn": notify_fn,
                },
            )
        scheduler.add_job(
            run_ab_evaluation,
            "interval",
            hours=6,
            kwargs={
                "post_repo": post_repo,
                "notify_fn": notify_fn,
            },
        )
        scheduler.add_job(
            run_weekly_dashboard,
            "cron",
            day_of_week="mon",
            hour=9,
            minute=0,
            timezone=ZoneInfo("Asia/Jakarta"),
            kwargs={
                "post_repo": post_repo,
                "notify_fn": notify_fn,
                "settings": settings,
            },
        )

    scheduler.start()
    try:
        await asyncio.gather(
            uvicorn_server.serve(),
            dp.start_polling(bot),
        )
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()
        await http_client.aclose()
        conn.close()


if __name__ == "__main__":
    asyncio.run(main())
