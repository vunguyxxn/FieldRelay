# Architecture Decision Records (ADR) — FieldRelay

## ADR-001: Chuẩn Hóa Python 3.11/3.12 + Virtual Environment (`.venv`)
- **Trạng thái:** Accepted (2026-12-02)
- **Bối cảnh:** Máy Windows hiện có Python 3.11.3, 3.12 và 3.14.6. Một số thư viện native wheel (`flet`, `opencv-python`, `cryptography`, `bcrypt`) cần ổn định tuyệt đối trên cả Windows 10/11 và macOS (Intel + Apple Silicon).
- **Quyết định:** Bắt buộc dùng `.venv` với Python **3.11 hoặc 3.12** (khuyến nghị `py -3.12` hoặc `python` 3.11.3), cấm dùng Python 3.14 cho `.venv` dự án. Pin version range rõ ràng trong `requirements.txt`.

## ADR-002: Fixed 30-Byte Binary Header + 1200-Byte Max Payload cho Priority RUDP
- **Trạng thái:** Accepted (2026-12-02)
- **Bối cảnh:** UDP dễ bị IP fragmentation nếu gói vượt MTU mạng (~1400–1500B), làm tăng mạnh xác suất mất gói toàn phần.
- **Quyết định:** Thiết kế Binary Header cố định **30 bytes** (`!2sBBBBIIIHHII`) kèm `CRC32` phủ toàn bộ header+payload, `MAX_PAYLOAD_SIZE = 1200 bytes` (tổng UDP payload tối đa `1230 bytes`, IP packet tối đa `1258 bytes`). Dùng `timestamp_ms` để đo RTT chính xác và `FLAG_RETRANSMIT` để áp dụng Karn's Algorithm.

## ADR-003: Selective Repeat ARQ + Cumulative/Selective ACK + Fast NACK + AIMD
- **Trạng thái:** Accepted (2026-12-02)
- **Bối cảnh:** Go-Back-N lãng phí băng thông nghiêm trọng khi packet loss 20–25% và reorder 30%.
- **Quyết định:** Dùng **Selective Repeat ARQ** với Out-of-Order Reassembly Buffer, Cumulative ACK + Selective ACK bitmap, NACK chủ động cho Fast Retransmit, Dynamic RTO theo Jacobson/Karels (`min=80ms`, `max=3000ms`), và Adaptive Window Control (AIMD) giảm cửa sổ khi loss tăng.

## ADR-004: Kiến Trúc MySQL Server-Only + Docker Compose (Ưu Tiên) / XAMPP (Dự Phòng)
- **Trạng thái:** Accepted (2026-12-02)
- **Bối cảnh:** Demo trên lớp gồm 2 máy Windows ↔ macOS; Client không được yêu cầu cài MySQL. Hiện máy phát triển có sẵn Docker 29.6.2 và XAMPP MySQL nhưng chưa chạy dịch vụ MySQL.
- **Quyết định:** Chỉ Server kết nối MySQL qua `SQLAlchemy 2.0` + `PyMySQL` (`pool_pre_ping=True`). Cung cấp `docker-compose.yml` (MySQL 8.0) để triển khai đồng nhất trên cả Windows và macOS, đồng thời viết `schema.sql` chuẩn SQL tương thích với cả MySQL 8.0 và MariaDB/XAMPP.

## ADR-005: Lựa Chọn Thư Viện Cross-Platform Sạch (Windows & macOS)
- **Trạng thái:** Accepted (2026-12-02)
- **Quyết định:**
  - GUI: `flet`
  - DB: `SQLAlchemy>=2.0,<3.0`, `PyMySQL>=1.1,<2.0`, `cryptography` (hỗ trợ cả `caching_sha2_password` của MySQL 8.0 lẫn AES-256-GCM)
  - Password Hash: `bcrypt`
  - Image/Thumbnail: `Pillow`
  - Webcam: `opencv-python` (fallback graceful nếu thiếu camera/quyền)
  - PDF Report: `reportlab` (thuần Python, cài sạch không cần Cairo/WeasyPrint native libs trên Windows/macOS)
  - Env config: `python-dotenv`
  - Testing: `pytest`
