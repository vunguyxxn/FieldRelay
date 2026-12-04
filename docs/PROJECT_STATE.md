# PROJECT_STATE — FieldRelay

**Cập nhật lần cuối:** 2026-12-04 (TASK-012 đang triển khai sau demo và audit thực tế)

## 1. Trạng Thái Tổng Quan

- **Current Phase:** `ALL 8 PHASES + POST-RELEASE UPGRADES COMPLETED`
- **Active Task:** `TASK-012 — IN_PROGRESS`; TASK-001 → TASK-011 giữ phán quyết lịch sử.
- **Overall Progress:** Core demo đã chạy thật trên Windows loopback; chưa chứng minh Windows ↔ macOS hai máy trong phiên này. Đang sửa refresh biểu mẫu, picker và Pause/Resume.
- **Test Suite Status:** Baseline 2026-12-04: `44 passed, 1 deselected` (test bind-server bỏ qua vì app đang giữ 9900-9902). Đây không phải chứng nhận toàn bộ native UI hoặc bảo mật.
- **Security:** [Audit 2026-12-04](SECURITY_REVIEW_2026-12-04.md) xác nhận receiver nhận file chưa auth trên loopback cô lập; control password/key plaintext và authorization/session cần nâng cấp riêng. Chưa production-ready.

## 2. Tóm Tắt Toàn Bộ Thành Quả Đã Nghiệm Thu

| Mốc | Nội Dung | Trạng Thái |
| --- | --- | --- |
| Phase 01 (`TASK-001`) | MySQL 7 bảng 3NF + SQLAlchemy 2.0 + 5 Repos + bcrypt | `PASS` (`6 passed`) |
| Phase 02 (`TASK-002`, `TASK-003`) | Priority RUDP 30B Header Pure UDP `SOCK_DGRAM` + Auto-Resume | `PASS` (`16 passed`) |
| Phase 03 (`TASK-004`) | Network Chaos Simulator + Reliability Benchmark Matrix (5/5 SHA-256 100%) | `PASS` (`5 passed`) |
| Phase 04 (`TASK-005B`) | Backend Services (LAN Discovery, Auth, Fast Thumbnail, Two-Way Dispatch, Idempotent UDP) | `PASS` (`3 passed`) |
| Phase 05 (`TASK-006`) | Command Center UI (Server — Flet 1.1.4, 5 tabs + Network Lab) | `PASS` (`3 passed`) |
| Phase 06 (`TASK-007`) | Field Station UI (Client — Flet 1.1.4, 4 tabs, Client No-MySQL) | `PASS` (`2 passed`) |
| Phase 07 (`TASK-008`) | ReportLab PDF + UTF-8-SIG CSV Export + Path Traversal Hardening | `PASS` (`2 passed`) |
| Phase 08 (`TASK-009`) | Cross-OS Preflight Check + Windows/macOS README + 5-Min Demo Script | `PASS` (`2 passed`) |
| Upgrade 1 (`TASK-010`) | Tối ưu tốc độ >3x (`6,277–7,187 KB/s` cho 25MB), File 2GB+, Video Thumbnail P0, Open/Play | `PASS` (`3 passed`) |
| Upgrade 2 (`TASK-011`) | Shared `RUDPSender`, Mission Subdirs, Smart `zlib` Compression, Live Telemetry Chart, Pick Folder, Dispatch File (Server→Client) | `PASS` (`3 passed`) |
