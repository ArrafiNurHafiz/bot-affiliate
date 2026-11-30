"""Google Drive public media link parser and downloader."""

from pathlib import Path
import random
import re
import subprocess
from uuid import uuid4

import httpx

_GDRIVE_PATTERNS = (
    re.compile(r"https?://drive\.google\.com/file/d/([a-zA-Z0-9_-]+)"),
    re.compile(r"https?://drive\.google\.com/open\?[^#\s]*\bid=([a-zA-Z0-9_-]+)"),
    re.compile(r"https?://drive\.google\.com/uc\?[^#\s]*\bid=([a-zA-Z0-9_-]+)"),
    re.compile(r"https?://drive\.usercontent\.google\.com/download\?[^#\s]*\bid=([a-zA-Z0-9_-]+)"),
)
_GDRIVE_FOLDER_RE = re.compile(r"https?://drive\.google\.com/drive/(?:u/\d+/)?folders/([a-zA-Z0-9_-]+)")
_FOLDER_ITEM_ID_RE = re.compile(r'data-id="([a-zA-Z0-9_-]{15,})"')
_CONFIRM_LINK_RE = re.compile(r'action="([^"]*usercontent\.google\.com/download[^"]*)"')
_CONFIRM_INPUT_RE = re.compile(r'name="confirm"\s+value="([^"]+)"')
_UUID_INPUT_RE = re.compile(r'name="uuid"\s+value="([^"]+)"')


class GoogleDriveDownloadError(Exception):
    """Raised when a Google Drive link cannot be downloaded as an image or video."""


def parse_gdrive_file_id(url: str) -> str | None:
    """Extract the Google Drive file ID from common share/download URLs."""
    for pattern in _GDRIVE_PATTERNS:
        match = pattern.search(url.strip())
        if match:
            return match.group(1)
    return None


def parse_gdrive_folder_id(url: str) -> str | None:
    """Extract the Google Drive folder ID from a folder share URL."""
    match = _GDRIVE_FOLDER_RE.search(url.strip())
    return match.group(1) if match else None


def find_first_gdrive_url(urls: list[str]) -> str | None:
    """Return the first URL in `urls` that contains a Google Drive file or folder ID."""
    for url in urls:
        if parse_gdrive_file_id(url) or parse_gdrive_folder_id(url):
            return url
    return None


async def list_gdrive_folder_file_ids(
    folder_id: str,
    client: httpx.AsyncClient,
) -> list[str]:
    """Fetch a public Google Drive folder page and return unique item IDs inside it."""
    resp = await client.get(
        f"https://drive.google.com/drive/folders/{folder_id}",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    resp.raise_for_status()
    seen: set[str] = set()
    ids: list[str] = []
    for item_id in _FOLDER_ITEM_ID_RE.findall(resp.text):
        if item_id != folder_id and item_id not in seen:
            seen.add(item_id)
            ids.append(item_id)
    return ids


_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}


def _is_heif_data(content_type: str, content_disposition: str, data: bytes) -> bool:
    """Return True if headers or ISO-BMFF ftyp brand indicate a HEIC/HEIF image."""
    ct = content_type.split(";")[0].strip().lower()
    cd = content_disposition.lower()
    if ct in ("image/heic", "image/heif") or ".heic" in cd or ".heif" in cd:
        return True
    return len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12].lower() in _HEIF_BRANDS


def _detect_media_type(content_type: str, content_disposition: str, data: bytes) -> tuple[str, str]:
    """Determine (media_type, extension) from HTTP headers and file magic bytes."""
    ct = content_type.split(";")[0].strip().lower()
    cd = content_disposition.lower()

    if _is_heif_data(ct, cd, data):
        return "HEIC", ".heic"

    if ct.startswith("image/"):
        if "png" in ct:
            return "IMAGE", ".png"
        if "webp" in ct:
            return "IMAGE", ".webp"
        return "IMAGE", ".jpg"

    if ct.startswith("video/"):
        if "quicktime" in ct or ".mov" in cd:
            return "VIDEO", ".mov"
        return "VIDEO", ".mp4"

    # Fallback to magic bytes when Drive returns application/octet-stream
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "IMAGE", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "IMAGE", ".jpg"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        if ".mov" in cd:
            return "VIDEO", ".mov"
        return "VIDEO", ".mp4"

    if ".png" in cd:
        return "IMAGE", ".png"
    if ".jpg" in cd or ".jpeg" in cd:
        return "IMAGE", ".jpg"
    if ".mp4" in cd:
        return "VIDEO", ".mp4"
    if ".mov" in cd:
        return "VIDEO", ".mov"

    raise GoogleDriveDownloadError(
        "Google Drive file is not a supported public image or video "
        "(ensure sharing is set to 'Anyone with the link')."
    )


def _convert_heic_to_jpg(heic_path: Path, jpg_path: Path) -> None:
    """Convert a HEIC/HEIF image to JPEG using `pillow-heif` (with `heif-convert` fallback)."""
    try:
        import pillow_heif
        from PIL import Image

        pillow_heif.register_heif_opener()
        with Image.open(heic_path) as img:
            rgb = img.convert("RGB")
            rgb.thumbnail((1920, 1920))
            rgb.save(jpg_path, "JPEG", quality=90)
        heic_path.unlink(missing_ok=True)
        return
    except ImportError:
        pass
    except Exception as exc:
        raise GoogleDriveDownloadError(f"Failed to convert HEIC image: {exc}") from exc

    try:
        result = subprocess.run(
            ["heif-convert", str(heic_path), str(jpg_path)],
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise GoogleDriveDownloadError("HEIC image found but pillow-heif/heif-convert is missing.") from exc
    if result.returncode != 0 or not jpg_path.is_file():
        raise GoogleDriveDownloadError(f"Failed to convert HEIC image: {result.stderr.strip()}")
    heic_path.unlink(missing_ok=True)


async def _download_file_by_id(
    file_id: str,
    output_dir: str,
    client: httpx.AsyncClient,
) -> tuple[str, str]:
    """Download a single Google Drive file ID into `output_dir`."""
    download_url = f"https://drive.google.com/uc?export=download&id={file_id}"
    resp = await client.get(download_url)
    resp.raise_for_status()

    content_type = resp.headers.get("content-type", "")
    if "text/html" in content_type.lower():
        html = resp.text
        confirm_match = _CONFIRM_INPUT_RE.search(html)
        action_match = _CONFIRM_LINK_RE.search(html)
        if confirm_match and action_match:
            params = {"id": file_id, "export": "download", "confirm": confirm_match.group(1)}
            uuid_match = _UUID_INPUT_RE.search(html)
            if uuid_match:
                params["uuid"] = uuid_match.group(1)
            resp = await client.get(action_match.group(1).replace("&amp;", "&"), params=params)
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "")

    if "text/html" in content_type.lower():
        raise GoogleDriveDownloadError(
            "Google Drive returned an HTML page instead of media. "
            "Make sure the link is shared as 'Anyone with the link'."
        )

    media_type, ext = _detect_media_type(
        content_type,
        resp.headers.get("content-disposition", ""),
        resp.content,
    )
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    stem = uuid4().hex
    dest = out_path / f"{stem}{ext}"
    dest.write_bytes(resp.content)
    if media_type == "HEIC":
        jpg_dest = out_path / f"{stem}.jpg"
        _convert_heic_to_jpg(dest, jpg_dest)
        return str(jpg_dest), "IMAGE"
    return str(dest), media_type


async def download_gdrive_media_batch(
    url: str,
    output_dir: str,
    count: int = 1,
    http_client: httpx.AsyncClient | None = None,
    exclude_file_ids: set[str] | None = None,
    downloaded_ids_out: list[str] | None = None,
) -> list[tuple[str, str]]:
    """Download up to `count` distinct image/video files from a Google Drive file or folder URL."""
    target_count = max(1, count)
    file_id = parse_gdrive_file_id(url)
    folder_id = parse_gdrive_folder_id(url) if not file_id else None
    if not file_id and not folder_id:
        raise GoogleDriveDownloadError("Invalid Google Drive URL.")

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(follow_redirects=True, timeout=60.0)

    try:
        if file_id:
            item = await _download_file_by_id(file_id, output_dir, client)
            if downloaded_ids_out is not None:
                downloaded_ids_out.append(file_id)
            return [item]

        assert folder_id is not None
        candidate_ids = await list_gdrive_folder_file_ids(folder_id, client)
        if not candidate_ids:
            raise GoogleDriveDownloadError(
                "No downloadable files found in the Google Drive folder "
                "(ensure the folder is shared as 'Anyone with the link')."
            )

        excluded = exclude_file_ids or set()
        unused = [cid for cid in candidate_ids if cid not in excluded]
        used = [cid for cid in candidate_ids if cid in excluded]
        random.shuffle(unused)
        random.shuffle(used)
        ordered_ids = unused + used

        results: list[tuple[str, str]] = []
        last_error: Exception | None = None
        for cid in ordered_ids:
            if len(results) >= target_count:
                break
            try:
                results.append(await _download_file_by_id(cid, output_dir, client))
                if downloaded_ids_out is not None:
                    downloaded_ids_out.append(cid)
            except (GoogleDriveDownloadError, httpx.HTTPError) as exc:
                last_error = exc
                continue

        if not results:
            raise GoogleDriveDownloadError(
                f"Could not download any supported image/video from the folder ({last_error})."
            )
        return results
    except httpx.HTTPError as exc:
        raise GoogleDriveDownloadError(f"Failed to download from Google Drive: {exc}") from exc
    finally:
        if owns_client:
            await client.aclose()


async def download_gdrive_media(
    url: str,
    output_dir: str,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[str, str]:
    """Download a single image or video from a public Google Drive file or folder URL."""
    items = await download_gdrive_media_batch(url, output_dir, count=1, http_client=http_client)
    return items[0]
