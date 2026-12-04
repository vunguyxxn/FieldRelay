"""Phase 09/Post-release tests: 25MB high-speed UDP transfer, Lazy Feeder, and Video P0."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

from config.settings import settings
from core.rudp.constants import MAX_WINDOW_SIZE, Priority
from core.rudp.transport import RUDPReceiver, RUDPSender
from core.security.crypto import sha256_file
from services.media import MAX_THUMBNAIL_BYTES, generate_video_thumbnail, is_video_file


def test_settings_multi_gb_defaults() -> None:
    """Verify 2GB+ file limit and long transfer/stall timeout defaults."""
    assert settings.max_file_size_mb == 2048
    assert settings.transfer_timeout_sec == 3600
    assert settings.transfer_stall_timeout_sec == 90


def test_video_detection_and_thumbnail_generation(tmp_path: Path) -> None:
    """Verify is_video_file(), generate_video_thumbnail() < 40KB, and graceful fallback."""
    for ext in (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"):
        assert is_video_file(Path(f"clip{ext}")) is True
    assert is_video_file(Path("photo.jpg")) is False
    assert is_video_file(Path("archive.bin")) is False

    # Create a real short AVI video using OpenCV MJPG codec (cross-OS built-in)
    vid_path = tmp_path / "incident_clip.avi"
    writer = cv2.VideoWriter(
        str(vid_path),
        cv2.VideoWriter_fourcc(*"MJPG"),
        10.0,
        (640, 480),
    )
    assert writer.isOpened()
    for i in range(5):
        frame = np.full((480, 640, 3), (40 + i * 20, 120, 220), dtype=np.uint8)
        writer.write(frame)
    writer.release()

    thumb_dir = tmp_path / "thumbs"
    thumb = generate_video_thumbnail(vid_path, thumb_dir)
    assert thumb is not None and thumb.is_file()
    assert thumb.suffix.lower() == ".jpg"
    assert thumb.stat().st_size <= MAX_THUMBNAIL_BYTES

    # Missing/corrupted video must return None gracefully
    assert generate_video_thumbnail(tmp_path / "missing.mp4", thumb_dir) is None
    bad_vid = tmp_path / "corrupt.mp4"
    bad_vid.write_bytes(b"not-a-real-video")
    assert generate_video_thumbnail(bad_vid, thumb_dir) is None


def test_25mb_high_speed_transfer_and_lazy_feeder(tmp_path: Path) -> None:
    """Transfer 25MB over real UDP localhost >= 6,000 KB/s with O(1) Lazy Chunk Feeder."""
    size_bytes = 25 * 1024 * 1024
    src_file = tmp_path / "src" / "large_25mb.bin"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_bytes(os.urandom(size_bytes))
    expected_sha = sha256_file(src_file)
    total_chunks = (size_bytes + 1199) // 1200  # 21,846 chunks

    max_sched_len = 0

    with RUDPReceiver(
        "127.0.0.1",
        0,
        output_dir=tmp_path / "out",
        checkpoint_dir=tmp_path / "cp",
    ) as receiver:
        with RUDPSender("127.0.0.1", receiver.port) as sender:

            def _track_progress(uid: str, done: int, total: int, spd: float) -> None:
                nonlocal max_sched_len
                cur = len(sender._scheduler)
                if cur > max_sched_len:
                    max_sched_len = cur

            metrics = sender.send_file(
                src_file,
                priority=Priority.NORMAL,
                on_progress=_track_progress,
                timeout=120.0,
            )

    print(
        f"\n[25MB BENCHMARK] speed={metrics.avg_speed_kbps:.2f} KB/s, "
        f"elapsed={metrics.elapsed_sec:.2f}s, rtt={metrics.avg_rtt_ms:.2f}ms, "
        f"retx={metrics.packets_retransmitted}, max_scheduler_len={max_sched_len}/{total_chunks}"
    )

    assert metrics.verified is True
    assert metrics.result == "COMPLETED"
    assert metrics.sha256_actual == expected_sha
    assert metrics.avg_speed_kbps >= 6000.0
    assert max_sched_len <= MAX_WINDOW_SIZE * 2
    assert (tmp_path / "out" / "large_25mb.bin").read_bytes() == src_file.read_bytes()
