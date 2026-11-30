"""Video keyframe extraction using ffmpeg."""

from pathlib import Path
import subprocess


class VideoExtractionError(Exception):
    """Raised when video keyframe extraction fails."""


def extract_video_keyframes(video_path: str, output_dir: str, count: int = 3) -> list[str]:
    """Extract up to `count` JPEG keyframes (`frame_%03d.jpg`) into `output_dir`."""
    src = Path(video_path)
    if not src.is_file():
        raise VideoExtractionError(f"Video file not found: '{video_path}'")

    if count <= 0:
        raise VideoExtractionError("count must be a positive integer")

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    output_pattern = str(out / "frame_%03d.jpg")

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src),
        "-vf",
        "select=eq(pict_type\\,I)",
        "-vsync",
        "vfr",
        "-frames:v",
        str(count),
        output_pattern,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise VideoExtractionError(f"Failed to execute ffmpeg: {exc}") from exc

    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        raise VideoExtractionError(f"ffmpeg failed with code {result.returncode}: {stderr}")

    frames = sorted(str(p) for p in out.glob("frame_*.jpg"))[:count]
    if not frames:
        raise VideoExtractionError(f"No keyframes extracted from '{video_path}'")

    return frames
