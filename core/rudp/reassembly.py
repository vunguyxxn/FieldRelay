"""Out-of-order chunk reassembly buffer with random-access .part and atomic .meta checkpoints."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
from enum import Enum
from pathlib import Path
from typing import BinaryIO, Optional


class ChunkInsertResult(str, Enum):
    """Outcome of inserting a received chunk into ReassemblyBuffer."""

    ACCEPTED_IN_ORDER = "ACCEPTED_IN_ORDER"
    ACCEPTED_OUT_OF_ORDER = "ACCEPTED_OUT_OF_ORDER"
    DUPLICATE = "DUPLICATE"
    OUT_OF_RANGE = "OUT_OF_RANGE"


class ReassemblyBuffer:
    """Writes out-of-order RUDP chunks to disk (.part) and tracks progress in .meta."""

    def __init__(
        self,
        transfer_uid: str,
        total_chunks: int,
        file_size: int,
        chunk_size: int,
        sha256_expected: str,
        checkpoint_dir: Path,
        *,
        _bitmap: Optional[bytearray] = None,
        _out_of_order_count: int = 0,
    ) -> None:
        self.transfer_uid = transfer_uid
        self.total_chunks = total_chunks
        self.file_size = file_size
        self.chunk_size = chunk_size
        self.sha256_expected = sha256_expected.lower()
        self.checkpoint_dir = Path(checkpoint_dir)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

        self.part_path: Path = self.checkpoint_dir / f"{self.transfer_uid}.part"
        self.meta_path: Path = self.checkpoint_dir / f"{self.transfer_uid}.meta"

        bitmap_len = (self.total_chunks + 7) // 8
        if _bitmap is not None:
            if len(_bitmap) != bitmap_len:
                raise ValueError("Checkpoint bitmap length does not match total_chunks.")
            self._bitmap = _bitmap
        else:
            self._bitmap = bytearray(bitmap_len)

        if not self.part_path.exists():
            with open(self.part_path, "wb"):
                pass

        self._file: Optional[BinaryIO] = open(self.part_path, "r+b")
        self.out_of_order_count: int = _out_of_order_count
        self.received_count: int = sum(
            1 for seq in range(self.total_chunks) if self._has_chunk(seq)
        )
        self.expected_seq: int = 0
        self._advance_expected_seq()

    def _has_chunk(self, seq_num: int) -> bool:
        return bool(self._bitmap[seq_num // 8] & (1 << (seq_num % 8)))

    def _mark_chunk(self, seq_num: int) -> None:
        self._bitmap[seq_num // 8] |= 1 << (seq_num % 8)

    def _advance_expected_seq(self) -> None:
        while self.expected_seq < self.total_chunks and self._has_chunk(self.expected_seq):
            self.expected_seq += 1

    def _ensure_open(self) -> BinaryIO:
        if self._file is None or self._file.closed:
            self._file = open(self.part_path, "r+b")
        return self._file

    def receive_chunk(self, seq_num: int, data: bytes) -> ChunkInsertResult:
        """Write a chunk at its byte offset and update cumulative/out-of-order state."""
        if seq_num < 0 or seq_num >= self.total_chunks:
            return ChunkInsertResult.OUT_OF_RANGE

        if self._has_chunk(seq_num):
            return ChunkInsertResult.DUPLICATE

        fh = self._ensure_open()
        fh.seek(seq_num * self.chunk_size)
        fh.write(data)

        self._mark_chunk(seq_num)
        self.received_count += 1

        if seq_num == self.expected_seq:
            self._advance_expected_seq()
            return ChunkInsertResult.ACCEPTED_IN_ORDER

        self.out_of_order_count += 1
        return ChunkInsertResult.ACCEPTED_OUT_OF_ORDER

    def get_missing_seqs(self, max_count: int = 64) -> list[int]:
        """Return up to max_count missing sequence numbers starting from expected_seq."""
        missing: list[int] = []
        for seq in range(self.expected_seq, self.total_chunks):
            if not self._has_chunk(seq):
                missing.append(seq)
                if len(missing) >= max_count:
                    break
        return missing

    def get_sack_seqs(self, max_count: int = 256) -> list[int]:
        """Return received sequence numbers strictly above expected_seq for SACK."""
        sacked: list[int] = []
        for seq in range(self.expected_seq + 1, self.total_chunks):
            if self._has_chunk(seq):
                sacked.append(seq)
                if len(sacked) >= max_count:
                    break
        return sacked

    @property
    def is_complete(self) -> bool:
        """Return True when all chunks have been received."""
        return self.received_count == self.total_chunks

    def save_checkpoint(self) -> None:
        """Flush .part to disk and atomically write .meta checkpoint."""
        if self._file is not None and not self._file.closed:
            self._file.flush()

        payload = {
            "transfer_uid": self.transfer_uid,
            "total_chunks": self.total_chunks,
            "file_size": self.file_size,
            "chunk_size": self.chunk_size,
            "sha256_expected": self.sha256_expected,
            "out_of_order_count": self.out_of_order_count,
            "bitmap_b64": base64.b64encode(bytes(self._bitmap)).decode("ascii"),
        }
        tmp_path = self.meta_path.with_suffix(".meta.tmp")
        tmp_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp_path, self.meta_path)

    @classmethod
    def load_checkpoint(cls, checkpoint_dir: Path, transfer_uid: str) -> "ReassemblyBuffer":
        """Restore a ReassemblyBuffer from existing .part and .meta files."""
        cp_dir = Path(checkpoint_dir)
        meta_path = cp_dir / f"{transfer_uid}.meta"
        part_path = cp_dir / f"{transfer_uid}.part"
        if not meta_path.exists():
            raise FileNotFoundError(f"Checkpoint metadata not found: {meta_path}")
        if not part_path.exists():
            raise FileNotFoundError(f"Checkpoint part file not found: {part_path}")

        data = json.loads(meta_path.read_text(encoding="utf-8"))
        bitmap = bytearray(base64.b64decode(data["bitmap_b64"].encode("ascii")))
        return cls(
            transfer_uid=data["transfer_uid"],
            total_chunks=int(data["total_chunks"]),
            file_size=int(data["file_size"]),
            chunk_size=int(data["chunk_size"]),
            sha256_expected=data["sha256_expected"],
            checkpoint_dir=cp_dir,
            _bitmap=bitmap,
            _out_of_order_count=int(data.get("out_of_order_count", 0)),
        )

    def finalize(self, output_path: Path) -> tuple[bool, str]:
        """Verify completeness and SHA-256, then atomically move .part to output_path."""
        if not self.is_complete:
            return False, ""

        if self._file is not None and not self._file.closed:
            self._file.flush()
            self._file.truncate(self.file_size)
            self._file.close()
            self._file = None

        digest = hashlib.sha256()
        with open(self.part_path, "rb") as fh:
            while True:
                block = fh.read(65536)
                if not block:
                    break
                digest.update(block)
        actual_sha256 = digest.hexdigest().lower()

        if actual_sha256 != self.sha256_expected:
            return False, actual_sha256

        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(self.part_path, dest)
        except OSError:
            shutil.move(str(self.part_path), str(dest))
        self.meta_path.unlink(missing_ok=True)
        return True, actual_sha256

    def close(self) -> None:
        """Close the underlying .part file handle safely."""
        if self._file is not None and not self._file.closed:
            self._file.flush()
            self._file.close()
            self._file = None

    def __enter__(self) -> "ReassemblyBuffer":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
