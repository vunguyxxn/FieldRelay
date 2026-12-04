# KNOWN_ISSUES — FieldRelay

| ID | Mức Độ | Phạm Vi | Mô Tả | Hướng Xử Lý | Trạng Thái |
| --- | --- | --- | --- | --- | --- |
| `ISS-001` | Medium | Environment | Máy Windows có nhiều phiên bản Python (3.11.3, 3.12, 3.14.6), trong đó `py` mặc định trỏ vào `3.14.6`. | Đã giải quyết bằng `.venv` dùng Python `3.12.10`. | `RESOLVED` |
| `ISS-002` | Low | Database | Docker Desktop daemon chưa chạy trên máy phát triển nên hiện đang chạy `10.4.32-MariaDB` (XAMPP) trên port `3306`. | Giữ nguyên cho dev; cần kiểm chứng lại `docker-compose.yml` (`mysql:8.0`) khi bật Docker hoặc trên macOS ở Phase 08. | `MITIGATED` |
| `ISS-003` | Low | VCS | Workspace `d:\FieldRelay` chưa khởi tạo Git repository (`.git` chưa tồn tại). | Đã có `.gitignore`; người dùng tự khởi tạo git khi cần. | `OPEN` |
| `ISS-004` | Low | Tests | `test_full_crud_across_seven_tables` chưa xóa dòng `audit_logs` test trong `finally` (vì FK `ON DELETE SET NULL`). | Đã dọn sạch trong `TASK-008`. | `RESOLVED` |
| `ISS-005` | High | Server UI | Polling 1.5s dựng lại Missions detail và ô nhập; khó nhập chat/path/note, có thẻ trùng do refresh đồng thời. | TASK-012: stable controls/drafts, conditional atomic refresh. | `IN_PROGRESS` |
| `ISS-006` | Medium | Native UI | Pick Files không mở trên Flet 1.1.4; code dùng FilePicker API cũ. | TASK-012: async API đúng và native validation. | `IN_PROGRESS` |
| `ISS-007` | High | Resume/UI | Persistent sender same-UID/context và trạng thái per-file cần regression; UI Resume cập nhật chậm, subdir không truyền lại đầy đủ. | TASK-012: giữ context và cancellation/completion riêng file. | `IN_PROGRESS` |
| `ISS-008` | High | Security | Control UDP truyền credential/token/file-key dưới dạng JSON rõ; file receiver chưa admission theo authenticated session. Audit loopback cô lập nhận file khi session_count=0. | Xem SECURITY_REVIEW_2026-12-04.md; cần secure authenticated UDP control/admission/owner checks riêng. | `OPEN` |
| `ISS-009` | High | Receiver hardening | Baseline SYN required types/UID checkpoint path, size/bitmap và decompress chưa validation/bounds đầy đủ. | Giao vá nhỏ tương thích trong TASK-012, cần review/test UDP thật. | `IN_PROGRESS` |
| `ISS-010` | Medium | Cross-OS | Chưa chạy native UI/macOS và Windows↔macOS hai máy trong phiên này; XAMPP hiện là MariaDB, không phải MySQL8. | Kiểm chứng máy thật trước nghiệm thu cross-OS/MySQL8. | `OPEN` |
