"""Tests for document and video extractors."""

from pathlib import Path
from types import SimpleNamespace
import subprocess

import docx
import pypdf
import pytest

from src.extractors.document import DocumentExtractionError, extract_document_text
from src.extractors.video import VideoExtractionError, extract_video_keyframes


def test_extract_docx_success(tmp_path: Path) -> None:
    doc_path = tmp_path / "sample.docx"
    document = docx.Document()
    document.add_paragraph("First paragraph of content.")
    document.add_paragraph("Second paragraph of content.")
    document.save(str(doc_path))

    text = extract_document_text(str(doc_path))
    assert "First paragraph of content." in text
    assert "Second paragraph of content." in text


def test_extract_docx_truncates_to_max_chars(tmp_path: Path) -> None:
    doc_path = tmp_path / "long.docx"
    document = docx.Document()
    document.add_paragraph("A" * 200)
    document.save(str(doc_path))

    text = extract_document_text(str(doc_path), max_chars=50)
    assert len(text) <= 50
    assert text == "A" * 50


def test_extract_pdf_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%fake\n")

    class FakePage:
        def __init__(self, content: str) -> None:
            self._content = content

        def extract_text(self) -> str:
            return self._content

    class FakeReader:
        def __init__(self, path: str) -> None:
            self.is_encrypted = False
            self.pages = [FakePage("Page one text."), FakePage("Page two text.")]

    monkeypatch.setattr(pypdf, "PdfReader", FakeReader)

    text = extract_document_text(str(pdf_path))
    assert "Page one text." in text
    assert "Page two text." in text


def test_extract_pdf_encrypted_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf_path = tmp_path / "encrypted.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%fake\n")

    class EncryptedReader:
        def __init__(self, path: str) -> None:
            self.is_encrypted = True
            self.pages = []

    monkeypatch.setattr(pypdf, "PdfReader", EncryptedReader)

    with pytest.raises(DocumentExtractionError):
        extract_document_text(str(pdf_path))


def test_extract_document_missing_file_raises(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.docx"
    with pytest.raises(DocumentExtractionError):
        extract_document_text(str(missing))


def test_extract_document_unsupported_extension_raises(tmp_path: Path) -> None:
    txt_path = tmp_path / "notes.txt"
    txt_path.write_text("hello", encoding="utf-8")

    with pytest.raises(DocumentExtractionError):
        extract_document_text(str(txt_path))


def test_extract_document_empty_text_raises(tmp_path: Path) -> None:
    doc_path = tmp_path / "empty.docx"
    document = docx.Document()
    document.add_paragraph("   ")
    document.save(str(doc_path))

    with pytest.raises(DocumentExtractionError):
        extract_document_text(str(doc_path))


def test_extract_video_keyframes_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video_path = tmp_path / "clip.mp4"
    video_path.write_bytes(b"fake-video-bytes")
    out_dir = tmp_path / "frames"

    recorded_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> SimpleNamespace:
        recorded_cmds.append(cmd)
        out_dir.mkdir(parents=True, exist_ok=True)
        for i in range(1, 4):
            (out_dir / f"frame_{i:03d}.jpg").write_bytes(b"jpeg")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    frames = extract_video_keyframes(str(video_path), str(out_dir), count=3)
    assert len(frames) == 3
    assert [Path(p).name for p in frames] == ["frame_001.jpg", "frame_002.jpg", "frame_003.jpg"]
    assert recorded_cmds and recorded_cmds[0][0] == "ffmpeg"


def test_extract_video_keyframes_missing_video_raises(tmp_path: Path) -> None:
    with pytest.raises(VideoExtractionError):
        extract_video_keyframes(str(tmp_path / "missing.mp4"), str(tmp_path / "out"))


def test_extract_video_keyframes_ffmpeg_failure_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video_path = tmp_path / "clip.mp4"
    video_path.write_bytes(b"fake-video-bytes")

    def fake_run(cmd: list[str], **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=1, stdout="", stderr="ffmpeg error")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(VideoExtractionError):
        extract_video_keyframes(str(video_path), str(tmp_path / "out"))


def test_extract_video_keyframes_zero_frames_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video_path = tmp_path / "clip.mp4"
    video_path.write_bytes(b"fake-video-bytes")

    def fake_run(cmd: list[str], **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(VideoExtractionError):
        extract_video_keyframes(str(video_path), str(tmp_path / "out"))
