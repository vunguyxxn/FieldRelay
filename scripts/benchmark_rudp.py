"""Real-world UDP + ChaosSocket Reliability Matrix benchmark for FieldRelay Priority RUDP."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.chaos.simulator import ChaosConfig, ChaosSocket, ChaosStats  # noqa: E402
from core.rudp.constants import Priority  # noqa: E402
from core.rudp.transport import RUDPReceiver, RUDPSender, TransferMetrics  # noqa: E402


def _make_random_file(path: Path, size_bytes: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(size_bytes))
    return path


def _run_single_scenario(
    tmp_dir: Path,
    name: str,
    size_bytes: int,
    cfg: ChaosConfig,
) -> tuple[str, TransferMetrics]:
    src = _make_random_file(tmp_dir / f"{name}.bin", size_bytes)
    stats = ChaosStats()
    out_dir = tmp_dir / f"out_{name}"
    cp_dir = tmp_dir / f"cp_{name}"

    with RUDPReceiver("127.0.0.1", 0, output_dir=out_dir, checkpoint_dir=cp_dir) as receiver:
        with RUDPSender(
            "127.0.0.1",
            receiver.port,
            socket_factory=lambda: ChaosSocket(config=cfg, stats=stats),
        ) as sender:
            metrics = sender.send_file(src, priority=Priority.NORMAL, timeout=300.0)
    return name, metrics


def run_benchmark() -> int:
    rows: list[str] = []
    all_ok = True

    with tempfile.TemporaryDirectory(prefix="fieldrelay_bench_") as td:
        tmp = Path(td)

        # 1. Clean network (5 MB)
        _, m1 = _run_single_scenario(
            tmp,
            "clean_5mb",
            5 * 1024 * 1024,
            ChaosConfig(enabled=False),
        )
        all_ok &= m1.verified
        rows.append(
            f"| 1. Mạng sạch | 5 MB | 0% / 0% / 0ms / 0% | {'100%' if m1.verified else 'FAIL'} | "
            f"{m1.packets_sent} | {m1.packets_retransmitted} | {m1.packets_out_of_order} | "
            f"{m1.packets_corrupted} | {m1.avg_rtt_ms:.2f} | {m1.avg_speed_kbps:.2f} | "
            f"{m1.elapsed_sec:.2f}s | `{m1.result}` |"
        )

        # 2. Mild weak network (5 MB)
        _, m2 = _run_single_scenario(
            tmp,
            "mild_5mb",
            5 * 1024 * 1024,
            ChaosConfig(enabled=True, loss_pct=10.0, reorder_pct=15.0, jitter_ms=30.0, seed=10),
        )
        all_ok &= m2.verified
        rows.append(
            f"| 2. Mạng yếu nhẹ | 5 MB | 10% / 15% / 30ms / 0% | {'100%' if m2.verified else 'FAIL'} | "
            f"{m2.packets_sent} | {m2.packets_retransmitted} | {m2.packets_out_of_order} | "
            f"{m2.packets_corrupted} | {m2.avg_rtt_ms:.2f} | {m2.avg_speed_kbps:.2f} | "
            f"{m2.elapsed_sec:.2f}s | `{m2.result}` |"
        )

        # 3. Extreme network (5 MB)
        _, m3 = _run_single_scenario(
            tmp,
            "extreme_5mb",
            5 * 1024 * 1024,
            ChaosConfig(
                enabled=True,
                loss_pct=25.0,
                reorder_pct=30.0,
                jitter_ms=80.0,
                corrupt_pct=5.0,
                seed=20,
            ),
        )
        all_ok &= m3.verified
        rows.append(
            f"| 3. Mạng cực xấu | 5 MB | 25% / 30% / 80ms / 5% | {'100%' if m3.verified else 'FAIL'} | "
            f"{m3.packets_sent} | {m3.packets_retransmitted} | {m3.packets_out_of_order} | "
            f"{m3.packets_corrupted} | {m3.avg_rtt_ms:.2f} | {m3.avg_speed_kbps:.2f} | "
            f"{m3.elapsed_sec:.2f}s | `{m3.result}` |"
        )

        # 4. Kill & Auto-Resume (~45%) on 10 MB under weak network
        res_size = 10 * 1024 * 1024
        res_src = _make_random_file(tmp / "resume_10mb.bin", res_size)
        total_chunks_10mb = (res_size + 1199) // 1200
        stop_chunks = int(total_chunks_10mb * 0.45)
        uid_res = str(uuid.uuid4())
        cfg4 = ChaosConfig(enabled=True, loss_pct=10.0, reorder_pct=15.0, jitter_ms=30.0, seed=30)
        stats4 = ChaosStats()
        out4, cp4 = tmp / "out_res", tmp / "cp_res"

        with RUDPReceiver(
            "127.0.0.1", 0, output_dir=out4, checkpoint_dir=cp4, checkpoint_interval_chunks=64
        ) as r4:
            p4 = r4.port
            with RUDPSender(
                "127.0.0.1", p4, socket_factory=lambda: ChaosSocket(config=cfg4, stats=stats4)
            ) as s4_1:
                m4_1 = s4_1.send_file(res_src, transfer_uid=uid_res, stop_after_chunks=stop_chunks)
                assert m4_1.result == "PAUSED"

        with RUDPReceiver(
            "127.0.0.1", p4, output_dir=out4, checkpoint_dir=cp4, checkpoint_interval_chunks=64
        ) as r4_2:
            with RUDPSender(
                "127.0.0.1", r4_2.port, socket_factory=lambda: ChaosSocket(config=cfg4, stats=stats4)
            ) as s4_2:
                m4 = s4_2.send_file(res_src, transfer_uid=uid_res, timeout=300.0)

        all_ok &= m4.verified and (m4.resumed_chunks > 0)
        rows.append(
            f"| 4. Kill & Auto-Resume (resumed={m4.resumed_chunks}/{total_chunks_10mb}) | 10 MB | "
            f"10% / 15% / 30ms / 0% | {'100%' if m4.verified else 'FAIL'} | "
            f"{m4.packets_sent} | {m4.packets_retransmitted} | {m4.packets_out_of_order} | "
            f"{m4.packets_corrupted} | {m4.avg_rtt_ms:.2f} | {m4.avg_speed_kbps:.2f} | "
            f"{m4.elapsed_sec:.2f}s | `{m4.result}` |"
        )

        # 5. Priority Preemption: 20 MB P2 NORMAL + 2 MB P0 CRITICAL injected at ~1.0s
        p2_src = _make_random_file(tmp / "p2_20mb.bin", 20 * 1024 * 1024)
        p0_src = _make_random_file(tmp / "p0_2mb.bin", 2 * 1024 * 1024)
        cfg5 = ChaosConfig(enabled=True, loss_pct=10.0, reorder_pct=15.0, jitter_ms=30.0, seed=40)
        stats5 = ChaosStats()
        out5, cp5 = tmp / "out_preempt", tmp / "cp_preempt"

        with RUDPReceiver("127.0.0.1", 0, output_dir=out5, checkpoint_dir=cp5) as r5:
            with RUDPSender(
                "127.0.0.1", r5.port, socket_factory=lambda: ChaosSocket(config=cfg5, stats=stats5)
            ) as s5:
                t_start = time.monotonic()
                uid_p2 = s5.submit_transfer(p2_src, priority=Priority.NORMAL)
                time.sleep(1.0)
                uid_p0 = s5.submit_transfer(p0_src, priority=Priority.CRITICAL)
                m_p0 = s5.wait_for_transfer(uid_p0, timeout=300.0)
                m_p2 = s5.wait_for_transfer(uid_p2, timeout=300.0)

        preempt_ok = (
            m_p0.verified
            and m_p2.verified
            and (m_p0.completed_at_monotonic < m_p2.completed_at_monotonic)
        )
        all_ok &= preempt_ok
        p0_done = m_p0.completed_at_monotonic - t_start
        p2_done = m_p2.completed_at_monotonic - t_start
        rows.append(
            f"| 5a. Preemption P0 CRITICAL (done@{p0_done:.2f}s) | 2 MB | 10% / 15% / 30ms / 0% | "
            f"{'100%' if m_p0.verified else 'FAIL'} | {m_p0.packets_sent} | "
            f"{m_p0.packets_retransmitted} | {m_p0.packets_out_of_order} | "
            f"{m_p0.packets_corrupted} | {m_p0.avg_rtt_ms:.2f} | {m_p0.avg_speed_kbps:.2f} | "
            f"{m_p0.elapsed_sec:.2f}s | `{m_p0.result}` |"
        )
        rows.append(
            f"| 5b. Preemption P2 NORMAL (done@{p2_done:.2f}s) | 20 MB | 10% / 15% / 30ms / 0% | "
            f"{'100%' if m_p2.verified else 'FAIL'} | {m_p2.packets_sent} | "
            f"{m_p2.packets_retransmitted} | {m_p2.packets_out_of_order} | "
            f"{m_p2.packets_corrupted} | {m_p2.avg_rtt_ms:.2f} | {m_p2.avg_speed_kbps:.2f} | "
            f"{m_p2.elapsed_sec:.2f}s | `{m_p2.result}` |"
        )

    print("\n## FieldRelay Priority RUDP — Real Benchmark Results\n")
    print(
        "| Kịch Bản | Kích Thước | Loss / Reorder / Jitter / Corrupt | SHA-256 Match | "
        "Packets Sent | Retransmitted | Out-of-Order | Corrupted | Avg RTT (ms) | "
        "Avg Speed (KB/s) | Elapsed (s) | Result |"
    )
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in rows:
        print(row)
    print(f"\nBENCHMARK_OVERALL_PASS={all_ok}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(run_benchmark())
