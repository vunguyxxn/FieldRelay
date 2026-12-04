# AGENTS.md — FieldRelay Dual-Agent Collaboration Protocol

Dự án **FieldRelay** vận hành theo mô hình **2 AI Agents phối hợp độc lập** trên cùng workspace `d:\FieldRelay`:

## 1. Phân Vai

| Vai trò | Trách nhiệm chính | Quyền ghi file |
| --- | --- | --- |
| **CHAT A — Architect & Reviewer** | Nghiên cứu, kiểm toán, thiết kế giao thức RUDP & DB MySQL, lập roadmap, giao task chi tiết, review độc lập, nghiệm thu (`PASS`/`FAIL`). | Chỉ `AGENTS.md` và các tài liệu quản lý trong `docs/` (trừ `docs/TASK_REPORT.md`). **KHÔNG** sửa mã nguồn ứng dụng, **KHÔNG** tự `git commit`/`git push`. |
| **CHAT B — Implementation Engineer** | Cài đặt môi trường/dependency, viết mã nguồn (`core/`, `database/`, `services/`, `ui/`, `scripts/`), viết & chạy test/benchmark thật, sửa lỗi theo review. | Toàn bộ mã nguồn ứng dụng, migration/SQL, test, config và `docs/TASK_REPORT.md`. **KHÔNG** tự sửa `docs/ACTIVE_TASK.md`, `docs/REVIEW_REPORT.md`, `docs/ROADMAP.md`, `docs/ARCHITECTURE.md` trừ khi được Chat A chỉ định. |

## 2. Hệ Thống Tài Liệu Điều Phối (`docs/`)

- `docs/PROJECT_STATE.md` — Trạng thái thực tế toàn dự án (Chat A cập nhật).
- `docs/ROADMAP.md` — Lộ trình 8 Phase và tiêu chí cổng qua phase (Chat A sở hữu).
- `docs/ARCHITECTURE.md` — Đặc tả kiến trúc hệ thống, Binary Header RUDP, ERD 7 bảng MySQL (Chat A sở hữu).
- `docs/ACTIVE_TASK.md` — Nhiệm vụ hiện tại giao cho Chat B (Chat A ghi).
- `docs/TASK_REPORT.md` — Báo cáo thực thi, lệnh đã chạy và bằng chứng test của Chat B (Chat B ghi).
- `docs/REVIEW_REPORT.md` — Đánh giá độc lập và phán quyết `PASS`/`PARTIAL`/`FAIL`/`BLOCKED` (Chat A ghi).
- `docs/BENCHMARK.md` — Kết quả đo thực tế ma trận mạng yếu (chỉ ghi số liệu đo thật kèm log).
- `docs/DECISIONS.md` — Architecture Decision Records (ADR).
- `docs/KNOWN_ISSUES.md` — Lỗi, rủi ro môi trường và giới hạn hiện hữu.
- `docs/HANDOFF.md` — Tóm tắt ngắn gọn để tiếp nối khi đổi phiên chat.

## 3. Quy Trình Thực Thi Một Task

1. **Chat A** ghi đầy đủ đặc tả task mới vào `docs/ACTIVE_TASK.md` (status: `TODO`) và xuất prompt giao việc.
2. **Chat B** đọc `docs/ACTIVE_TASK.md` và `docs/ARCHITECTURE.md`, triển khai đúng phạm vi, chạy kiểm thử thật, rồi ghi đầy đủ kết quả vào `docs/TASK_REPORT.md`.
3. **Chat A** kiểm toán độc lập (diff, code quality, chạy lại lệnh kiểm tra không sửa code), ghi phán quyết vào `docs/REVIEW_REPORT.md`, cập nhật `docs/PROJECT_STATE.md`.
4. Nếu `PASS` → mở task tiếp theo. Nếu `FAIL`/`PARTIAL` → tạo task sửa lỗi hoặc yêu cầu hoàn thiện đúng hạng mục thiếu.

## 4. Nguyên Tắc Bất Biến (Non-Negotiable Rules)

1. **Pure UDP Transport:** Luồng truyền file và điều phối chính bắt buộc dùng `socket.SOCK_DGRAM` (UDP thuần). Nghiêm cấm dùng TCP/HTTP/WebSocket/FTP ngầm cho luồng truyền file.
2. **Server-Only MySQL:** Chỉ Command Center Server kết nối trực tiếp MySQL. Field Station Client giao tiếp hoàn toàn qua Priority RUDP.
3. **Cross-OS Compatibility:** Một bộ mã nguồn Python 3.11/3.12 chạy sạch trên cả **Windows 10/11** và **macOS (Intel & Apple Silicon)**. Dùng `pathlib.Path`, sanitize tên file giữa 2 OS.
4. **No Fake Results:** Không mock dữ liệu truyền UDP, không bịa benchmark, không đánh dấu `PASS` khi chưa có bằng chứng chạy thật.
5. **Core Before UI:** Hoàn thiện và kiểm thử vượt qua ngưỡng của MySQL (Phase 01) và Priority RUDP Core + Chaos Simulator (Phase 02–03) trước khi dựng giao diện Flet.
