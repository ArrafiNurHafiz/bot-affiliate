"""Telegram bot handlers, FSM states, and preview formatting for Threads Auto-Poster."""

from datetime import datetime, timedelta, timezone
import html
import logging
from pathlib import Path
import re
import shutil
from typing import Any, Awaitable, Callable
from uuid import uuid4
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from src.db.repositories import InsightsRepository, PostRepository
from src.affiliate.rapystore import (
    extract_shopee_url,
    format_numbered_title,
    RapystoreClient,
)
from src.extractors.document import extract_document_urls
from src.extractors.gdrive import (
    GoogleDriveDownloadError,
    download_gdrive_media_batch,
    find_first_gdrive_url,
    parse_gdrive_file_id,
    parse_gdrive_folder_id,
)

logger = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
_FULL_DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
_TIME_ONLY_RE = re.compile(r"^\d{2}:\d{2}$")
_ALLOWED_DOC_EXTENSIONS = {".pdf", ".docx"}


class NewPostState(StatesGroup):
    """FSM states for the /newpost submission and custom scheduling flow."""

    waiting_doc = State()
    waiting_media = State()
    waiting_count = State()
    waiting_custom_time = State()
    waiting_edit_caption = State()


class ProductState(StatesGroup):
    """FSM states for collecting missing product photo/title/price in /produk."""

    waiting_details = State()


def _parse_produk_args(raw_text: str, shopee_url: str) -> tuple[str | None, str | None]:
    """Extract optional (title, price_text) from '/produk <url> | <title> | <price>'."""
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("/produk"):
        cleaned = cleaned[len("/produk"):].strip()
    cleaned = cleaned.replace(shopee_url, "", 1).strip()
    if cleaned.startswith("|"):
        cleaned = cleaned[1:].strip()
    if not cleaned:
        return None, None
    parts = [p.strip() for p in cleaned.split("|") if p.strip()]
    if not parts:
        return None, None
    title = parts[0][:200] if len(parts[0]) >= 2 else None
    price = parts[1][:40] if len(parts) > 1 else None
    return title, price


def parse_wib_time_input(text: str) -> str:
    """Parse 'YYYY-MM-DD HH:MM' or 'HH:MM' in Asia/Jakarta and return UTC ISO-8601."""
    cleaned = text.strip()
    if _FULL_DT_RE.match(cleaned):
        dt_wib = datetime.strptime(cleaned, "%Y-%m-%d %H:%M").replace(tzinfo=WIB)
        return dt_wib.astimezone(timezone.utc).isoformat()

    if _TIME_ONLY_RE.match(cleaned):
        parsed_time = datetime.strptime(cleaned, "%H:%M").time()
        now_wib = datetime.now(WIB)
        candidate_wib = datetime.combine(now_wib.date(), parsed_time, tzinfo=WIB)
        if candidate_wib <= now_wib:
            candidate_wib += timedelta(days=1)
        return candidate_wib.astimezone(timezone.utc).isoformat()

    raise ValueError(
        "Invalid time format. Use 'YYYY-MM-DD HH:MM' or 'HH:MM' (WIB)."
    )


def build_preview_keyboard(post_id: int) -> InlineKeyboardMarkup:
    """Build the inline keyboard for approving or editing a draft."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Approve",
                    callback_data=f"approve:{post_id}",
                ),
                InlineKeyboardButton(
                    text="Regenerate",
                    callback_data=f"regen:{post_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Edit Time",
                    callback_data=f"edittime:{post_id}",
                ),
                InlineKeyboardButton(
                    text="Edit Caption",
                    callback_data=f"editcap:{post_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Cancel",
                    callback_data=f"cancel:{post_id}",
                ),
            ],
        ]
    )


def format_preview_message(draft: dict[str, Any]) -> str:
    """Format an AI-generated post draft into a pretty HTML Telegram preview."""
    caption = draft.get("caption", "")
    recommended_time = draft.get("recommended_time_wib", "-")
    hook_angle = draft.get("hook_angle", "-")
    reason = draft.get("reason", "-")
    virality_score = draft.get("virality_score")
    rejected_angles = draft.get("rejected_angles")
    post_id = draft.get("post_id")

    score_line = ""
    if virality_score is not None:
        bar = "🟢" if virality_score >= 8 else ("🟡" if virality_score >= 6 else "🔴")
        score_line = f"\n{bar} <b>Skor Viral:</b> {virality_score}/10"
    rejected_line = ""
    if rejected_angles:
        rejected_line = "\n\n🚫 <b>Angle yang ditolak AI:</b>\n" + "\n".join(
            f"  • {html.escape(str(item))}" for item in rejected_angles
        )

    title = f"📝 <b>Draft #{post_id}</b>" if post_id is not None else "📝 <b>Draft Baru</b>"
    char_count = len(caption)

    return (
        f"{title}  •  <code>{char_count}/500 kar</code>\n\n"
        "✍️ <b>Caption:</b>\n"
        f"<blockquote>{html.escape(caption)}</blockquote>\n\n"
        f"⏰ <b>Jadwal (WIB):</b> <code>{html.escape(str(recommended_time))}</code>\n"
        f"🎯 <b>Hook:</b> {html.escape(str(hook_angle))}"
        f"{score_line}\n"
        f"💭 <b>Alasan:</b> <i>{html.escape(str(reason))}</i>"
        f"{rejected_line}"
    )


def _parse_callback_post_id(data: str | None) -> int | None:
    """Extract integer post_id from '<action>:<post_id>' callback data."""
    if not data or ":" not in data:
        return None
    _, raw_id = data.split(":", 1)
    try:
        return int(raw_id)
    except ValueError:
        return None


def _remove_file_if_exists(file_path: str | None) -> None:
    """Delete a local media file if it exists on disk."""
    if not file_path:
        return
    path = Path(file_path)
    if path.is_file():
        path.unlink()


def create_router(
    pipeline: Any,
    post_repo: PostRepository,
    media_dir: str,
    on_set_token: Callable[[str], Awaitable[str]] | None = None,
    insights_repo: InsightsRepository | None = None,
    daily_target: int = 3,
    news_enabled: bool = True,
    affiliate_enabled: bool = True,
    buzzer_enabled: bool = True,
    public_base_url: str = "",
) -> Router:
    """Create and configure the Telegram bot router."""
    router = Router(name="bot_handlers")
    media_root = Path(media_dir)

    from src.scheduler.jobs import _wib_day_bounds

    def _quota_stats() -> tuple[int, int, int]:
        """Return (published_today, scheduled_today, target)."""
        start_utc, end_utc, _ = _wib_day_bounds()
        published = len(post_repo.list_published_between(start_utc, end_utc))
        scheduled = post_repo.count_scheduled_in_range(start_utc, end_utc)
        return published, scheduled, max(1, daily_target)

    @router.message(CommandStart())
    async def handle_start(message: Message, state: FSMContext) -> None:
        await state.clear()
        primary_btn = (
            InlineKeyboardButton(text="🛒 Tambah Produk Shopee", callback_data="menu:produk")
            if not buzzer_enabled
            else InlineKeyboardButton(text="🆕 Buat Post Baru", callback_data="menu:newpost")
        )
        menu_rows = [[primary_btn]]
        if affiliate_enabled:
            menu_rows.append([InlineKeyboardButton(text="📦 Pilih dari Katalog", callback_data="menu:pilih")])
        menu_rows.extend([
            [
                InlineKeyboardButton(text="📋 Antrian", callback_data="menu:queue"),
                InlineKeyboardButton(text="🎯 Kuota", callback_data="menu:quota"),
            ],
            [
                InlineKeyboardButton(text="📊 Statistik", callback_data="menu:stats"),
                InlineKeyboardButton(text="📖 Panduan", callback_data="menu:help"),
            ],
            [
                InlineKeyboardButton(text="🚫 Batalkan Alur", callback_data="menu:cancel"),
            ],
        ])
        kb = InlineKeyboardMarkup(inline_keyboard=menu_rows)
        if not buzzer_enabled:
            intro = (
                "🛍️ <b>Lyra — Threads Affiliate Bot</b>\n\n"
                "<blockquote>Ubah link Shopee jadi konten Threads yang natural, "
                "masuk katalog RapyShop otomatis, dan tayang di jam terbaik akunmu.</blockquote>\n\n"
                "Pilih menu di bawah atau langsung kirim <code>/produk &lt;link_shopee&gt;</code> 👇"
            )
        else:
            intro = (
                "👋 <b>Threads Auto-Poster Bot</b>\n\n"
                "<blockquote>Bot AI untuk posting Threads optimized views — caption gaya anak "
                "Threads, jadwal dari data akunmu sendiri, dan analisis performa otomatis.</blockquote>\n\n"
                "Mau ngapain hari ini? 👇"
            )
        await message.answer(intro, reply_markup=kb, parse_mode="HTML")

    @router.callback_query(F.data.startswith("menu:"))
    async def handle_menu(callback: CallbackQuery, state: FSMContext) -> None:
        action = (callback.data or "").split(":", 1)[1]
        await callback.answer()
        if callback.message is None:
            return
        if action == "newpost":
            if not buzzer_enabled:
                await callback.message.answer(
                    "🧹 Fitur buzzer sudah dihapus. Pakai /produk untuk konten affiliate.",
                )
                return
            await handle_newpost(callback.message, state)
        elif action == "produk":
            await callback.message.answer(
                "🛒 <b>Tambah Produk Affiliate</b>\n\n"
                "Kirim link produk Shopee dengan format:\n"
                "<code>/produk https://s.shopee.co.id/xxxxx</code>",
                parse_mode="HTML",
            )
        elif action == "pilih":
            await handle_pilih(callback.message, state)
        elif action == "queue":
            await handle_queue(callback.message)
        elif action == "quota":
            await handle_quota(callback.message)
        elif action == "stats":
            await handle_stats(callback.message)
        elif action == "help":
            await handle_help(callback.message)
        elif action == "cancel":
            await handle_cancel_command(callback.message, state)

    @router.message(Command("abtest"))
    async def handle_abtest(message: Message, state: FSMContext) -> None:
        if not buzzer_enabled:
            await message.answer(
                "🧹 Fitur buzzer (A/B test brief) sudah dihapus. "
                "Sekarang Lyra bot affiliate — pakai /produk untuk konten produk.",
            )
            return
        await state.clear()
        await state.set_state(NewPostState.waiting_doc)
        await state.update_data(ab_mode=True)
        await message.answer(
            "🧪 <b>Mode A/B Test</b>\n\n"
            "Kirim dokumen brief (.pdf/.docx) + media seperti biasa. Bot akan buat "
            "<b>2 varian caption dengan hook berbeda</b>, dijadwalkan di jam berbeda.\n"
            "Setelah 24 jam, bot laporkan pemenangnya & otomatis mempelajari gayanya.",
            parse_mode="HTML",
        )

    @router.message(Command("berita"))
    async def handle_berita(message: Message, state: FSMContext) -> None:
        """News Autoposter: fetch RSS news, generate up to N TEXT-only news drafts."""
        if not news_enabled:
            await message.answer(
                "📰 Fitur berita sudah pindah ke bot News (@Arsaham_bot). "
                "Gunakan bot tersebut untuk draft berita.",
            )
            return
        await state.clear()
        count = 3
        parts = (message.text or "").split()
        if len(parts) > 1 and parts[1].isdigit():
            count = max(1, min(int(parts[1]), 10))
        await message.answer(
            f"📰 Mengambil berita terbaru dari RSS &amp; membuat {count} draft... "
            "Mohon tunggu sebentar ya.",
            parse_mode="HTML",
        )
        try:
            drafts = await pipeline.create_news_drafts(
                chat_id=message.chat.id,
                max_drafts=count,
            )
        except Exception as exc:
            logger.exception("News draft generation failed")
            await message.answer(
                f"❌ Gagal membuat draft berita: {html.escape(str(exc))}",
                parse_mode="HTML",
            )
            return
        if not drafts:
            await message.answer(
                "📰 Tidak ada berita baru yang layak sekarang "
                "(sudah pernah diproses / topik sensitif)."
            )
            return
        lines = [f"📰 <b>{len(drafts)} draft berita dibuat</b> (butuh approve manual):\n"]
        for d in drafts:
            snippet = html.escape(str(d["caption"])[:60].replace("\n", " "))
            source = html.escape(str(d.get("news_source") or "-"))
            lines.append(
                f"• #{d['post_id']} ({source}) — {d['recommended_time_wib']} WIB\n  {snippet}..."
            )
        await message.answer("\n".join(lines), parse_mode="HTML")

    async def _save_telegram_catalog_photo(message: Message) -> tuple[str, str, str]:
        """Download highest-res photo from Telegram to a temp post file (uploaded to RapyShop DB)."""
        if not message.photo or message.bot is None:
            return "", "", ""
        media_root.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid4().hex}.jpg"
        post_copy_path = media_root / f"post_{filename}"
        tg_file = await message.bot.get_file(message.photo[-1].file_id)
        await message.bot.download_file(tg_file.file_path, destination=str(post_copy_path))
        return "", "", str(post_copy_path)

    async def _analyze_product_photo(
        image_path: str,
        existing_title: str | None,
        existing_price: str | None,
    ) -> tuple[str | None, str | None, str]:
        vision = getattr(pipeline, "_vision_analyzer", None)
        if not image_path or vision is None or not hasattr(vision, "describe_product"):
            return existing_title, existing_price, ""
        try:
            info = await vision.describe_product(image_path)
            title = existing_title or (info.get("title") or None)
            price = existing_price or (info.get("price_text") or None)
            desc = str(info.get("description") or "")
            return title, price, desc
        except Exception as exc:
            logger.warning("Product vision analysis failed: %s", exc)
            return existing_title, existing_price, ""

    async def _finish_produk_draft(
        message: Message,
        shopee_url: str,
        product: dict[str, Any],
        local_media_path: str = "",
        visual_description: str = "",
    ) -> None:
        try:
            draft = await pipeline.create_affiliate_draft(
                chat_id=message.chat.id,
                affiliate_url=shopee_url,
                product=product,
                local_media_path=local_media_path,
                visual_description=visual_description,
            )
        except Exception as exc:
            logger.exception("Affiliate draft generation failed")
            await message.answer(
                f"❌ Produk masuk katalog, tapi gagal bikin caption: {html.escape(str(exc))}"
            )
            return
        await _send_preview(
            message,
            draft,
            str(draft.get("media_path") or ""),
            str(draft.get("media_type") or "TEXT"),
        )

    @router.message(Command("produk"))
    async def handle_produk(message: Message, state: FSMContext) -> None:
        """Affiliate mode: add a Shopee product to RapyShop + draft an affiliate caption."""
        if not affiliate_enabled:
            await message.answer("🛒 Fitur affiliate belum aktif (RAPYSHOP_BASE_URL / RAPYSHOP_API_KEY kosong di .env).")
            return
        await state.clear()
        raw_text = message.caption or message.text or ""
        shopee_url = extract_shopee_url(raw_text)
        if not shopee_url:
            await message.answer(
                "🛒 <b>Tambah Produk Affiliate</b>\n\n"
                "Kirim <b>link Shopee</b> (boleh sekalian lampirkan foto produk):\n"
                "<code>/produk https://s.shopee.co.id/xxxxx | Nama Produk | Rp 49.000</code>",
                parse_mode="HTML",
            )
            return

        title, price_text = _parse_produk_args(raw_text, shopee_url)
        image_url = ""
        post_copy_path = ""
        visual_desc = ""
        if message.photo:
            await message.answer("🛒 Menganalisis foto produk dengan AI Hermes & menyimpan ke RapyShop...")
            try:
                image_url, _, post_copy_path = await _save_telegram_catalog_photo(message)
                title, price_text, visual_desc = await _analyze_product_photo(
                    post_copy_path, title, price_text
                )
            except Exception as exc:
                logger.warning("Failed to download Telegram photo for /produk: %s", exc)
        else:
            await message.answer("🛒 Menambahkan produk ke katalog RapyShop...")

        try:
            prod_num = await pipeline._rapystore_client.next_product_number()
        except Exception:
            prod_num = 1
        numbered_title = format_numbered_title(prod_num, title)

        try:
            product = await pipeline._rapystore_client.create_product(
                shopee_url,
                title=numbered_title,
                price_text=price_text,
                image_url=image_url or None,
            )
        except Exception as exc:
            logger.exception("RapyShop product creation failed")
            await message.answer(f"❌ Gagal menambahkan produk ke katalog: {html.escape(str(exc))}")
            return

        if post_copy_path and product.get("id"):
            try:
                uploaded = await pipeline._rapystore_client.upload_product_image(
                    str(product["id"]), post_copy_path
                )
                product.update({k: v for k, v in uploaded.items() if v is not None})
            except Exception as exc:
                logger.warning("Failed to upload product image to RapyShop DB: %s", exc)

        is_missing_meta = not product.get("imageUrl")
        if is_missing_meta and not message.photo:
            await state.set_state(ProductState.waiting_details)
            await state.update_data(shopee_url=shopee_url, product=product, prod_num=prod_num)
            skip_kb = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="⏭️ Lewati & Buat Draft", callback_data="produk:skip")]]
            )
            await message.answer(
                "⚠️ <b>Shopee memblokir auto-ambil nama &amp; gambar</b> untuk link ini.\n\n"
                "Supaya di website &amp; Threads tampil lengkap:\n"
                "• Kirim <b>foto produk</b> (boleh pakai caption <code>Nama Produk | Rp 49.000</code>), <i>atau</i>\n"
                "• Balas teks <code>Nama Produk | Rp 49.000</code>\n\n"
                "Atau klik tombol di bawah untuk lanjut buat draft langsung.",
                reply_markup=skip_kb,
                parse_mode="HTML",
            )
            return

        await _finish_produk_draft(
            message,
            shopee_url,
            product,
            local_media_path=post_copy_path,
            visual_description=visual_desc,
        )

    @router.callback_query(F.data == "produk:skip")
    async def handle_produk_skip(callback: CallbackQuery, state: FSMContext) -> None:
        await callback.answer()
        data = await state.get_data()
        await state.clear()
        if callback.message is None or not data.get("product"):
            return
        await callback.message.answer("✍️ Membuat draft caption dengan AI Hermes...")
        await _finish_produk_draft(
            callback.message,
            str(data.get("shopee_url") or ""),
            dict(data["product"]),
        )

    @router.message(ProductState.waiting_details)
    async def handle_produk_details(message: Message, state: FSMContext) -> None:
        data = await state.get_data()
        product = dict(data.get("product") or {})
        shopee_url = str(data.get("shopee_url") or "")
        prod_num = int(data.get("prod_num") or 1)
        product_id = str(product.get("id") or "")
        await state.clear()

        raw_text = (message.caption or message.text or "").strip()
        parts = [p.strip() for p in raw_text.split("|") if p.strip()] if raw_text else []
        title = parts[0][:200] if parts and len(parts[0]) >= 2 else None
        price_text = parts[1][:40] if len(parts) > 1 else None

        image_url = ""
        post_copy_path = ""
        visual_desc = ""
        if message.photo:
            await message.answer("🔍 Menganalisis foto produk dengan AI Hermes...")
            try:
                image_url, _, post_copy_path = await _save_telegram_catalog_photo(message)
                title, price_text, visual_desc = await _analyze_product_photo(
                    post_copy_path, title, price_text
                )
            except Exception as exc:
                logger.warning("Failed to save product photo in waiting_details: %s", exc)

        numbered_title = format_numbered_title(prod_num, title) if title else None
        if product_id and (numbered_title or price_text):
            try:
                updated = await pipeline._rapystore_client.update_product(
                    product_id,
                    title=numbered_title,
                    price_text=price_text,
                )
                product.update({k: v for k, v in updated.items() if v is not None})
                if numbered_title:
                    product["title"] = numbered_title
                if price_text:
                    product["priceText"] = price_text
            except Exception as exc:
                logger.warning("Failed to update RapyShop product %s: %s", product_id, exc)

        if product_id and post_copy_path:
            try:
                uploaded = await pipeline._rapystore_client.upload_product_image(
                    product_id, post_copy_path
                )
                product.update({k: v for k, v in uploaded.items() if v is not None})
            except Exception as exc:
                logger.warning("Failed to upload product image to RapyShop DB %s: %s", product_id, exc)

        await message.answer("✍️ Membuat draft caption menarik & lucu dengan AI Hermes...")
        await _finish_produk_draft(
            message,
            shopee_url,
            product,
            local_media_path=post_copy_path,
            visual_description=visual_desc,
        )

    async def _send_pilih_page(target_msg: Message, page: int = 0) -> None:
        if not affiliate_enabled:
            await target_msg.answer("🛒 Fitur affiliate belum aktif.")
            return
        try:
            products = await pipeline._rapystore_client.list_products(limit=60)
        except Exception as exc:
            logger.exception("Failed to list RapyShop products for /pilih")
            await target_msg.answer(f"❌ Gagal mengambil daftar katalog: {html.escape(str(exc))}")
            return
        if not products:
            await target_msg.answer(
                "📭 Katalog masih kosong. Tambah produk dulu lewat <code>/produk &lt;link_shopee&gt;</code>.",
                parse_mode="HTML",
            )
            return

        page_size = 10
        total_pages = max(1, (len(products) + page_size - 1) // page_size)
        page = max(0, min(page, total_pages - 1))
        chunk = products[page * page_size : (page + 1) * page_size]

        kb_rows = []
        for item in chunk:
            pid = str(item.get("id") or "")
            title = str(item.get("title") or pid)
            price = str(item.get("priceText") or "")
            label = f"{title} ({price})" if price else title
            if len(label) > 48:
                label = label[:45] + "..."
            kb_rows.append([InlineKeyboardButton(text=label, callback_data=f"pick:{pid}")])

        if total_pages > 1:
            nav = []
            if page > 0:
                nav.append(InlineKeyboardButton(text="⬅️ Sebelumnya", callback_data=f"pickpage:{page - 1}"))
            if page < total_pages - 1:
                nav.append(InlineKeyboardButton(text="Berikutnya ➡️", callback_data=f"pickpage:{page + 1}"))
            if nav:
                kb_rows.append(nav)

        await target_msg.answer(
            f"📦 <b>Pilih Produk dari Katalog ({len(products)} produk)</b>\n"
            "Klik salah satu produk di bawah — bot akan otomatis generate caption &amp; menjadwalkannya:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
            parse_mode="HTML",
        )

    @router.message(Command("ganti"))
    async def handle_ganti(message: Message, state: FSMContext) -> None:
        """Replace an out-of-stock/dead product at #<num> with a new Shopee link/photo."""
        if not affiliate_enabled:
            await message.answer("🛒 Fitur affiliate belum aktif.")
            return
        await state.clear()
        raw_text = (message.caption or message.text or "").strip()
        shopee_url = extract_shopee_url(raw_text)
        m_num = re.search(r"(?:^|\s)#?(\d+)(?:\s|$)", raw_text[len("/ganti"):])
        if not m_num or not shopee_url:
            await message.answer(
                "🔄 <b>Ganti Produk Katalog</b>\n\n"
                "Format: <code>/ganti &lt;nomor&gt; &lt;link_shopee&gt; | Nama Baru | Harga</code>\n"
                "Contoh: <code>/ganti 4 https://s.shopee.co.id/xxxxx</code>\n"
                "<i>(Boleh sekalian lampirkan foto baru.)</i>",
                parse_mode="HTML",
            )
            return

        prod_num = int(m_num.group(1))
        try:
            products = await pipeline._rapystore_client.list_products(limit=100)
        except Exception as exc:
            await message.answer(f"❌ Gagal mengambil katalog: {html.escape(str(exc))}")
            return

        target = None
        for p in products:
            t = str(p.get("title") or "")
            if re.match(rf"^#{prod_num}(?:\s|-|$)", t):
                target = p
                break
        if target is None:
            await message.answer(f"❌ Produk nomor <b>#{prod_num}</b> tidak ditemukan di katalog.", parse_mode="HTML")
            return

        pid = str(target["id"])
        # Parse optional "| Nama | Harga"
        after_url = raw_text.split(shopee_url, 1)[1].strip() if shopee_url in raw_text else ""
        if after_url.startswith("|"):
            after_url = after_url[1:].strip()
        parts = [x.strip() for x in after_url.split("|") if x.strip()] if after_url else []
        new_name = parts[0][:200] if parts and len(parts[0]) >= 2 else None
        new_price = parts[1][:40] if len(parts) > 1 else None

        post_copy_path = ""
        visual_desc = ""
        if message.photo:
            await message.answer(f"🔄 Mengganti <b>#{prod_num}</b> &amp; menganalisis foto baru...", parse_mode="HTML")
            try:
                _, _, post_copy_path = await _save_telegram_catalog_photo(message)
                new_name, new_price, visual_desc = await _analyze_product_photo(
                    post_copy_path, new_name, new_price
                )
            except Exception as exc:
                logger.warning("Failed to process photo for /ganti: %s", exc)
        else:
            await message.answer(f"🔄 Memperbarui link produk <b>#{prod_num}</b>...", parse_mode="HTML")

        numbered_title = format_numbered_title(prod_num, new_name) if new_name else f"#{prod_num}"
        try:
            updated = await pipeline._rapystore_client.update_product(
                pid,
                title=numbered_title,
                price_text=new_price,
                affiliate_url=shopee_url,
            )
            target.update({k: v for k, v in updated.items() if v is not None})
            target["title"] = numbered_title
            target["affiliateUrl"] = shopee_url
            if new_price:
                target["priceText"] = new_price
        except Exception as exc:
            await message.answer(f"❌ Gagal update produk #{prod_num}: {html.escape(str(exc))}")
            return

        if post_copy_path:
            try:
                uploaded = await pipeline._rapystore_client.upload_product_image(pid, post_copy_path)
                target.update({k: v for k, v in uploaded.items() if v is not None})
            except Exception as exc:
                logger.warning("Failed to upload replacement image for #%s: %s", prod_num, exc)

        # Reactivate if previously marked dead & cancel stale queued posts for old link
        try:
            post_repo._conn.execute("DELETE FROM affiliate_product_state WHERE katalog_id = ?", (pid,))
            post_repo._conn.execute(
                "UPDATE posts SET status = 'CANCELLED' WHERE doc_filename = ? AND status IN ('SCHEDULED', 'PENDING_APPROVAL')",
                (f"affiliate_{pid}.txt",),
            )
            post_repo._conn.commit()
        except Exception:
            logger.warning("Failed to reset affiliate state on /ganti", exc_info=True)

        if not message.photo and not new_name:
            await state.set_state(ProductState.waiting_details)
            await state.update_data(shopee_url=shopee_url, product=target, prod_num=prod_num)
            skip_kb = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="⏭️ Lewati & Buat Draft", callback_data="produk:skip")]]
            )
            await message.answer(
                f"✅ Link <b>#{prod_num}</b> sudah diganti!\n\n"
                "Kirim <b>foto produk baru</b> (boleh pakai caption <code>Nama Produk | Harga</code>) "
                "agar gambar &amp; nama di website ikut terbarukan.",
                reply_markup=skip_kb,
                parse_mode="HTML",
            )
            return

        await _finish_produk_draft(
            message,
            shopee_url,
            target,
            local_media_path=post_copy_path,
            visual_description=visual_desc,
        )

    @router.message(Command("pilih"))
    async def handle_pilih(message: Message, state: FSMContext) -> None:
        await state.clear()
        await _send_pilih_page(message, page=0)

    @router.callback_query(F.data.startswith("pickpage:"))
    async def handle_pilih_page(callback: CallbackQuery) -> None:
        await callback.answer()
        if callback.message is None:
            return
        try:
            page = int((callback.data or "").split(":", 1)[1])
        except ValueError:
            page = 0
        await _send_pilih_page(callback.message, page=page)

    @router.callback_query(F.data.startswith("pick:"))
    async def handle_pick_product(callback: CallbackQuery) -> None:
        await callback.answer("⏳ Sedang generate & jadwalkan...")
        if callback.message is None or not affiliate_enabled:
            return
        product_id = (callback.data or "").split(":", 1)[1].strip()
        if not product_id:
            return
        try:
            products = await pipeline._rapystore_client.list_products(limit=100)
        except Exception as exc:
            await callback.message.answer(f"❌ Gagal mengambil produk dari DB: {html.escape(str(exc))}")
            return
        product = next((p for p in products if str(p.get("id") or "") == product_id), None)
        if product is None:
            await callback.message.answer("❌ Produk tidak ditemukan di katalog.")
            return

        title = str(product.get("title") or product_id)
        await callback.message.answer(
            f"✍️ Membuat caption &amp; menjadwalkan <b>{html.escape(title)}</b>...",
            parse_mode="HTML",
        )
        try:
            draft = await pipeline.create_affiliate_draft(
                chat_id=callback.message.chat.id,
                affiliate_url=str(product.get("affiliateUrl") or ""),
                product=product,
            )
            post_repo.mark_scheduled(int(draft["post_id"]), str(draft["scheduled_at_utc"]))
        except Exception as exc:
            logger.exception("Manual pick draft generation failed for %s", product_id)
            await callback.message.answer(
                f"❌ Gagal generate draft untuk <b>{html.escape(title)}</b>: {html.escape(str(exc))}",
                parse_mode="HTML",
            )
            return

        draft["reason"] = f"Manual dari katalog • Terjadwal otomatis {draft['recommended_time_wib']} WIB"
        await _send_preview(
            callback.message,
            draft,
            str(draft.get("media_path") or ""),
            str(draft.get("media_type") or "TEXT"),
        )

    @router.message(Command("quota"))
    async def handle_quota(message: Message) -> None:
        published, scheduled, target = _quota_stats()
        remaining = max(0, target - published - scheduled)
        total_slots = 10
        pub_blocks = min(total_slots, round((published / target) * total_slots))
        sched_blocks = min(total_slots - pub_blocks, round((scheduled / target) * total_slots))
        empty_blocks = max(0, total_slots - pub_blocks - sched_blocks)
        progress_bar = "🟩" * pub_blocks + "🟨" * sched_blocks + "⬜" * empty_blocks
        cta_cmd = "/produk" if not buzzer_enabled else "/newpost"

        lines = [
            "🎯 <b>Target Posting Hari Ini</b>\n",
            f"{progress_bar}  <b>{published + scheduled}/{target}</b>\n",
            f"✅ Tayang     : <b>{published}</b>",
            f"⏳ Terjadwal  : <b>{scheduled}</b>",
            f"🎯 Target     : <b>{target}</b>",
        ]
        if remaining > 0:
            lines.append(f"\n💪 Sisa <b>{remaining}</b> slot lagi hari ini. Gas <code>{cta_cmd}</code>!")
        elif scheduled > 0:
            lines.append("\n👍 Target aman — tinggal tunggu jadwal tayang.")
        else:
            lines.append("\n🏆 Target hari ini tercapai penuh! Pertahankan konsistensi.")
        await message.answer("\n".join(lines), parse_mode="HTML")

    @router.message(Command("cancel"))
    async def handle_cancel_command(message: Message, state: FSMContext) -> None:
        await state.clear()
        next_cmd = "/produk" if not buzzer_enabled else "/newpost"
        await message.answer(
            f"✅ Alur dibatalkan. Kirim <code>{next_cmd}</code> kalau mau mulai lagi.",
            parse_mode="HTML",
        )

    @router.message(Command("help"))
    async def handle_help(message: Message) -> None:
        primary_cmds: list[str] = []
        if affiliate_enabled:
            primary_cmds.append(
                "🛒 <code>/produk &lt;link shopee&gt;</code> — masuk katalog RapyShop + buat draft"
            )
            primary_cmds.append(
                "📦 <code>/pilih</code> — pilih produk yang sudah ada di katalog untuk dijadwalkan"
            )
            primary_cmds.append(
                "🔄 <code>/ganti &lt;no&gt; &lt;link&gt;</code> — ganti produk/link yang habis tanpa ubah nomor"
            )
        if buzzer_enabled:
            primary_cmds.append("🆕 <code>/newpost</code> — buat 1–10 post dari PDF/DOCX + media")
            primary_cmds.append("🧪 <code>/abtest</code> — bandingkan 2 varian caption")
        if news_enabled:
            primary_cmds.append("📰 <code>/berita</code> — buat draft dari berita RSS terbaru")

        auto_features = [
            "• <b>Best-Time Engine</b> — jadwal otomatis di jam views tertinggi akunmu",
            "• <b>Learning Loop</b> — evaluasi performa 24 jam pasca-tayang",
            "• <b>Auto-Reply Boost</b> — balas komentar awal untuk dorong jangkauan",
        ]
        if affiliate_enabled:
            auto_features.append(
                "• <b>Auto-Post Katalog</b> — pilih &amp; jadwalkan produk katalog aktif"
            )
        if buzzer_enabled:
            auto_features.append(
                "• <b>Auto-Recycle</b> — daur ulang post top performer dengan angle baru"
            )
            auto_features.append(
                "• <b>Niche Scouter</b> — pelajari hook dari post viral di niche sama"
            )

        sections = ["📖 <b>Panduan Perintah Lyra</b>"]
        if primary_cmds:
            sections.append("\n<b>⚡ Perintah Utama</b>\n" + "\n".join(primary_cmds))
        sections.append(
            "\n<b>📊 Antrian &amp; Performa</b>\n"
            "📋 <code>/queue</code> — lihat antrian post terjadwal\n"
            "🎯 <code>/quota</code> — cek target posting hari ini\n"
            "📈 <code>/stats</code> — jam &amp; hook angle paling banyak views"
        )
        sections.append(
            "\n<b>⚙️ Pengaturan</b>\n"
            "🔑 <code>/settoken &lt;TOKEN&gt;</code> — simpan token Threads API\n"
            "🚫 <code>/cancel</code> — batalkan alur yang sedang berjalan\n"
            "🏠 <code>/start</code> — buka menu utama"
        )
        sections.append("\n<b>🤖 Otomasi Aktif</b>\n" + "\n".join(auto_features))
        await message.answer("\n".join(sections), parse_mode="HTML")

    @router.message(Command("queue"))
    async def handle_queue(message: Message) -> None:
        scheduled = post_repo.list_scheduled_posts()
        if not scheduled:
            tip = "/produk" if not buzzer_enabled else "/newpost"
            await message.answer(
                f"📭 Belum ada post terjadwal. Kirim <code>{tip}</code> untuk membuat draft baru.",
                parse_mode="HTML",
            )
            return
        lines = [f"📋 <b>Antrian Post Terjadwal ({len(scheduled)})</b>\n"]
        for item in scheduled[:15]:
            raw_utc = item.get("scheduled_at_utc") or ""
            try:
                wib_str = datetime.fromisoformat(raw_utc).astimezone(WIB).strftime("%d %b %H:%M WIB")
            except ValueError:
                wib_str = raw_utc
            badge = "🛍️ AFFILIATE" if item.get("source_affiliate") else html.escape(item["media_type"])
            snippet = html.escape((item.get("caption") or "")[:65].replace("\n", " "))
            lines.append(
                f"• <b>#{item['id']}</b> [{badge}] — <code>{wib_str}</code>\n"
                f"  <i>{snippet}...</i>"
            )
        if len(scheduled) > 15:
            lines.append(f"\n<i>...dan {len(scheduled) - 15} antrian lainnya.</i>")
        await message.answer("\n".join(lines), parse_mode="HTML")

    @router.message(Command("stats"))
    async def handle_stats(message: Message) -> None:
        if insights_repo is None:
            await message.answer("⚠️ Insights repository belum dikonfigurasi.")
            return
        top_hours = insights_repo.get_top_hours_summary(limit=5)
        if not top_hours:
            await message.answer(
                "📊 Belum ada data Insights. Bot akan sync otomatis setelah token Threads disimpan."
            )
            return
        medals = ["🥇", "🥈", "🥉"]
        lines = ["📊 <b>Statistik Performa Akun</b>\n", "⏰ <b>Jam Terbaik (WIB)</b>"]
        for idx, row in enumerate(top_hours):
            prefix = medals[idx] if idx < len(medals) else "•"
            lines.append(
                f"{prefix} <code>{int(row['hour_wib']):02d}:00 WIB</code> — "
                f"<b>{row['avg_views']:,.0f}</b> avg views ({row['post_count']} post)"
            )
        angle_perf = post_repo.get_hook_angle_performance(limit=3)
        if angle_perf:
            lines.append("\n🎯 <b>Hook Angle Terbaik</b>")
            for row in angle_perf:
                lines.append(
                    f"• <b>{html.escape(row['hook_angle'])}</b> — "
                    f"{row['avg_views']:,.0f} avg views"
                )
        await message.answer("\n".join(lines), parse_mode="HTML")

    @router.message(Command("newpost"))
    async def handle_newpost(message: Message, state: FSMContext) -> None:
        if not buzzer_enabled:
            await message.answer(
                "🧹 Fitur buzzer (/newpost brief) sudah dihapus. "
                "Sekarang Lyra bot affiliate — kirim link Shopee pakai /produk.",
            )
            return
        await state.clear()
        await state.set_state(NewPostState.waiting_doc)
        await message.answer(
            "📄 <b>Kirim file brief konten (.pdf atau .docx)</b>\n"
            "Boleh sekalian link Google Drive berisi foto/video di dalam dokumennya.",
            parse_mode="HTML",
        )

    @router.message(Command("settoken"))
    async def handle_settoken(message: Message) -> None:
        if on_set_token is None:
            await message.answer("⚠️ Token handler belum dikonfigurasi.")
            return
        parts = (message.text or "").strip().split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await message.answer(
                "Cara pakai: <code>/settoken &lt;THREADS_ACCESS_TOKEN&gt;</code>",
                parse_mode="HTML",
            )
            return
        try:
            result = await on_set_token(parts[1].strip())
            await message.answer(result)
        except Exception as exc:
            logger.exception("Failed to save Threads token via /settoken")
            await message.answer(f"⚠️ Gagal simpan token: {html.escape(str(exc))}")

    async def _send_preview(
        message: Message,
        draft: dict[str, Any],
        media_path: str,
        media_type: str,
    ) -> None:
        preview_text = format_preview_message(draft)
        kb = build_preview_keyboard(draft["post_id"])
        has_file = bool(media_path) and Path(media_path).is_file()

        if has_file and media_type == "IMAGE":
            if len(preview_text) <= 1024:
                await message.answer_photo(FSInputFile(media_path), caption=preview_text, reply_markup=kb, parse_mode="HTML")
            else:
                await message.answer_photo(FSInputFile(media_path))
                await message.answer(preview_text, reply_markup=kb, parse_mode="HTML")
            return

        if has_file and media_type == "VIDEO":
            if len(preview_text) <= 1024:
                await message.answer_video(FSInputFile(media_path), caption=preview_text, reply_markup=kb, parse_mode="HTML")
            else:
                await message.answer_video(FSInputFile(media_path))
                await message.answer(preview_text, reply_markup=kb, parse_mode="HTML")
            return

        await message.answer(preview_text, reply_markup=kb, parse_mode="HTML")

    def _build_count_keyboard() -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="1 Post", callback_data="count:1"),
                    InlineKeyboardButton(text="2 Posts", callback_data="count:2"),
                    InlineKeyboardButton(text="3 Posts", callback_data="count:3"),
                    InlineKeyboardButton(text="5 Posts", callback_data="count:5"),
                ]
            ]
        )

    async def _ask_post_count(message: Message, state: FSMContext, info: str) -> None:
        await state.set_state(NewPostState.waiting_count)
        await message.answer(
            f"{info}\n\nMau berapa post dibuat dari dokumen ini? "
            "AI akan buat caption unik + jam posting berbeda untuk masing-masing.\n"
            "(Pilih di bawah atau ketik angka 1-10)",
            reply_markup=_build_count_keyboard(),
        )
        published, scheduled, target = _quota_stats()
        remaining_today = max(0, target - published - scheduled)
        await message.answer(
            f"🎯 Kuota hari ini: {published} tayang + {scheduled} terjadwal dari target {target}. "
            + (f"Sisa {remaining_today} post lagi untuk penuhi target." if remaining_today else "Target sudah aman!")
        )

    async def _run_batch_and_preview(
        message: Message,
        state: FSMContext,
        count: int,
    ) -> None:
        data = await state.get_data()
        doc_path = data.get("doc_path", "")
        doc_filename = data.get("doc_filename", "document")
        drive_url = data.get("drive_url")
        media_items: list[tuple[str, str]] = data.get("media_items") or []
        ab_mode = bool(data.get("ab_mode"))
        if ab_mode:
            count = 2
        await state.clear()

        if drive_url:
            await message.answer(f"⬇️ Mengunduh maksimal {count} media dari Google Drive...")
            downloaded_ids: list[str] = []
            try:
                media_items = await download_gdrive_media_batch(
                    drive_url,
                    str(media_root),
                    count=count,
                    exclude_file_ids=post_repo.list_used_drive_ids(),
                    downloaded_ids_out=downloaded_ids,
                )
                post_repo.record_used_drive_ids(downloaded_ids)
            except GoogleDriveDownloadError as exc:
                await message.answer(
                    f"⚠️ Gagal unduh media dari Google Drive ({html.escape(str(exc))}).\nCoba /newpost lagi."
                )
                return

        await message.answer(
            f"🤖 AI sedang membuat {count} draft dengan angle &amp; jam unik...\n"
            "Ini butuh 1-2 menit, sabar ya ☕"
        )
        try:
            drafts = await pipeline.process_batch_submission(
                chat_id=message.chat.id,
                doc_path=doc_path,
                doc_filename=doc_filename,
                media_items=media_items,
                count=count,
            )
        except Exception:
            logger.exception("Failed to process batch submission")
            await message.answer("⚠️ Gagal generate draft. Coba /newpost lagi ya.")
            return

        for draft in drafts:
            await _send_preview(
                message,
                draft,
                media_path=str(draft.get("media_path", "")),
                media_type=str(draft.get("media_type", "TEXT")),
            )

        if ab_mode and len(drafts) >= 2:
            from uuid import uuid4 as _uuid4
            group = f"AB-{_uuid4().hex[:8]}"
            post_repo.set_ab_group([int(d["post_id"]) for d in drafts], group)
            await message.answer(
                f"🧪 A/B Test '{group}' dibuat: 2 varian hook dijadwalkan di jam berbeda.\n"
                "Approve keduanya ya. Setelah 24 jam tayang, bot laporkan pemenangnya."
            )
        elif len(drafts) > 1:
            ids_csv = ",".join(str(d["post_id"]) for d in drafts)
            approve_all_kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=f"Approve All ({len(drafts)} Posts)",
                            callback_data=f"approveall:{ids_csv}",
                        )
                    ]
                ]
            )
            await message.answer(
                f"✨ {len(drafts)} draft selesai! Approve satu-satu di atas, atau semua sekaligus:",
                reply_markup=approve_all_kb,
            )

    @router.message(NewPostState.waiting_doc, F.document)
    async def handle_document(message: Message, state: FSMContext, bot: Bot) -> None:
        document = message.document
        filename = document.file_name or "document"
        ext = Path(filename).suffix.lower()

        if ext not in _ALLOWED_DOC_EXTENSIONS:
            await message.answer("⚠️ Format tidak didukung. Kirim file .pdf atau .docx ya.")
            return

        docs_dir = media_root / "docs"
        docs_dir.mkdir(parents=True, exist_ok=True)
        dest_path = docs_dir / f"{uuid4().hex}{ext}"

        await bot.download(document, destination=str(dest_path))
        await state.update_data(doc_path=str(dest_path), doc_filename=filename)

        text_only_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Post Text Only (No Media)", callback_data="textonly")]
            ]
        )

        data = await state.get_data()
        if data.get("ab_mode"):
            await state.set_state(NewPostState.waiting_media)
            await message.answer(
                "✅ Dokumen A/B diterima!\n"
                "Kirim 📷 foto / 🎥 video, paste link Google Drive publik, "
                "atau pilih Text Only. (Nanti otomatis dibuat 2 varian)",
                reply_markup=text_only_kb,
            )
            return

        urls = extract_document_urls(str(dest_path))
        drive_url = find_first_gdrive_url(urls)
        if drive_url:
            await state.update_data(drive_url=drive_url, media_items=[])
            await _ask_post_count(
                message,
                state,
                "Document received & Google Drive link detected.",
            )
            return

        await state.set_state(NewPostState.waiting_media)
        await message.answer(
            "✅ Dokumen diterima!\n"
            "Sekarang kirim 📷 foto / 🎥 video, paste link Google Drive publik, "
            "atau pilih Text Only.",
            reply_markup=text_only_kb,
        )

    @router.message(NewPostState.waiting_doc)
    async def handle_invalid_doc_step(message: Message) -> None:
        await message.answer("⚠️ Kirim file .pdf atau .docx ya.")

    @router.message(NewPostState.waiting_media, F.photo | F.video)
    async def handle_media(message: Message, state: FSMContext, bot: Bot) -> None:
        media_root.mkdir(parents=True, exist_ok=True)

        if message.photo:
            file_obj = message.photo[-1]
            media_type = "IMAGE"
            ext = ".jpg"
        else:
            file_obj = message.video
            media_type = "VIDEO"
            original_name = getattr(file_obj, "file_name", None) or "video.mp4"
            ext = Path(original_name).suffix.lower() or ".mp4"

        media_path = media_root / f"{uuid4().hex}{ext}"
        await bot.download(file_obj, destination=str(media_path))

        await state.update_data(drive_url=None, media_items=[(str(media_path), media_type)])
        await _ask_post_count(message, state, f"✅ {'Foto' if media_type == 'IMAGE' else 'Video'} diterima!")

    @router.message(NewPostState.waiting_media, F.text)
    async def handle_media_drive_link(message: Message, state: FSMContext) -> None:
        text = (message.text or "").strip()
        if not (parse_gdrive_file_id(text) or parse_gdrive_folder_id(text)):
            await message.answer("⚠️ Kirim foto/video, atau paste link Google Drive yang valid.")
            return

        await state.update_data(drive_url=text, media_items=[])
        await _ask_post_count(message, state, "✅ Link Google Drive diterima.")

    @router.callback_query(F.data == "textonly")
    async def handle_text_only(callback: CallbackQuery, state: FSMContext) -> None:
        data = await state.get_data()
        doc_path = data.get("doc_path")
        if not doc_path:
            await callback.answer("Tidak ada sesi dokumen aktif. Kirim /newpost dulu.", show_alert=True)
            return
        await state.update_data(drive_url=None, media_items=[("", "TEXT")])
        await callback.answer("Mode text-only dipilih")
        if callback.message is not None:
            await _ask_post_count(callback.message, state, "📝 Mode text-only (tanpa media).")

    @router.callback_query(F.data.startswith("count:"))
    async def handle_count_callback(callback: CallbackQuery, state: FSMContext) -> None:
        raw = (callback.data or "").split(":", 1)[1]
        try:
            count = max(1, min(10, int(raw)))
        except ValueError:
            await callback.answer("Jumlah tidak valid.", show_alert=True)
            return
        await callback.answer(f"Generating {count} post(s)...")
        if callback.message is not None:
            await _run_batch_and_preview(callback.message, state, count)

    @router.message(NewPostState.waiting_count, F.text)
    async def handle_count_text(message: Message, state: FSMContext) -> None:
        try:
            count = int((message.text or "").strip())
            if not 1 <= count <= 10:
                raise ValueError
        except ValueError:
            await message.answer("⚠️ Masukkan angka 1-10 ya.")
            return
        await _run_batch_and_preview(message, state, count)

    @router.message(NewPostState.waiting_media)
    async def handle_invalid_media_step(message: Message) -> None:
        await message.answer("⚠️ Kirim foto atau video ya.")

    @router.callback_query(F.data.startswith("approve:"))
    async def handle_approve(callback: CallbackQuery) -> None:
        post_id = _parse_callback_post_id(callback.data)
        if post_id is None:
            await callback.answer("Post ID tidak valid.", show_alert=True)
            return

        post = post_repo.get_post(post_id)
        if post is None or not post.get("scheduled_at_utc"):
            await callback.answer("Draft tidak ditemukan / jadwal kosong.", show_alert=True)
            return

        post_repo.mark_scheduled(post_id, post["scheduled_at_utc"])
        await callback.answer("Post terjadwal! 🎉")
        if callback.message is not None:
            try:
                wib_str = datetime.fromisoformat(post["scheduled_at_utc"]).astimezone(WIB).strftime("%Y-%m-%d %H:%M WIB")
            except ValueError:
                wib_str = post["scheduled_at_utc"]
            await callback.message.answer(
                f"✅ Post #{post_id} dijadwalkan tayang pada <b>{wib_str}</b>.\n"
                "Bot akan publikasi otomatis & kirim laporan performanya 24 jam kemudian. 🚀",
                parse_mode="HTML",
            )

    @router.callback_query(F.data.startswith("approveall:"))
    async def handle_approve_all(callback: CallbackQuery) -> None:
        raw_ids = (callback.data or "").split(":", 1)[1]
        try:
            post_ids = [int(x) for x in raw_ids.split(",") if x.strip()]
        except ValueError:
            await callback.answer("Invalid post IDs.", show_alert=True)
            return
        updated = post_repo.mark_many_scheduled(post_ids)
        await callback.answer(f"{updated} post terjadwal! 🎉")
        if callback.message is not None:
            await callback.message.answer(
                f"✅ {updated} post dijadwalkan: {', '.join(f'#{i}' for i in post_ids)}\n"
                "Semua tayang otomatis sesuai jadwal masing-masing. 🚀"
            )

    @router.callback_query(F.data.startswith("regen:"))
    async def handle_regen(callback: CallbackQuery) -> None:
        post_id = _parse_callback_post_id(callback.data)
        if post_id is None:
            await callback.answer("Post ID tidak valid.", show_alert=True)
            return

        await callback.answer("Regenerate draft baru...")
        try:
            draft = await pipeline.regenerate_draft(post_id)
        except Exception:
            logger.exception("Failed to regenerate draft for post_id=%s", post_id)
            if callback.message is not None:
                await callback.message.answer("⚠️ Gagal regenerate. Coba lagi ya.")
            return

        if callback.message is not None:
            post = post_repo.get_post(post_id) or {}
            await _send_preview(
                callback.message,
                draft,
                media_path=str(post.get("media_path", "")),
                media_type=str(post.get("media_type", "TEXT")),
            )

    @router.callback_query(F.data.startswith("edittime:"))
    async def handle_edit_time(callback: CallbackQuery, state: FSMContext) -> None:
        post_id = _parse_callback_post_id(callback.data)
        if post_id is None:
            await callback.answer("Invalid post ID.", show_alert=True)
            return

        await state.update_data(editing_post_id=post_id)
        await state.set_state(NewPostState.waiting_custom_time)
        await callback.answer()
        if callback.message is not None:
            await callback.message.answer(
                "🕐 Kirim jam baru untuk post ini (WIB):\n"
                "<code>YYYY-MM-DD HH:MM</code> atau cukup <code>HH:MM</code>",
                parse_mode="HTML",
            )

    @router.message(NewPostState.waiting_custom_time, F.text)
    async def handle_custom_time_input(message: Message, state: FSMContext) -> None:
        try:
            scheduled_at_utc = parse_wib_time_input(message.text or "")
        except ValueError:
            await message.answer(
                "⚠️ Format jam salah. Contoh: <code>2026-11-30 19:30</code> atau <code>19:30</code> (WIB).",
                parse_mode="HTML",
            )
            return

        data = await state.get_data()
        post_id = data.get("editing_post_id")
        await state.clear()

        if post_id is None:
            await message.answer("⚠️ Tidak ada post yang diedit. Mulai lagi dengan /newpost.")
            return

        post_repo.mark_scheduled(int(post_id), scheduled_at_utc)
        wib_str = datetime.fromisoformat(scheduled_at_utc).astimezone(WIB).strftime("%Y-%m-%d %H:%M WIB")
        await message.answer(
            f"✅ Post #{post_id} dijadwalkan tayang pada <b>{wib_str}</b>. 🚀",
            parse_mode="HTML",
        )

    @router.callback_query(F.data.startswith("editcap:"))
    async def handle_edit_caption(callback: CallbackQuery, state: FSMContext) -> None:
        post_id = _parse_callback_post_id(callback.data)
        if post_id is None:
            await callback.answer("Post ID tidak valid.", show_alert=True)
            return
        post = post_repo.get_post(post_id)
        if post is None or post.get("status") not in ("PENDING_APPROVAL", "SCHEDULED"):
            await callback.answer("Post tidak bisa diedit (sudah tayang/dibatalkan).", show_alert=True)
            return
        await state.update_data(editing_caption_id=post_id)
        await state.set_state(NewPostState.waiting_edit_caption)
        await callback.answer()
        if callback.message is not None:
            await callback.message.answer(
                f"✍️ Kirim caption baru untuk post #{post_id} "
                "(maksimal 500 karakter, kirim teks saja):"
            )

    @router.message(NewPostState.waiting_edit_caption, F.text)
    async def handle_edit_caption_input(message: Message, state: FSMContext) -> None:
        new_caption = (message.text or "").strip()
        if not new_caption:
            await message.answer("⚠️ Caption kosong. Kirim teks ya.")
            return
        data = await state.get_data()
        post_id = data.get("editing_caption_id")
        await state.clear()
        if post_id is None:
            await message.answer("⚠️ Tidak ada post yang diedit. Mulai lagi dengan /newpost.")
            return
        if len(new_caption) > 500:
            new_caption = new_caption[:497] + "..."
        if post_repo.update_caption(int(post_id), new_caption):
            await message.answer(
                f"✅ Caption post #{post_id} diperbarui!\n\n"
                f"{html.escape(new_caption)}",
                parse_mode="HTML",
            )
        else:
            await message.answer("⚠️ Post tidak bisa diedit (sudah tayang/dibatalkan).")

    @router.callback_query(F.data.startswith("cancel:"))
    async def handle_cancel(callback: CallbackQuery) -> None:
        post_id = _parse_callback_post_id(callback.data)
        if post_id is None:
            await callback.answer("Invalid post ID.", show_alert=True)
            return

        post = post_repo.get_post(post_id)
        post_repo.mark_cancelled(post_id)
        if post is not None:
            _remove_file_if_exists(post.get("media_path"))

        await callback.answer("Post dibatalkan.")
        if callback.message is not None:
            await callback.message.answer(f"🗑️ Post #{post_id} dibatalkan.")

    return router
