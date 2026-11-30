# Threads Auto-Poster & Views Optimizer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Membangun Telegram Bot berbasis Python untuk mengotomasi ekstraksi dokumen (`.pdf`/`.docx`), analisis visual foto/video, optimasi caption & jam upload berbasis Threads Insights historis via Nous Hermes, approval interaktif di Telegram, dan auto-publish ke Threads Graph API dari VPS.

**Architecture:** Aplikasi monolith modular Python (`src/`) dengan SQLite (WAL mode) sebagai penyimpanan persisten untuk draf/jadwal (`posts`), riwayat performa (`insights_history`), dan token (`auth_tokens`). FastAPI melayani endpoint media sementara bertanda tangan HMAC (untuk diambil server Meta saat publish) dan OAuth callback, berjalan bersama `aiogram` 3.x dan `APScheduler` dalam satu proses asyncio.

**Tech Stack:** Python 3.12+ (teruji di 3.14), `aiogram` 3.x, `FastAPI`, `uvicorn`, `APScheduler`, `httpx`, `pypdf`, `python-docx`, `ffmpeg` (CLI sistem), `pydantic-settings`, `pytest`, `pytest-asyncio`.

**Spec:** [PRD.md](../../../PRD.md), [arsitektur.json](../../arsitektur/arsitektur.json), [arsitektur.md](../../arsitektur/arsitektur.md)

## Global Constraints
- Semua kredensial disimpan di `.env`, tidak pernah di-hardcode atau di-log (`NFR-001`, `NFR-005`).
- Whitelist tunggal Telegram berbasis `TELEGRAM_ALLOWED_USER_ID` (`FR-001`).
- Panjang caption Threads wajib `<= 500` karakter (`FR-006`).
- Semua tampilan & penjadwalan user menggunakan `Asia/Jakarta` (WIB), disimpan sebagai UTC ISO-8601 di SQLite (`NFR-006`).
- Media sementara hanya diakses via HMAC-signed URL berbatas waktu dan dihapus setelah publish sukses (`NFR-002`, `FR-008`).
- Setiap modul di `src/<modul>/` memiliki `agents.md` (maks ±80 baris) sesuai standar [agent.md](/home/arrafi/RAFI/agent.md).

---

## File Structure

| Path | Tanggung Jawab |
|------|----------------|
| `pyproject.toml`, `requirements.txt`, `.env.example`, `.gitignore` | Konfigurasi proyek, dependensi ter-pin, template env |
| `src/config.py` | Validasi & pemuatan konfigurasi `.env` via `pydantic-settings` |
| `src/db/schema.py`, `src/db/repositories.py` | Inisialisasi SQLite (WAL) & CRUD `posts`, `insights_history`, `auth_tokens` |
| `src/extractors/document.py`, `src/extractors/video.py` | Ekstraksi teks `.pdf`/`.docx` & keyframe video via `ffmpeg` |
| `src/ai/vision.py`, `src/ai/copywriter.py` | Vision Adapter (deskripsi foto/keyframe) & Nous Hermes copywriter + best-hour selector |
| `src/media_server/signing.py`, `src/media_server/app.py` | Generator/validator HMAC URL & FastAPI app (`/media/{token}`, `/oauth/threads/callback`, `/health`) |
| `src/threads/client.py` | Client Threads Graph API (publish container, polling, insights sync, OAuth/refresh token) |
| `src/pipeline/service.py` | Orkestrasi `/newpost` -> ekstrak -> insights context -> AI draft -> simpan/regenerate |
| `src/bot/middleware.py`, `src/bot/handlers.py` | Whitelist middleware, FSM input dokumen+media, preview & inline keyboard approval |
| `src/scheduler/jobs.py` | Job publish terjadwal (dengan retry & cleanup), sync insights, dan refresh token |
| `src/main.py` | Entrypoint tunggal menjalankan FastAPI + APScheduler + aiogram polling |
| `tests/test_*.py` | Unit & integration tests untuk setiap modul (dengan mock HTTP/AI/Telegram) |

---

### Task 1: Project Scaffolding, Config, & SQLite Repositories (`src/db`)

**Files:**
- Create: `requirements.txt`, `.env.example`, `.gitignore`, `src/__init__.py`, `src/config.py`
- Create: `src/db/__init__.py`, `src/db/schema.py`, `src/db/repositories.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces:
  - `Settings` (`src/config.py`)
  - `init_db(db_path: str) -> sqlite3.Connection` (`src/db/schema.py`)
  - `PostRepository(conn)`, `InsightsRepository(conn)`, `TokenRepository(conn)` (`src/db/repositories.py`)

- [ ] **Step 1: Siapkan struktur proyek, `.venv`, dan file konfigurasi dasar**

```bash
git init
python3 -m venv .venv
```

Buat `requirements.txt`:
```text
aiogram==3.15.0
fastapi==0.115.6
uvicorn==0.34.0
apscheduler==3.11.0
httpx==0.28.1
pypdf==5.1.0
python-docx==1.1.2
pydantic==2.10.4
pydantic-settings==2.7.1
pytest==8.3.4
pytest-asyncio==0.25.2
```

Install ke `.venv`:
```bash
.venv/bin/pip install -r requirements.txt
```

- [ ] **Step 2: Write the failing test (`tests/test_db.py`)**

```python
from datetime import datetime, timezone
from src.db.schema import init_db
from src.db.repositories import PostRepository, InsightsRepository, TokenRepository


def test_post_lifecycle_and_insights_aggregation(tmp_path):
    db_file = tmp_path / "test.db"
    conn = init_db(str(db_file))
    posts = PostRepository(conn)
    insights = InsightsRepository(conn)
    tokens = TokenRepository(conn)

    post_id = posts.create_draft(
        telegram_chat_id=12345,
        doc_filename="panduan.pdf",
        doc_summary="Ringkasan materi",
        media_path="/tmp/img.jpg",
        media_type="IMAGE",
        media_description="Foto meja kerja",
    )
    assert post_id > 0

    posts.update_draft_ai(
        post_id=post_id,
        caption="Hook menarik untuk views",
        scheduled_at_utc="2026-11-28T12:00:00+00:00",
        ai_reason="Jam 19:00 WIB historis tinggi",
        status="PENDING_APPROVAL",
    )
    posts.mark_scheduled(post_id, "2026-11-28T12:00:00+00:00")
    due = posts.list_due_posts("2026-11-28T12:01:00+00:00")
    assert len(due) == 1
    assert due[0]["caption"] == "Hook menarik untuk views"

    insights.upsert_metric(
        threads_post_id="th_1",
        published_at_utc="2026-11-27T12:00:00+00:00",
        published_hour_wib=19,
        published_day_wib="Friday",
        media_type="IMAGE",
        caption_snippet="Contoh hook",
        views=1500,
        likes=50,
        replies=10,
        reposts=5,
        quotes=2,
    )
    top_hours = insights.get_top_hours_summary(limit=3)
    assert top_hours[0]["hour_wib"] == 19
    assert top_hours[0]["avg_views"] == 1500.0

    tokens.save_token("threads", "tok_abc", "2027-01-27T00:00:00+00:00")
    tok = tokens.get_token("threads")
    assert tok["access_token"] == "tok_abc"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_db.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'src.db'`)

- [ ] **Step 4: Write `src/config.py`, `src/db/schema.py`, and `src/db/repositories.py`**

Implementasikan `src/config.py` dengan `BaseSettings` untuk `.env`, `src/db/schema.py` dengan `PRAGMA journal_mode=WAL;` dan tabel `posts`, `insights_history`, `auth_tokens`, serta `src/db/repositories.py` dengan method CRUD sesuai test di atas.

- [ ] **Step 5: Run test to verify it passes & commit**

Run: `.venv/bin/pytest tests/test_db.py -v`
Expected: PASS

```bash
git add requirements.txt .env.example .gitignore src/ tests/test_db.py
git commit -m "feat: scaffold project config and sqlite repositories"
```

---

### Task 2: Document & Video Keyframe Extractors (`src/extractors`)

**Files:**
- Create: `src/extractors/__init__.py`, `src/extractors/document.py`, `src/extractors/video.py`
- Test: `tests/test_extractors.py`

**Interfaces:**
- Produces:
  - `extract_document_text(file_path: str, max_chars: int = 12000) -> str`
  - `extract_video_keyframes(video_path: str, output_dir: str, count: int = 3) -> list[str]`

- [ ] **Step 1: Write the failing test (`tests/test_extractors.py`)**

```python
import pytest
from docx import Document
from src.extractors.document import extract_document_text, DocumentExtractionError
from src.extractors.video import extract_video_keyframes


def test_extract_docx_text(tmp_path):
    doc_path = tmp_path / "guide.docx"
    doc = Document()
    doc.add_paragraph("Panduan Konten Threads")
    doc.add_paragraph("Fokus pada hook 3 detik pertama.")
    doc.save(str(doc_path))

    text = extract_document_text(str(doc_path))
    assert "Panduan Konten Threads" in text
    assert "hook 3 detik pertama" in text


def test_extract_unsupported_extension_raises(tmp_path):
    bad = tmp_path / "notes.txt"
    bad.write_text("hello")
    with pytest.raises(DocumentExtractionError):
        extract_document_text(str(bad))


def test_extract_video_keyframes_invokes_ffmpeg(monkeypatch, tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")
    out_dir = tmp_path / "frames"

    def fake_run(cmd, check, capture_output, text):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "frame_001.jpg").write_bytes(b"jpg1")
        (out_dir / "frame_002.jpg").write_bytes(b"jpg2")

    monkeypatch.setattr("subprocess.run", fake_run)
    frames = extract_video_keyframes(str(video), str(out_dir), count=2)
    assert len(frames) == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_extractors.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `src/extractors/document.py` and `src/extractors/video.py`**

Gunakan `pypdf.PdfReader` untuk `.pdf`, `docx.Document` untuk `.docx`, lempar `DocumentExtractionError` jika file kosong/korup/ekstensi tidak didukung. Gunakan `ffmpeg` via `subprocess.run` untuk mengekstrak keyframe JPEG ke `output_dir`.

- [ ] **Step 4: Run test to verify it passes & commit**

Run: `.venv/bin/pytest tests/test_extractors.py -v`
Expected: PASS

```bash
git add src/extractors/ tests/test_extractors.py
git commit -m "feat: add pdf/docx text and ffmpeg keyframe extractors"
```

---

### Task 3: Hybrid AI Adapters (`src/ai`)

**Files:**
- Create: `src/ai/__init__.py`, `src/ai/vision.py`, `src/ai/copywriter.py`
- Test: `tests/test_ai.py`

**Interfaces:**
- Produces:
  - `VisionAnalyzer.describe_media(image_paths: list[str]) -> str`
  - `CopywriterDraft` dataclass (`caption: str`, `recommended_time_wib: str`, `reason: str`, `hook_angle: str`)
  - `NousCopywriter.generate_draft(doc_text: str, visual_desc: str, insights_summary: list[dict], now_wib: datetime) -> CopywriterDraft`

- [ ] **Step 1: Write the failing test (`tests/test_ai.py`)**

```python
import json
from datetime import datetime
from zoneinfo import ZoneInfo
import httpx
import pytest
from src.ai.copywriter import NousCopywriter, CopywriterDraft


@pytest.mark.asyncio
async def test_nous_copywriter_enforces_500_char_limit_and_parses_json():
    long_caption = "A" * 550
    payload = {
        "choices": [{
            "message": {
                "content": json.dumps({
                    "caption": long_caption,
                    "recommended_time_wib": "2026-11-28 19:30",
                    "reason": "Jam 19:30 WIB memiliki rata-rata views tertinggi",
                    "hook_angle": "Curiosity gap"
                })
            }
        }]
    }

    def handler(request):
        return httpx.Response(200, json=payload)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cw = NousCopywriter(api_key="k", base_url="https://api.example.com/v1", model="my4-flash", http_client=client)
    draft = await cw.generate_draft(
        doc_text="Panduan singkat",
        visual_desc="Foto laptop di kafe",
        insights_summary=[{"hour_wib": 19, "avg_views": 1800, "post_count": 4}],
        now_wib=datetime(2026, 11, 28, 16, 0, tzinfo=ZoneInfo("Asia/Jakarta")),
    )
    assert isinstance(draft, CopywriterDraft)
    assert len(draft.caption) <= 500
    assert draft.recommended_time_wib == "2026-11-28 19:30"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_ai.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `src/ai/vision.py` and `src/ai/copywriter.py`**

`VisionAnalyzer` mengirim base64 image(s) ke endpoint vision OpenAI-compatible/Gemini untuk menghasilkan deskripsi visual ringkas. `NousCopywriter` mengirim prompt terstruktur (dokumen + deskripsi visual + top-hours Insights historis + waktu sekarang WIB) ke endpoint OpenAI-compatible Nous Hermes, mem-parse JSON, dan memotong/menormalisasi caption agar pasti `<= 500` karakter.

- [ ] **Step 4: Run test to verify it passes & commit**

Run: `.venv/bin/pytest tests/test_ai.py -v`
Expected: PASS

```bash
git add src/ai/ tests/test_ai.py
git commit -m "feat: add vision analyzer and nous hermes copywriter adapters"
```

---

### Task 4: Signed Media Server & OAuth Callback (`src/media_server`)

**Files:**
- Create: `src/media_server/__init__.py`, `src/media_server/signing.py`, `src/media_server/app.py`
- Test: `tests/test_media_server.py`

**Interfaces:**
- Produces:
  - `sign_media_token(post_id: int, secret: str, expires_ts: int) -> str`
  - `verify_media_token(token: str, secret: str, now_ts: int | None = None) -> int`
  - `create_fastapi_app(settings, post_repo, on_oauth_code=None) -> FastAPI`

- [ ] **Step 1: Write the failing test (`tests/test_media_server.py`)**

```python
import time
from fastapi.testclient import TestClient
from src.db.schema import init_db
from src.db.repositories import PostRepository
from src.media_server.signing import sign_media_token
from src.media_server.app import create_fastapi_app
from src.config import Settings


def test_signed_media_url_serves_file_and_rejects_tampered(tmp_path):
    media_file = tmp_path / "photo.jpg"
    media_file.write_bytes(b"jpeg-bytes")

    conn = init_db(str(tmp_path / "db.sqlite"))
    repo = PostRepository(conn)
    post_id = repo.create_draft(1, "doc.pdf", "sum", str(media_file), "IMAGE", "desc")

    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        TELEGRAM_ALLOWED_USER_ID=1,
        THREADS_APP_ID="app",
        THREADS_APP_SECRET="sec",
        THREADS_REDIRECT_URI="https://example.com/cb",
        PUBLIC_BASE_URL="https://example.com",
        MEDIA_SIGNING_SECRET="super-secret",
        NOUS_API_KEY="k",
        VISION_API_KEY="v",
        DB_PATH=str(tmp_path / "db.sqlite"),
        MEDIA_DIR=str(tmp_path),
    )
    app = create_fastapi_app(settings, repo)
    client = TestClient(app)

    token = sign_media_token(post_id, "super-secret", int(time.time()) + 300)
    resp = client.get(f"/media/{token}")
    assert resp.status_code == 200
    assert resp.content == b"jpeg-bytes"

    bad = client.get("/media/invalid.token")
    assert bad.status_code == 403
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_media_server.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `src/media_server/signing.py` and `src/media_server/app.py`**

Implementasikan HMAC-SHA256 signing (`post_id:expires_ts:sig` di-encode URL-safe base64), endpoint `GET /media/{token}`, `GET /health`, dan `GET /oauth/threads/callback`.

- [ ] **Step 4: Run test to verify it passes & commit**

Run: `.venv/bin/pytest tests/test_media_server.py -v`
Expected: PASS

```bash
git add src/media_server/ tests/test_media_server.py
git commit -m "feat: add hmac-signed temporary media server and oauth callback"
```

---

### Task 5: Threads Graph API Client (`src/threads`)

**Files:**
- Create: `src/threads/__init__.py`, `src/threads/client.py`
- Test: `tests/test_threads.py`

**Interfaces:**
- Produces:
  - `ThreadsClient(http_client: httpx.AsyncClient)`
  - `publish_media_post(user_id: str, access_token: str, media_type: str, media_url: str, caption: str) -> dict` (mengembalikan `{"container_id": ..., "post_id": ..., "permalink": ...}`)
  - `fetch_user_threads_with_insights(user_id: str, access_token: str, limit: int = 25) -> list[dict]`
  - `refresh_long_lived_token(access_token: str) -> dict`

- [ ] **Step 1: Write the failing test (`tests/test_threads.py`)**

```python
import httpx
import pytest
from src.threads.client import ThreadsClient


@pytest.mark.asyncio
async def test_publish_media_post_creates_polls_and_publishes():
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, str(request.url)))
        if request.url.path.endswith("/threads") and request.method == "POST":
            return httpx.Response(200, json={"id": "cont_123"})
        if request.url.path.endswith("/cont_123") and request.method == "GET":
            return httpx.Response(200, json={"status": "FINISHED"})
        if request.url.path.endswith("/threads_publish"):
            return httpx.Response(200, json={"id": "post_456"})
        if request.url.path.endswith("/post_456"):
            return httpx.Response(200, json={"id": "post_456", "permalink": "https://www.threads.net/@u/post/456"})
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tc = ThreadsClient(http_client=client, poll_interval_sec=0.0)
    res = await tc.publish_media_post("me", "tok", "IMAGE", "https://ex.com/media/1", "Halo Threads")
    assert res["container_id"] == "cont_123"
    assert res["post_id"] == "post_456"
    assert res["permalink"] == "https://www.threads.net/@u/post/456"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_threads.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `src/threads/client.py`**

Implementasikan alur resmi Meta Threads Graph API (`https://graph.threads.net/v1.0/...`): buat container (`IMAGE` dengan `image_url` atau `VIDEO` dengan `video_url`), poll status container sampai `FINISHED` (gagal jika `ERROR`), publish container, ambil permalink, tarik list threads + insights (`views,likes,replies,reposts,quotes`), serta refresh token (`grant_type=th_refresh_token`).

- [ ] **Step 4: Run test to verify it passes & commit**

Run: `.venv/bin/pytest tests/test_threads.py -v`
Expected: PASS

```bash
git add src/threads/ tests/test_threads.py
git commit -m "feat: add threads graph api client for publish, insights, and token refresh"
```

---

### Task 6: Content Orchestration Pipeline (`src/pipeline`)

**Files:**
- Create: `src/pipeline/__init__.py`, `src/pipeline/service.py`
- Test: `tests/test_pipeline.py`

**Interfaces:**
- Produces:
  - `ContentPipeline(post_repo, insights_repo, vision_analyzer, copywriter, temp_dir)`
  - `process_submission(chat_id: int, doc_path: str, doc_filename: str, media_path: str, media_type: str) -> dict`
  - `regenerate_draft(post_id: int) -> dict`

- [ ] **Step 1: Write the failing test (`tests/test_pipeline.py`)**

```python
import pytest
from src.db.schema import init_db
from src.db.repositories import PostRepository, InsightsRepository
from src.ai.copywriter import CopywriterDraft
from src.pipeline.service import ContentPipeline


class FakeVision:
    def __init__(self):
        self.calls = 0

    async def describe_media(self, image_paths):
        self.calls += 1
        return "Foto produk di meja kayu"


class FakeCopywriter:
    def __init__(self):
        self.calls = 0

    async def generate_draft(self, doc_text, visual_desc, insights_summary, now_wib):
        self.calls += 1
        return CopywriterDraft(
            caption=f"Draft #{self.calls}: {visual_desc}",
            recommended_time_wib="2026-11-28 19:30",
            reason="Prime time + Insights historis",
            hook_angle="Problem-Solution",
        )


@pytest.mark.asyncio
async def test_pipeline_caches_extraction_on_regenerate(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "db.sqlite"))
    posts = PostRepository(conn)
    insights = InsightsRepository(conn)
    vision = FakeVision()
    cw = FakeCopywriter()

    monkeypatch.setattr("src.pipeline.service.extract_document_text", lambda p: "Isi dokumen panduan")
    img = tmp_path / "img.jpg"
    img.write_bytes(b"jpg")

    pipe = ContentPipeline(posts, insights, vision, cw, str(tmp_path / "frames"))
    res1 = await pipe.process_submission(1, str(tmp_path / "d.pdf"), "d.pdf", str(img), "IMAGE")
    assert res1["caption"].startswith("Draft #1")
    assert vision.calls == 1

    res2 = await pipe.regenerate_draft(res1["post_id"])
    assert res2["caption"].startswith("Draft #2")
    assert vision.calls == 1  # tidak memanggil Vision API ulang
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_pipeline.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `src/pipeline/service.py`**

Implementasikan konversi waktu WIB <-> UTC ISO-8601, pemanggilan extractor + vision + insights summary + copywriter, penyimpanan ke SQLite, dan `regenerate_draft` yang menggunakan ulang `doc_summary` & `media_description` yang sudah tersimpan.

- [ ] **Step 4: Run test to verify it passes & commit**

Run: `.venv/bin/pytest tests/test_pipeline.py -v`
Expected: PASS

```bash
git add src/pipeline/ tests/test_pipeline.py
git commit -m "feat: add content orchestration pipeline with vision caching"
```

---

### Task 7: Telegram Bot Whitelist & Approval Flow (`src/bot`)

**Files:**
- Create: `src/bot/__init__.py`, `src/bot/middleware.py`, `src/bot/handlers.py`
- Test: `tests/test_bot.py`

**Interfaces:**
- Produces:
  - `WhitelistMiddleware(allowed_user_id: int)`
  - `build_preview_keyboard(post_id: int) -> InlineKeyboardMarkup`
  - `create_router(pipeline, post_repo, media_dir: str) -> Router`

- [ ] **Step 1: Write the failing test (`tests/test_bot.py`)**

```python
import pytest
from types import SimpleNamespace
from src.bot.middleware import is_authorized_user
from src.bot.handlers import build_preview_keyboard, parse_wib_time_input


def test_whitelist_and_time_parser():
    assert is_authorized_user(111, 111) is True
    assert is_authorized_user(222, 111) is False

    kb = build_preview_keyboard(42)
    callbacks = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "approve:42" in callbacks
    assert "regen:42" in callbacks
    assert "edittime:42" in callbacks
    assert "cancel:42" in callbacks

    utc_iso = parse_wib_time_input("2026-11-28 20:00")
    assert utc_iso == "2026-11-28T13:00:00+00:00"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_bot.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `src/bot/middleware.py` and `src/bot/handlers.py`**

Implementasikan `WhitelistMiddleware` untuk `Message` dan `CallbackQuery`, FSM `NewPostState` (`waiting_doc`, `waiting_media`, `waiting_custom_time`), unduh dokumen & media ke `MEDIA_DIR`, tampilkan preview + inline keyboard, serta handler callback `approve`, `regen`, `edittime`, dan `cancel`.

- [ ] **Step 4: Run test to verify it passes & commit**

Run: `.venv/bin/pytest tests/test_bot.py -v`
Expected: PASS

```bash
git add src/bot/ tests/test_bot.py
git commit -m "feat: add telegram bot whitelist middleware and approval handlers"
```

---

### Task 8: Scheduler Jobs & Main Entrypoint (`src/scheduler`, `src/main.py`)

**Files:**
- Create: `src/scheduler/__init__.py`, `src/scheduler/jobs.py`, `src/main.py`
- Test: `tests/test_scheduler.py`

**Interfaces:**
- Produces:
  - `run_due_posts(post_repo, token_repo, threads_client, settings, notify_fn)`
  - `run_insights_sync(insights_repo, token_repo, threads_client, settings)`
  - `run_token_refresh(token_repo, threads_client, notify_fn)`

- [ ] **Step 1: Write the failing test (`tests/test_scheduler.py`)**

```python
import pytest
from src.db.schema import init_db
from src.db.repositories import PostRepository, TokenRepository
from src.config import Settings
from src.scheduler.jobs import run_due_posts


class FakeThreads:
    async def publish_media_post(self, user_id, access_token, media_type, media_url, caption):
        assert media_url.startswith("https://example.com/media/")
        return {"container_id": "c1", "post_id": "p1", "permalink": "https://threads.net/p1"}


@pytest.mark.asyncio
async def test_run_due_posts_publishes_and_cleans_media(tmp_path):
    media = tmp_path / "img.jpg"
    media.write_bytes(b"img")

    conn = init_db(str(tmp_path / "db.sqlite"))
    posts = PostRepository(conn)
    tokens = TokenRepository(conn)
    tokens.save_token("threads", "tok_live", "2027-01-01T00:00:00+00:00")

    pid = posts.create_draft(123, "d.pdf", "sum", str(media), "IMAGE", "desc")
    posts.update_draft_ai(pid, "Caption oke", "2020-01-01T00:00:00+00:00", "reason", "PENDING_APPROVAL")
    posts.mark_scheduled(pid, "2020-01-01T00:00:00+00:00")

    sent = []

    async def notify(chat_id, text):
        sent.append((chat_id, text))

    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        TELEGRAM_ALLOWED_USER_ID=123,
        THREADS_APP_ID="a",
        THREADS_APP_SECRET="s",
        THREADS_USER_ID="me",
        THREADS_REDIRECT_URI="https://example.com/cb",
        PUBLIC_BASE_URL="https://example.com",
        MEDIA_SIGNING_SECRET="sec",
        NOUS_API_KEY="k",
        VISION_API_KEY="v",
        DB_PATH=str(tmp_path / "db.sqlite"),
        MEDIA_DIR=str(tmp_path),
    )
    await run_due_posts(posts, tokens, FakeThreads(), settings, notify)

    updated = posts.get_post(pid)
    assert updated["status"] == "PUBLISHED"
    assert updated["permalink"] == "https://threads.net/p1"
    assert not media.exists()
    assert len(sent) == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_scheduler.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `src/scheduler/jobs.py` and `src/main.py`**

Implementasikan `run_due_posts` (retry maks 3x, cleanup file media setelah sukses), `run_insights_sync`, `run_token_refresh`, dan `src/main.py` yang menggabungkan `uvicorn.Server` + `APScheduler` + `aiogram.Dispatcher.start_polling`.

- [ ] **Step 4: Run test to verify it passes & commit**

Run: `.venv/bin/pytest tests/test_scheduler.py -v`
Expected: PASS

```bash
git add src/scheduler/ src/main.py tests/test_scheduler.py
git commit -m "feat: add apscheduler jobs and combined asyncio entrypoint"
```

---

### Task 9: `agents.md` per Folder, VPS Deployment Docs, & Full Test Verification

**Files:**
- Create: `src/bot/agents.md`, `src/db/agents.md`, `src/extractors/agents.md`, `src/ai/agents.md`, `src/pipeline/agents.md`, `src/media_server/agents.md`, `src/threads/agents.md`, `src/scheduler/agents.md`
- Create: `deploy/threads-autoposter.service`, `README.md`
- Modify: `docs/STATUS.md`, `docs/arsitektur/arsitektur.json` (`run_commands`)

- [ ] **Step 1: Tulis `agents.md` ringkas (maks ±80 baris) di setiap folder modul `src/*`**
- [ ] **Step 2: Tulis `deploy/threads-autoposter.service` (systemd) dan `README.md` (cara install, `.env`, OAuth awal, menjalankan di VPS)**
- [ ] **Step 3: Update `docs/STATUS.md` dan `run_commands` di `docs/arsitektur/arsitektur.json`**
- [ ] **Step 4: Jalankan seluruh test suite**

Run: `.venv/bin/pytest -v`
Expected: ALL TESTS PASS (exit code 0)

- [ ] **Step 5: Commit**

```bash
git add src/*/agents.md deploy/ README.md docs/
git commit -m "docs: add module agents.md, systemd unit, and deployment readme"
```

---

## Self-Review
1. **Spec coverage:** `FR-001` (Task 7), `FR-002` (Task 1, 7), `FR-003` (Task 2), `FR-004` (Task 2, 3), `FR-005` (Task 1, 5, 6, 8), `FR-006` (Task 3), `FR-007` (Task 7), `FR-008` (Task 4, 5, 8), `FR-009` (Task 5, 8). Semua NFR dan `agents.md` per folder tercakup.
2. **Placeholder scan:** Tidak ada `TODO`, `TBD`, atau pseudocode kosong.
3. **Type consistency:** Nama class dan method (`PostRepository`, `InsightsRepository`, `TokenRepository`, `VisionAnalyzer`, `NousCopywriter`, `ThreadsClient`, `ContentPipeline`, `run_due_posts`) konsisten antar task.
