from docx import Document
import httpx
import pytest

from src.extractors.document import extract_document_urls
from src.extractors.gdrive import (
    GoogleDriveDownloadError,
    _detect_media_type,
    download_gdrive_media,
    find_first_gdrive_url,
    parse_gdrive_file_id,
    parse_gdrive_folder_id,
)


def test_heic_magic_bytes_detected_as_heic_not_mp4():
    heic_header = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00"
    media_type, ext = _detect_media_type("application/octet-stream", "", heic_header)
    assert media_type == "HEIC"
    assert ext == ".heic"


def test_parse_gdrive_file_id_formats():
    assert parse_gdrive_file_id("https://drive.google.com/file/d/1AbCdEfGhIjK/view?usp=sharing") == "1AbCdEfGhIjK"
    assert parse_gdrive_file_id("https://drive.google.com/open?id=XYZ_123") == "XYZ_123"
    assert parse_gdrive_file_id("https://drive.google.com/uc?export=download&id=FILE99") == "FILE99"
    assert parse_gdrive_file_id("https://example.com/file.jpg") is None
    assert (
        parse_gdrive_folder_id("https://drive.google.com/drive/folders/1n257iSXZ7cdM2QyFuDePJAmVBlXGEEzU?usp=sharing")
        == "1n257iSXZ7cdM2QyFuDePJAmVBlXGEEzU"
    )

    urls = ["https://example.com", "https://drive.google.com/drive/folders/1n257iSXZ7cdM2QyFuDePJAmVBlXGEEzU"]
    assert find_first_gdrive_url(urls) == "https://drive.google.com/drive/folders/1n257iSXZ7cdM2QyFuDePJAmVBlXGEEzU"


@pytest.mark.asyncio
async def test_download_gdrive_folder_picks_media(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/drive/folders/FOLD1" in url:
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text='<div data-id="FOLD1"></div><div data-id="FILE_IN_FOLDER_12345"></div>',
            )
        if "id=FILE_IN_FOLDER_12345" in url:
            return httpx.Response(
                200,
                headers={"content-type": "image/png"},
                content=b"\x89PNG\r\n\x1a\nfake",
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    path, media_type = await download_gdrive_media(
        "https://drive.google.com/drive/folders/FOLD1?usp=sharing",
        str(tmp_path),
        http_client=client,
    )
    assert media_type == "IMAGE"
    assert path.endswith(".png")


def test_extract_document_urls_from_docx(tmp_path):
    doc_path = tmp_path / "panduan.docx"
    doc = Document()
    doc.add_paragraph("Panduan posting:")
    doc.add_paragraph("Foto: https://drive.google.com/file/d/1AbCdEf/view?usp=sharing.")
    doc.save(str(doc_path))

    urls = extract_document_urls(str(doc_path))
    assert urls == ["https://drive.google.com/file/d/1AbCdEf/view?usp=sharing"]


@pytest.mark.asyncio
async def test_download_gdrive_media_image_and_html_rejection(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if "id=IMG1" in str(request.url):
            return httpx.Response(
                200,
                headers={"content-type": "image/jpeg", "content-disposition": 'attachment; filename="pic.jpg"'},
                content=b"\xff\xd8\xff\xe0fakejpeg",
            )
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<html>Sign in</html>")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    path, media_type = await download_gdrive_media(
        "https://drive.google.com/file/d/IMG1/view",
        str(tmp_path),
        http_client=client,
    )
    assert media_type == "IMAGE"
    assert path.endswith(".jpg")

    with pytest.raises(GoogleDriveDownloadError):
        await download_gdrive_media(
            "https://drive.google.com/file/d/PRIV1/view",
            str(tmp_path),
            http_client=client,
        )
