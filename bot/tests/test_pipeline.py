"""Tests for the content processing pipeline."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import docx
import pytest

from src.ai.copywriter import CopywriterDraft
from src.db.repositories import InsightsRepository, PostRepository
from src.db.schema import init_db
from src.pipeline.service import ContentPipeline, wib_str_to_utc_iso


@pytest.fixture
def db_conn(tmp_path: Path) -> sqlite3.Connection:
    """Create a temporary SQLite database with schema initialized."""
    conn = init_db(str(tmp_path / "pipeline_test.db"))
    yield conn
    conn.close()


def _create_sample_docx(path: Path, text: str) -> str:
    """Create a minimal DOCX file with the given paragraph text."""
    document = docx.Document()
    document.add_paragraph(text)
    document.save(str(path))
    return str(path)


def test_wib_str_to_utc_iso_valid() -> None:
    """Convert WIB (UTC+7) timestamp string to UTC ISO-8601."""
    utc_iso = wib_str_to_utc_iso("2026-11-28 19:30")
    parsed = datetime.fromisoformat(utc_iso)
    assert parsed == datetime(2026, 11, 28, 12, 30, tzinfo=timezone.utc)


def test_wib_str_to_utc_iso_invalid_raises() -> None:
    """Invalid timestamp strings should raise ValueError."""
    with pytest.raises(ValueError):
        wib_str_to_utc_iso("28-11-2026 19:30")


@pytest.mark.asyncio
async def test_process_submission_image(
    db_conn: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    """Process an IMAGE submission end-to-end and persist PENDING_APPROVAL."""
    doc_file = _create_sample_docx(tmp_path / "brief.docx", "Launch announcement for v2.")
    image_file = tmp_path / "photo.jpg"
    image_file.write_bytes(b"fake-jpeg-bytes")

    post_repo = PostRepository(db_conn)
    insights_repo = InsightsRepository(db_conn)

    vision = AsyncMock()
    vision.describe_media = AsyncMock(return_value="A bright product launch banner.")

    copywriter = AsyncMock()
    copywriter.generate_draft = AsyncMock(
        return_value=CopywriterDraft(
            caption="v2 is finally here. Built for speed.",
            recommended_time_wib="2026-11-28 20:00",
            reason="Evening WIB peak engagement.",
            hook_angle="Direct announcement hook",
        )
    )

    pipeline = ContentPipeline(
        post_repo=post_repo,
        insights_repo=insights_repo,
        vision_analyzer=vision,
        copywriter=copywriter,
        frames_temp_dir=str(tmp_path / "frames"),
    )

    result = await pipeline.process_submission(
        chat_id=101,
        doc_path=doc_file,
        doc_filename="brief.docx",
        media_path=str(image_file),
        media_type="IMAGE",
    )

    vision.describe_media.assert_awaited_once_with([str(image_file)])
    copywriter.generate_draft.assert_awaited_once()

    assert result["caption"] == "v2 is finally here. Built for speed."
    assert result["recommended_time_wib"] == "2026-11-28 20:00"
    assert result["reason"] == "Evening WIB peak engagement."
    assert result["hook_angle"] == "Direct announcement hook"
    assert datetime.fromisoformat(result["scheduled_at_utc"]) == datetime(
        2026, 11, 28, 13, 0, tzinfo=timezone.utc
    )

    saved = post_repo.get_post(result["post_id"])
    assert saved is not None
    assert saved["status"] == "PENDING_APPROVAL"
    assert saved["doc_summary"] == "Launch announcement for v2."
    assert saved["media_description"] == "A bright product launch banner."
    assert saved["caption"] == result["caption"]


@pytest.mark.asyncio
async def test_process_submission_video_cleans_up_frames_only(
    db_conn: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Process a VIDEO submission, extract keyframes, and remove temp frames but keep video."""
    doc_file = _create_sample_docx(tmp_path / "video_brief.docx", "Demo walkthrough script.")
    video_file = tmp_path / "demo.mp4"
    video_file.write_bytes(b"fake-mp4-bytes")
    frames_root = tmp_path / "frames"

    extracted_paths: list[Path] = []

    def fake_extract_keyframes(video_path: str, output_dir: str, count: int = 3) -> list[str]:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for idx in range(1, count + 1):
            frame = out_dir / f"frame_{idx:03d}.jpg"
            frame.write_bytes(b"frame")
            extracted_paths.append(frame)
            paths.append(str(frame))
        return paths

    monkeypatch.setattr(
        "src.pipeline.service.extract_video_keyframes",
        fake_extract_keyframes,
    )

    post_repo = PostRepository(db_conn)
    insights_repo = InsightsRepository(db_conn)

    vision = AsyncMock()
    vision.describe_media = AsyncMock(return_value="Three demo frames showing dashboard UI.")

    copywriter = AsyncMock()
    copywriter.generate_draft = AsyncMock(
        return_value=CopywriterDraft(
            caption="Watch how fast this workflow runs.",
            recommended_time_wib="invalid-time-format",
            reason="Fallback schedule test.",
            hook_angle="Demo curiosity hook",
        )
    )

    pipeline = ContentPipeline(
        post_repo=post_repo,
        insights_repo=insights_repo,
        vision_analyzer=vision,
        copywriter=copywriter,
        frames_temp_dir=str(frames_root),
    )

    before_utc = datetime.now(timezone.utc)
    result = await pipeline.process_submission(
        chat_id=202,
        doc_path=doc_file,
        doc_filename="video_brief.docx",
        media_path=str(video_file),
        media_type="VIDEO",
    )
    after_utc = datetime.now(timezone.utc)

    vision.describe_media.assert_awaited_once()
    called_frames = vision.describe_media.call_args.args[0]
    assert len(called_frames) == 3

    # Temp keyframes must be cleaned up, original video must remain intact.
    assert video_file.exists()
    for frame_path in extracted_paths:
        assert not frame_path.exists()

    # Invalid recommended_time_wib should fall back to ~1 hour from now in UTC.
    scheduled = datetime.fromisoformat(result["scheduled_at_utc"])
    assert before_utc + timedelta(minutes=59) <= scheduled <= after_utc + timedelta(minutes=61)


@pytest.mark.asyncio
async def test_regenerate_draft_reuses_cached_extraction_and_vision(
    db_conn: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    """regenerate_draft must NOT call vision_analyzer.describe_media again."""
    doc_file = _create_sample_docx(tmp_path / "regen.docx", "Feature deep dive.")
    image_file = tmp_path / "cover.png"
    image_file.write_bytes(b"fake-png-bytes")

    post_repo = PostRepository(db_conn)
    insights_repo = InsightsRepository(db_conn)

    vision = AsyncMock()
    vision.describe_media = AsyncMock(return_value="Minimalist dark UI screenshot.")

    copywriter = AsyncMock()
    copywriter.generate_draft = AsyncMock(
        side_effect=[
            CopywriterDraft(
                caption="First caption draft.",
                recommended_time_wib="2026-11-28 18:00",
                reason="Initial reason.",
                hook_angle="First angle",
            ),
            CopywriterDraft(
                caption="Second sharper caption draft.",
                recommended_time_wib="2026-11-28 21:00",
                reason="Prime evening slot.",
                hook_angle="Contrarian angle",
            ),
        ]
    )

    pipeline = ContentPipeline(
        post_repo=post_repo,
        insights_repo=insights_repo,
        vision_analyzer=vision,
        copywriter=copywriter,
        frames_temp_dir=str(tmp_path / "frames"),
    )

    initial = await pipeline.process_submission(
        chat_id=303,
        doc_path=doc_file,
        doc_filename="regen.docx",
        media_path=str(image_file),
        media_type="IMAGE",
    )

    regenerated = await pipeline.regenerate_draft(initial["post_id"])

    assert vision.describe_media.await_count == 1
    assert copywriter.generate_draft.await_count == 2
    assert regenerated["post_id"] == initial["post_id"]
    assert regenerated["caption"] == "Second sharper caption draft."
    assert regenerated["recommended_time_wib"] == "2026-11-28 21:00"
    assert regenerated["reason"] == "Prime evening slot."
    assert regenerated["hook_angle"] == "Contrarian angle"

    saved = post_repo.get_post(initial["post_id"])
    assert saved is not None
    assert saved["caption"] == "Second sharper caption draft."
    assert saved["status"] == "PENDING_APPROVAL"


@pytest.mark.asyncio
async def test_process_batch_submission_passes_avoid_lists(
    db_conn: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    """Batch submission generates distinct drafts and forwards previously used times/angles."""
    doc_file = _create_sample_docx(tmp_path / "batch.docx", "Campaign brief.")
    img1 = tmp_path / "img1.jpg"
    img2 = tmp_path / "img2.jpg"
    img1.write_bytes(b"1")
    img2.write_bytes(b"2")

    vision = AsyncMock()
    vision.describe_media = AsyncMock(side_effect=["Visual 1", "Visual 2"])

    seen_avoid_times: list[list[str]] = []
    calls = 0

    async def fake_generate(doc_text, visual_desc, insights_summary, now_wib, avoid_times_wib=None, avoid_angles=None):
        nonlocal calls
        calls += 1
        seen_avoid_times.append(list(avoid_times_wib or []))
        return CopywriterDraft(
            caption=f"Post #{calls}",
            recommended_time_wib=f"2026-11-28 {18 + calls}:00",
            reason="Unique slot",
            hook_angle=f"Angle #{calls}",
        )

    copywriter = AsyncMock()
    copywriter.generate_draft = AsyncMock(side_effect=fake_generate)

    pipeline = ContentPipeline(
        post_repo=PostRepository(db_conn),
        insights_repo=InsightsRepository(db_conn),
        vision_analyzer=vision,
        copywriter=copywriter,
        frames_temp_dir=str(tmp_path / "frames"),
    )

    drafts = await pipeline.process_batch_submission(
        chat_id=1,
        doc_path=doc_file,
        doc_filename="batch.docx",
        media_items=[(str(img1), "IMAGE"), (str(img2), "IMAGE")],
        count=2,
    )
    assert len(drafts) == 2
    assert drafts[0]["recommended_time_wib"] != drafts[1]["recommended_time_wib"]
    assert seen_avoid_times[1] == ["2026-11-28 19:00"]
