"""Media utilities: Fast Thumbnail First (Pillow) and Cross-OS Webcam Capture (OpenCV)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import cv2
from PIL import Image, ImageOps, UnidentifiedImageError

from config.settings import sanitize_filename

IMAGE_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp"})
VIDEO_EXTENSIONS: frozenset[str] = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"})
MAX_THUMBNAIL_BYTES: int = 40 * 1024  # 40 KB target for Fast Thumbnail First (P0)


def is_image_file(path: Path) -> bool:
    """Return True if path has a supported image file extension."""
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


def is_video_file(path: Path) -> bool:
    """Return True if path has a supported video file extension."""
    return Path(path).suffix.lower() in VIDEO_EXTENSIONS


def generate_thumbnail(
    src_path: Path,
    out_dir: Path,
    max_size: tuple[int, int] = (320, 320),
    quality: int = 75,
) -> Optional[Path]:
    """Generate a compact JPEG thumbnail (< 40KB) preserving aspect ratio."""
    src = Path(src_path)
    if not is_image_file(src) or not src.is_file():
        return None

    dest_dir = Path(out_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    thumb_name = f"{sanitize_filename(src.stem)}_thumb.jpg"
    thumb_path = dest_dir / thumb_name

    try:
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGB")
            elif img.mode != "RGB":
                img = img.convert("RGB")

            img.thumbnail(max_size, Image.Resampling.LANCZOS)

            for q in (quality, 60, 45, 30):
                img.save(thumb_path, format="JPEG", quality=q, optimize=True)
                if thumb_path.stat().st_size <= MAX_THUMBNAIL_BYTES:
                    break
        return thumb_path
    except (UnidentifiedImageError, OSError, ValueError):
        return None


def generate_video_thumbnail(
    src_path: Path,
    out_dir: Path,
    max_size: tuple[int, int] = (320, 320),
    quality: int = 75,
) -> Optional[Path]:
    """Extract a representative video frame and save a compact JPEG thumbnail (< 40KB)."""
    src = Path(src_path)
    if not is_video_file(src) or not src.is_file():
        return None

    dest_dir = Path(out_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    thumb_name = f"{sanitize_filename(src.stem)}_vthumb.jpg"
    thumb_path = dest_dir / thumb_name

    cap = None
    try:
        cap = cv2.VideoCapture(str(src))
        if cap is None or not cap.isOpened():
            return None

        ret, frame = cap.read()
        if not ret or frame is None:
            return None

        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb_frame)
        pil_img.thumbnail(max_size, Image.Resampling.LANCZOS)

        for q in (quality, 60, 45, 30):
            pil_img.save(thumb_path, format="JPEG", quality=q, optimize=True)
            if thumb_path.stat().st_size <= MAX_THUMBNAIL_BYTES:
                break
        return thumb_path
    except Exception:
        return None
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass


def capture_webcam_photo(
    output_path: Path,
    camera_index: int = 0,
) -> tuple[bool, str]:
    """Capture a single frame from a local webcam with graceful cross-OS fallback."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    cap = None
    try:
        cap = cv2.VideoCapture(camera_index)
        if cap is None or not cap.isOpened():
            return False, f"Webcam index {camera_index} is unavailable or permission was denied."

        ret, frame = cap.read()
        if not ret or frame is None:
            return False, f"Failed to capture a frame from webcam index {camera_index}."

        ok = cv2.imwrite(str(out), frame)
        if not ok:
            return False, f"Failed to write captured photo to {out}."
        return True, str(out)
    except Exception as exc:
        return False, f"Webcam capture error: {exc}"
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
