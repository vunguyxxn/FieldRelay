# BENCHMARK — FieldRelay Priority RUDP

> **Nguồn dữ liệu:** Đo thật bằng `.venv\Scripts\python.exe scripts/benchmark_rudp.py` trên Windows (`Python 3.12.10`, Pure UDP `socket.SOCK_DGRAM` `127.0.0.1` + `ChaosSocket` user-space) ngày `2026-12-02` (`TASK-004` — đã nghiệm thu `PASS`).

## Ma Trận Kiểm Thử Độ Tin Cậy (Reliability Matrix — Verified Real Results)

| Kịch Bản | Kích Thước File | Loss / Reorder / Jitter / Corrupt | SHA-256 Match | Packets Sent | Retransmitted | Out-of-Order | Corrupted | Avg RTT (ms) | Avg Speed (KB/s) | Elapsed (s) | Kết Quả |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1. Mạng sạch | 5 MB | 0% / 0% / 0ms / 0% | **100%** | 4,370 | 0 | 0 | 0 | 4.49 | 2,061.19 | 2.48s | `PASS` |
| 2. Mạng yếu nhẹ | 5 MB | 10% / 15% / 30ms / 0% | **100%** | 11,725 | 7,355 | 3,872 | 0 | 17.90 | 527.67 | 9.70s | `PASS` |
| 3. Mạng cực xấu | 5 MB | 25% / 30% / 80ms / 5% | **100%** | 14,449 | 10,079 | 3,929 | 561 | 21.07 | 453.22 | 11.30s | `PASS` |
| 4. Kill & Auto-Resume (`resumed=3929/8739`) | 10 MB | 10% / 15% / 30ms / 0% | **100%** | 13,416 | 8,606 | 7,363 | 0 | 18.54 | 1,083.25 | 9.45s | `PASS` |
| 5a. Priority Preemption P0 `CRITICAL` (xong tại `3.48s`) | 2 MB | 10% / 15% / 30ms / 0% | **100%** | 4,336 | 2,588 | 1,617 | 0 | 19.58 | 936.44 | 2.19s | `PASS` |
| 5b. Priority Preemption P2 `NORMAL` (xong tại `76.26s`) | 20 MB | 10% / 15% / 30ms / 0% | **100%** | 49,837 | 32,360 | 13,716 | 0 | 23.08 | 269.03 | 76.12s | `PASS` |
| 6. Cross-OS Live (Win ↔ Mac) | 20 MB | Real Wi-Fi/Hotspot + Chaos | *Pending Phase 08* | - | - | - | - | - | - | - | `PENDING` |

## Ghi Nhận Kỹ Thuật
- **File Integrity:** 100% file ở cả 5 kịch bản khớp SHA-256 tuyệt đối.
- **Bit Corruption Detection:** Ở kịch bản cực xấu (5% corrupt), `561` gói hỏng bit bị CRC32 phát hiện và loại bỏ hoàn toàn, không làm hỏng bất kỳ byte nào của file đích.
- **Priority Preemption:** File `CRITICAL` (2MB) chèn vào sau khi file `NORMAL` (20MB) đã chạy đã vượt lên và hoàn tất tại mốc `3.48s` (trước `NORMAL` hoàn tất tại `76.26s`), không hủy hay làm lỗi file `NORMAL`.
- **Auto-Resume:** Khôi phục `3,929 / 8,739` chunks (~45%) từ checkpoint `.part` + `.meta` và hoàn tất khớp SHA-256 100%.

## Nâng Cấp Hiệu Năng Sau Tối Ưu (`TASK-010` — Verified Real Results)

| Kịch Bản | Kích Thước File | Loss / Reorder / Jitter / Corrupt | SHA-256 Match | Avg Speed (KB/s) | Elapsed (s) | Ghi Chú |
| --- | --- | --- | --- | --- | --- | --- |
| High-Speed Localhost (`TASK-010`) | 25 MB | 0% / 0% / 0ms / 0% | **100%** | **6,277 – 7,187 KB/s** | **3.56s – 4.08s** | Nhanh gấp **3.0x–3.5x** so với `2,061 KB/s` trước nâng cấp; Lazy Feeder `max_scheduler_len=1792/21846` |
