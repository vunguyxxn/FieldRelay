# ROADMAP — FieldRelay

Lộ trình phát triển **FieldRelay** gồm **8 Phase**, tuân thủ nguyên tắc **Nền tảng & Lõi RUDP trước — Giao diện Flet sau — Kiểm thử thực chiến Windows ↔ macOS cuối cùng**.

| Phase | Tên Giai Đoạn | Mục Tiêu Cốt Lõi | Tiêu Chí Qua Cổng (Exit Gate) | Trạng Thái |
| --- | --- | --- | --- | --- |
| **Phase 01** | Architecture, Workspace & MySQL Foundation | Dựng cấu trúc module, môi trường `.venv` (Python 3.11/3.12), `schema.sql` 7 bảng 3NF, `seed.sql`, SQLAlchemy 2.0 models + repositories, test kết nối MySQL thật. | `pytest` kiểm tra schema + CRUD 7 bảng + FK + password hash PASS trên MySQL thật. | `DONE` |
| **Phase 02** | Priority RUDP Core Engine | Binary Framing (30-byte header + CRC32), Selective Repeat ARQ, Out-of-order Reassembly Buffer, Dynamic RTO (Jacobson/Karels + Karn), Fast Retransmit NACK, Priority Scheduler, SHA-256 End-to-End, Auto-Resume Checkpoint (`.part` + `.meta`). | Unit & integration test truyền file thật qua UDP localhost PASS 100% SHA-256; Priority 0 vượt trước Priority 2; Resume tiếp tục đúng phần thiếu. | `DONE` |
| **Phase 03** | Network Chaos Simulator & Protocol Stress Testing | Tầng bọc Chaos Simulator (Loss 0–50%, Reorder 0–50%, Latency/Jitter 0–500ms, Bit Corrupt 0–20%), Adaptive Window Control (AIMD), ma trận stress test & benchmark. | Vượt qua toàn bộ Reliability Matrix (5MB–50MB) với 100% SHA-256 khớp, log số liệu thật ghi vào `docs/BENCHMARK.md`. | `DONE` |
| **Phase 04** | Server & Client Backend Services | Multi-client UDP Server, Station Auth, LAN UDP Broadcast Discovery + Manual IP fallback, Fast Thumbnail First (Priority 0), AES-256-GCM encryption, Two-way Dispatch, đồng bộ đầy đủ với MySQL. | Multi-client gửi đồng thời Mission Package thật về Server, toàn bộ 7 bảng MySQL ghi nhận nhất quán, decrypt & verify SHA-256 PASS. | `DONE` |
| **Phase 05** | Command Center UI (Server — Flet) | Dark Command Center UI: Live Dashboard, Mission Queue & Review, Media Preview (Fast Thumbnail → Full), Incident Map, Two-Way Dispatch Chat, Station Manager, Network Lab (sliders Chaos Simulator). | UI chạy mượt 60fps, không treo khi nhận file ≥50MB, hiển thị realtime metrics từ Server & MySQL. | `DONE` |
| **Phase 06** | Field Station UI (Client — Flet) | Màn hình Connect/Auth (Auto-Discovery + Manual IP), Mission Composer (Files/Folder + Live Webcam Capture + Metadata + Priority), Live Transfer Queue & Progress, nhận Dispatch/File từ Server. | Client gửi trọn vẹn Mission Package (gồm ảnh Webcam & file lớn), nhận chỉ đạo 2 chiều mà không cài MySQL cục bộ. | `DONE` |
| **Phase 07** | Reporting, Polish & Security Hardening | Xuất báo cáo PDF (ReportLab) & CSV từ MySQL, Audit Logs viewer, xử lý edge cases (mất mạng, mất MySQL, lỗi camera, tên file đặc biệt), tinh chỉnh UI/UX. | Xuất PDF/CSV chứa đủ metadata, ảnh, SHA-256, RUDP metrics; kiểm toán bảo mật & error handling PASS. | `DONE` |
| **Phase 08** | Cross-OS Validation (Windows ↔ macOS) & Demo Prep | Kiểm thử thực chiến Windows 10/11 ↔ macOS (Hotspot/LAN), hướng dẫn firewall/UDP port, đóng gói tài liệu cài đặt & kịch bản demo 5 phút trên lớp. | Truyền file thật 2 máy Windows ↔ MacBook dưới Chaos Simulator 25% loss + 30% reorder + kill/resume PASS 100%. | `DONE` |

## Thứ Tự Task Dự Kiến Trong Phase 01

- **`TASK-001` (Active):** Khởi tạo cấu trúc thư mục chuẩn, môi trường `.venv` + `requirements.txt`, `docker-compose.yml` (MySQL 8.0), `database/schema.sql`, `database/seed.sql`, cấu hình DB & SQLAlchemy 2.0 models + repository cơ bản + bộ test xác minh MySQL thật.
- **`TASK-002` (Planned — đầu Phase 02):** Triển khai `core/rudp/packet.py` (30-byte Binary Header + CRC32 + unit tests) và `core/rudp/integrity.py` (SHA-256 streaming + chunking).
