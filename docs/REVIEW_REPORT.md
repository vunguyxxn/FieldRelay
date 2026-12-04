# REVIEW REPORT — FieldRelay

## Review: `TASK-001` — Workspace, `.venv` & MySQL 7-Table Foundation

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 01 — Architecture, Workspace & MySQL Foundation`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kiểm Tra Phạm Vi & Tuân Thủ Quy Tắc
- Toàn bộ cấu trúc thư mục tách lớp (`config/`, `core/`, `database/`, `services/`, `ui/`, `scripts/`, `tests/`) được tạo đúng đặc tả `docs/ARCHITECTURE.md`.
- Không có code UI Flet hay code RUDP transport bị viết sớm; các file quản trị do Chat A sở hữu không bị chỉnh sửa.
- Toàn bộ đường dẫn dùng `pathlib.Path`; `sanitize_filename()` xử lý tốt ký tự cấm Windows/macOS và tên thiết bị cấm Windows (`CON`, `PRN`, `NUL`, ...).

### 2. Kiểm Tra Chất Lượng Code & Bảo Mật
- `database/schema.sql` & `database/models.py`: Ánh xạ 1-1 chính xác 7 bảng chuẩn 3NF, đủ PK, 8 FK (`ON DELETE RESTRICT`/`CASCADE`/`SET NULL`), `UNIQUE`, `INDEX`, `InnoDB`, `utf8mb4_unicode_ci`.
- `database/session.py`: Dùng `SQLAlchemy 2.0` + `PyMySQL` với `pool_pre_ping=True`, `pool_recycle=1800`, context manager `get_session()` có commit/rollback/close an toàn.
- `core/security/auth.py` & `database/seed.sql`: Dùng `bcrypt` (`$2b$12$...`), tuyệt đối không lưu mật khẩu plaintext.
- `docker-compose.yml`: Chuẩn `mysql:8.0` có healthcheck & volume để chạy đồng nhất trên Windows/macOS khi bật Docker.

### 3. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\python.exe --version` → `Python 3.12.10` (exit code `0`).
- Import 10 thư viện (`flet`, `sqlalchemy`, `pymysql`, `cryptography`, `bcrypt`, `PIL`, `cv2`, `reportlab`, `dotenv`, `pytest`) → `ALL_IMPORTS_OK` (exit code `0`).
- `.venv\Scripts\python.exe scripts/init_db.py` → thành công, idempotent (exit code `0`).
- `.venv\Scripts\pytest.exe tests/test_db_foundation.py -v` → **`6 passed in 4.92s`** (exit code `0`).
- Truy vấn trực tiếp MySQL/MariaDB (`10.4.32-MariaDB`): xác nhận đủ **7 bảng**, **8 khóa ngoại**, 3 tài khoản seed có `LEFT(password_hash, 4) = '$2b$'`.

### 4. Ghi Chú Nhỏ (Non-Blocking)
- Trong `tests/test_db_foundation.py::test_full_crud_across_seven_tables`, bản ghi `audit_logs` test chưa được xóa trong khối `finally` (vì FK dùng `ON DELETE SET NULL`). Không ảnh hưởng nghiệm thu, có thể bổ sung xóa `audit` ở lần cập nhật test sau.
- Môi trường hiện tại đang chạy XAMPP MariaDB `10.4.32` (do Docker Desktop daemon chưa bật); khi demo đa nền tảng ở Phase 08 cần test thêm với `docker-compose.yml` (`mysql:8.0`) trên macOS/Windows.

### 5. Quyết Định Tiếp Theo
- **Phase 01 Exit Gate:** **`PASSED`**.
- **Mở Phase 02 — Priority RUDP Core Engine** với nhiệm vụ **`TASK-002`**.

---

## Review: `TASK-002` — Priority RUDP Protocol Building Blocks & Security Primitives

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 02 — Priority RUDP Core Engine`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kiểm Tra Phạm Vi & Tách Lớp
- Đủ 7 module đúng cấu trúc `docs/ARCHITECTURE.md`: `core/rudp/{constants,packet,rtt,window,reassembly,scheduler}.py` và `core/security/crypto.py`, kèm `tests/test_rudp_core_units.py`.
- Xác minh độc lập import isolation: nạp toàn bộ 7 module không kéo theo `flet` hay `sqlalchemy` (`'flet' not in sys.modules and 'sqlalchemy' not in sys.modules`).
- Không có code UI Flet hay `transport.py` viết ngoài phạm vi; không chỉnh sửa file quản trị hay file MySQL Phase 01.

### 2. Kiểm Tra Chất Lượng Thuật Toán
- **Binary Framing (`packet.py`):** Khớp chính xác 30B (`!2sBBBBIIIHHII`), `MAX_PAYLOAD_SIZE = 1200`, kiểm tra CRC32 trước khi validate field nên bắt 100% lỗi single-bit flip bằng `PacketCorruptedError`.
- **Dynamic RTO (`rtt.py`):** Đúng công thức Jacobson/Karels (`alpha=1/8, beta=1/4`), clamp `[80ms, 3000ms]`, áp dụng Karn's Algorithm (`is_retransmit=True` bỏ qua mẫu), exponential backoff khi timeout.
- **Selective Repeat + AIMD (`window.py`):** Tách rõ cumulative ACK + SACK, NACK chỉ trả đúng gói thiếu đang `in_flight`, AIMD tăng `+1` / giảm `* 0.7`.
- **Out-of-Order & Checkpoint (`reassembly.py`):** Ghi random-access `.part` (không giữ payload trong RAM), `truncate(file_size)` trước khi băm SHA-256 streaming, ghi atomic `.meta.tmp` + `os.replace()` chống hỏng checkpoint khi kill tiến trình.
- **Priority Scheduler (`scheduler.py`):** Strict Priority P0–P3 kết hợp round-robin giữa các `transfer_id` cùng mức.
- **Security (`crypto.py`):** `sha256_file()` streaming 64KB, AES-256-GCM 12B random nonce + tag phát hiện 100% tamper.

### 3. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/ -v` → **`17 passed in 4.80s`** (11 test mới `TASK-002` + 6 test DB Phase 01, không regression, exit code `0`).
- Kiểm tra isolation & kích thước header → `ISOLATION_AND_HEADER_OK: 30 1230` (exit code `0`).

### 4. Quyết Định Tiếp Theo
- Mở **`TASK-003`** (nửa sau Phase 02): Triển khai `core/rudp/transport.py` (Pure UDP `SOCK_DGRAM` Sender/Receiver State Machine) và integration test truyền file thật qua UDP localhost (`tests/test_rudp_transfer.py`).

---

## Review: `TASK-003` — Pure UDP Priority RUDP Transport Engine

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 02 — Priority RUDP Core Engine`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kiểm Tra Phạm Vi & Pure UDP
- `core/rudp/transport.py` sử dụng **100% `socket.SOCK_DGRAM`** (đã xác minh không có `SOCK_STREAM` hay TCP/HTTP), hỗ trợ `socket_factory` injection sẵn cho Phase 03 `ChaosSocket`.
- Layer isolation đạt 100%: nạp `core.rudp.transport` không kéo theo `flet` hay `sqlalchemy`.
- `core/rudp/scheduler.py` bổ sung `requeue_front()` hợp lý để bảo toàn thứ tự `seq_num` khi cửa sổ tạm đầy.

### 2. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/ -v` → **`22 passed in 11.17s`** (5 integration test UDP thật + 11 unit test RUDP + 6 test DB MySQL, exit code `0`).
- Pure UDP & Isolation check → `TRANSPORT_ISOLATION_AND_PURE_UDP_OK` (exit code `0`).
- Số liệu thực tế đã xác minh:
  - **Priority Preemption:** P0 (`512KB`) hoàn tất tại `0.281s` trước P2 (`4MB`) tại `2.109s`, cả 2 `verified=True`.
  - **Auto-Resume:** Dừng sạch tại `900/2000` chunks (`PAUSED`), lần 2 khôi phục `resumed_chunks=900` và chỉ gửi `1100` chunks còn thiếu, khớp 100% SHA-256.

### 3. Ghi Chú Nhỏ (Non-Blocking)
- Trong `core/rudp/transport.py`, 2 phương thức `_handshake_syn` và `_fetch_missing_chunks` (dòng 574–670) hiện không còn được gọi (đã thay bằng `_perform_handshake_via_loop` và `_perform_resume_query_via_loop`). Có thể dọn gọn ở `TASK-004` nếu cần chỉnh `transport.py`.

### 4. Quyết Định Tiếp Theo
- **Phase 02 Exit Gate:** **`PASSED`**.
- **Mở Phase 03 — Network Chaos Simulator & Protocol Stress Testing** với nhiệm vụ **`TASK-004`**.

---

## Review: `TASK-004` — Network Chaos Simulator & Protocol Stress Testing

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 03 — Network Chaos Simulator & Protocol Stress Testing`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kiểm Tra Phạm Vi & Chất Lượng Code
- `core/chaos/simulator.py`: Triển khai chuẩn `ChaosConfig` (clamped, thread-safe `update()` realtime + `ChaosConfigSnapshot` bất biến), `ChaosStats` và `ChaosSocket` bọc `socket.SOCK_DGRAM` dùng background delivery thread + min-heap + `threading.Condition`. Không cần Admin/Root, không import `flet`/`sqlalchemy`.
- `core/rudp/transport.py`: Đã dọn 2 hàm dead code cũ (`_handshake_syn`, `_fetch_missing_chunks`) và nâng retry `SYN`/`RESUME_REQ`/`FIN` lên `30` để ổn định dưới ~29% tỷ lệ mất/hỏng gói.
- `tests/test_chaos_matrix.py` & `scripts/benchmark_rudp.py`: Kiểm chứng đầy đủ trên UDP thật + file thật, xác minh cả `ChaosStats > 0` lẫn `SHA-256 == 100%`.

### 2. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/test_chaos_matrix.py -v` → **`5 passed in 8.06s`** (exit code `0`).
- Isolation check `core.chaos.simulator` → `CHAOS_ISOLATION_OK` (exit code `0`).
- Benchmark thật từ `scripts/benchmark_rudp.py` (`BENCHMARK_OVERALL_PASS=True`, exit code `0`) đã được nghiệm thu và ghi chính thức vào `docs/BENCHMARK.md`:
  - `5 MB` cực xấu (`25% loss / 30% reorder / 80ms jitter / 5% corrupt`): `453.22 KB/s`, `11.30s`, `561` corrupted packets bị CRC32 phát hiện & loại bỏ, **SHA-256 100% khớp**.
  - `10 MB` Kill & Auto-Resume: `resumed=3929/8739` chunks, **SHA-256 100% khớp**.
  - `20 MB` P2 NORMAL vs `2 MB` P0 CRITICAL dưới mạng yếu: P0 xong tại `3.48s`, P2 xong tại `76.26s`, cả 2 **SHA-256 100% khớp**.

### 3. Quyết Định Tiếp Theo
- **Phase 03 Exit Gate:** **`PASSED`**.
- **Mở Phase 04 — Server & Client Backend Services** với nhiệm vụ **`TASK-005`**.

---

## Review: `TASK-005` — Server & Client Backend Services (Phase 04)

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 04 — Server & Client Backend Services`
- **Phán quyết (Verdict):** **`FAIL`** (Phát hiện lỗi nghiêm trọng UDP Control Retry / Non-Idempotent & Unhandled Thread Crash khi kiểm toán độc lập)

### 1. Điểm Đạt
- `services/discovery.py`, `services/media.py`, `services/client_service.py` đều 100% Pure UDP (`SOCK_DGRAM`) và tách hoàn toàn khỏi MySQL/Flet (`SERVICES_PURE_UDP_AND_CLIENT_NO_MYSQL_OK`).
- `test_webcam_graceful_fallback_on_missing_camera` PASS.

### 2. Lỗi Nghiêm Trọng Phát Hiện Khi Chạy Xác Minh Độc Lập
Khi Chat A chạy độc lập `.venv\Scripts\pytest.exe tests/test_backend_services.py -v`:
- `test_end_to_end_discovery_auth_mission_aes_thumbnail_dispatch_mysql` → **`FAILED`** với lỗi:
  `sqlalchemy.exc.IntegrityError: (pymysql.err.IntegrityError) (1062, "Duplicate entry 'MSN-E2E-2DF12F' for key 'uq_missions_code'")`
  kèm `PytestUnhandledThreadExceptionWarning` làm **chết hẳn `_ctrl_thread` trên Server**!

### 3. Root Cause (Đã Xác Minh Trong `services/server_service.py`)
1. **Non-Idempotent UDP Control Handlers:** Trên UDP, khi gói `MISSION_CREATE` / `FILE_REGISTER` / `CHAT_SEND` chậm phản hồi hơn timeout của Client, Client sẽ retry gói với cùng `req_id` và `mission_code` / `transfer_uid`. Server chưa có cơ chế dedup/cache theo `req_id` và `_op_mission_create` gọi thẳng `INSERT` mà không kiểm tra `get_by_code()` → gây `IntegrityError 1062` (hoặc tạo bản ghi trùng lặp với `FILE_REGISTER`/`CHAT_SEND`).
2. **Unhandled Exception trong `_control_loop()`:** Vòng lặp nền `_control_loop()` (dòng 185–215 `services/server_service.py`) không có `try/except Exception` bọc quanh xử lý từng gói tin → chỉ cần 1 lỗi DB là toàn bộ Control thread của Command Center Server bị crash vĩnh viễn.
3. **Client Control Timeout quá ngắn:** Timeout mỗi lần retry control request cho các thao tác có MySQL/bcrypt cần đủ dài (`>= 0.8s`) để tránh bắn retry trùng trong lúc Server đang xử lý DB.

### 4. Hành Động Tiếp Theo
- Ban hành **`TASK-005B`** yêu cầu Chat B vá triệt để 3 điểm trên và bổ sung test kiểm chứng **idempotency khi retry trùng `req_id`/`mission_code`** trước khi nghiệm thu lại Phase 04.

---

## Review: `TASK-005B` — UDP Control Idempotency & Thread Crash Fix (Phase 04 Re-Review)

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 04 — Server & Client Backend Services`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kiểm Tra Bản Vá
- `services/server_service.py`: Đã bổ sung bounded `OrderedDict` reply cache (`max=2048`) theo `req_id` bảo vệ bằng `self._lock`, DB-level idempotency (`get_by_code` / `get_by_uid`), và `try/except Exception` guard trong `_control_loop()`.
- `services/client_service.py`: Đã nâng timeout mỗi lần thử lên `1.0s` (`retries=6`), giữ nguyên `req_id` qua các lần retry.
- `tests/test_backend_services.py`: Bổ sung `test_control_udp_duplicate_retry_is_idempotent` xác minh gửi lặp `MISSION_CREATE` và `CHAT_SEND` không tạo bản ghi trùng trong MySQL.

### 2. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/test_backend_services.py -v` (2 lần liên tiếp):
  - Run 1: **`3 passed in 4.73s`** (exit code `0`, 0 thread warning).
  - Run 2: **`3 passed in 4.52s`** (exit code `0`, 0 thread warning).
- Toàn bộ suite từ Chat B: `30 passed in 28.60s`.

### 3. Quyết Định Tiếp Theo
- **Phase 04 Exit Gate:** **`PASSED`**.
- **Mở Phase 05 — Command Center UI (Server — Flet)** với nhiệm vụ **`TASK-006`**.

---

## Review: `TASK-006` — Command Center UI (Server — Flet `1.1.4`)

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 05 — Command Center UI (Server — Flet)`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kiểm Tra Phạm Vi & Tương Thích Flet `1.1.4`
- Đầy đủ `app.py` (`--mode server|client`, `ft.run(...)`), `ui/theme.py`, `ui/launcher.py`, `ui/server/server_app.py`, và 5 tab (`dashboard_view.py`, `missions_view.py`, `map_view.py`, `stations_view.py`, `network_lab_view.py`).
- Dùng đúng API `flet==1.1.4` (`ft.Button`, `ft.Padding.symmetric`, `ft.Border.only`, `ft.NavigationRail`, `page.on_close`), Dark Command Center palette nhất quán, không hardcode mock data, đóng app gọi `service.stop()` sạch sẽ.

### 2. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/test_server_ui_smoke.py -v` → **`3 passed in 0.69s`** (exit code `0`).
- Import kiểm tra toàn bộ 9 module UI → `SERVER_UI_ALL_VERIFIED_OK` (exit code `0`).
- Toàn bộ suite từ Chat B: `33 passed in 32.03s`.

### 3. Quyết Định Tiếp Theo
- **Phase 05 Exit Gate:** **`PASSED`**.
- **Mở Phase 06 — Field Station UI (Client — Flet)** với nhiệm vụ **`TASK-007`**.

---

## Review: `TASK-007` — Field Station UI (Client — Flet `1.1.4`)

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 06 — Field Station UI (Client — Flet)`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kiểm Tra Phạm Vi & Client No-MySQL
- Đầy đủ 5 module Client UI (`ui/client/{connect_view,composer_view,queue_view,dispatch_view,client_app}.py`) đồng bộ Dark Command Center và API `flet==1.1.4`.
- `ui/launcher.py` dùng lazy import cho cả Server & Client shell, bảo đảm khởi chạy `--mode client` trên máy không cài MySQL không bao giờ nạp `sqlalchemy` hay `pymysql`.
- `services/client_service.py` bổ sung `fast_thumbnail_first`, `cancel_event`, `on_file_queued`, và `resume_file_transfer()` sạch sẽ, tương thích ngược 100%.

### 2. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/test_client_ui_smoke.py -v` → **`2 passed in 2.57s`** (exit code `0`).
- Kiểm tra No-MySQL cho toàn bộ Client UI + Launcher → `CLIENT_UI_NO_MYSQL_VERIFIED_OK` (exit code `0`).
- Toàn bộ suite từ Chat B: `35 passed in 29.61s`.

### 3. Quyết Định Tiếp Theo
- **Phase 06 Exit Gate:** **`PASSED`**.
- **Mở Phase 07 — Reporting, Polish & Security Hardening** với nhiệm vụ **`TASK-008`**.

---

## Review: `TASK-008` — Reporting (PDF/CSV), Polish & Security Hardening

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 07 — Reporting, Polish & Security Hardening`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kiểm Tra Phạm Vi & Hardening
- `services/report_service.py`: Xuất PDF (`ReportLab`, có `xml.sax.saxutils.escape`, bảng Files & SHA-256, bảng RUDP metrics, nhúng ảnh có graceful fallback, ghi `REPORT_EXPORTED_PDF`) và CSV (`utf-8-sig`, ghi `REPORT_EXPORTED_CSV`) từ dữ liệu MySQL thật.
- Command Center UI (`ui/server/missions_view.py`, `dashboard_view.py`): Đã tích hợp nút Export PDF và Export CSV non-blocking.
- `config/settings.py`: Củng cố `sanitize_filename()` chặn triệt để `..` trong path traversal (`../../etc/passwd` → `____etc_passwd`, `..\\..\\evil.exe` → `____evil.exe`).
- `tests/test_db_foundation.py`: Đã dọn sạch `ISS-004` (xóa bản ghi `audit_logs` test trong `finally`).

### 2. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/test_reporting_and_hardening.py tests/test_db_foundation.py -v` → **`8 passed in 7.92s`** (exit code `0`).
- Kiểm tra Path Traversal & Client No-MySQL → `REPORTING_HARDENING_AND_NO_MYSQL_OK: ____etc_passwd ____evil.exe` (exit code `0`).
- Toàn bộ suite từ Chat B: `37 passed in 30.10s`.

### 3. Quyết Định Tiếp Theo
- **Phase 07 Exit Gate:** **`PASSED`**.
- **Mở Phase 08 (Final) — Cross-OS Validation (Windows ↔ macOS) & Demo Prep** với nhiệm vụ **`TASK-009`**.

---

## Review: `TASK-009` — Cross-OS Preflight Check & Demo Prep (FINAL SIGN-OFF)

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Phase 08 — Cross-OS Validation (Windows ↔ macOS) & Demo Prep`
- **Phán quyết (Verdict):** **`PASS`** (Hoàn tất 8/8 Phase — **PROJECT READY FOR LIVE DEMO**)

### 1. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\python.exe scripts/preflight_check.py --mode server` → **`PREFLIGHT_RESULT=READY`** (Python `3.12.10`, 16 modules, LAN IP `192.168.1.114`, UDP `9900/9901/9902` available, MySQL 7 tables + 3 seed accounts, exit code `0`).
- `.venv\Scripts\python.exe scripts/preflight_check.py --mode client` → **`PREFLIGHT_RESULT=READY`** (No `sqlalchemy`/`pymysql`/`database` loaded, exit code `0`).
- `.venv\Scripts\pytest.exe tests/test_preflight.py -v` → **`2 passed in 1.08s`** (exit code `0`).
- Toàn bộ test suite toàn dự án: **`39 passed`** (0 failure, 0 regression).
- `README.md`: Đầy đủ kiến trúc, bảng Benchmark thật khớp 100% `docs/BENCHMARK.md`, hướng dẫn Windows & macOS, Firewall UDP `9900/9901/9902`, xử lý AP Isolation và Kịch bản Demo 5 phút.

### 2. Nghiệm Thu Tổng Thể Dự Án FieldRelay
- **8/8 Phase (`TASK-001` → `TASK-009`):** **`PASSED`**.
- **Pure UDP (`SOCK_DGRAM`):** Xác minh 100% không dùng TCP/HTTP/WebSocket/FTP cho truyền file/điều phối.
- **Server-Only MySQL:** Xác minh 100% Client không nạp `sqlalchemy`/`pymysql`/`database`.
- **Reliability & Integrity:** 100% SHA-256 trên toàn bộ 5 kịch bản Reliability Matrix (kể cả `25% loss / 30% reorder / 80ms jitter / 5% corrupt`, Auto-Resume ~45%, và Priority Preemption P0 2MB vượt P2 20MB).

---

## Review: `TASK-010` — High-Speed Throughput Upgrade & Multi-GB Video/Media Support

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Post-Release Upgrade`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/test_large_file_and_video.py tests/test_chaos_matrix.py -v -s` → **`8 passed in 9.31s`** (exit code `0`):
  - **25 MB Real UDP:** `6,277.59 KB/s` trong `4.08s` (Chat B đo `7,186.97 KB/s` trong `3.56s`), **SHA-256 100%**, `max_scheduler_len=1792/21846` (Lazy Chunk Feeder O(1) RAM), vượt ngưỡng yêu cầu `>= 6,000 KB/s` (>3x nhanh hơn mức `2,061 KB/s` cũ).
  - Toàn bộ 5 kịch bản **Chaos Matrix** (`25% loss / 30% reorder / 80ms jitter / 5% corrupt`, Auto-Resume, Priority Preemption) vẫn **PASS 100%**.
- `.venv\Scripts\python.exe scripts/preflight_check.py --mode client` → **`PREFLIGHT_RESULT=READY`** (No `sqlalchemy`/`pymysql`/`database` loaded, exit code `0`).
- Lưu ý: 1 fail duy nhất khi Chat B chạy `test_preflight_server_mode_passes` là do cửa sổ Command Center Server người dùng đang mở giữ cổng `9900/9901/9902` (`WinError 10048`), không phải lỗi code.

### 2. Tổng Kết Nâng Cấp Đã Nghiệm Thu
- **Tốc độ truyền tăng >3x:** Non-blocking UDP batch drain, `INITIAL_WINDOW_SIZE=128`, `MAX_WINDOW_SIZE=1024`, Slow Start + AIMD, `4 MiB` socket buffer, ACK batching `16` gói / `5ms`, checkpoint `2048` chunks / `1.5s`.
- **Dung lượng 2 GB+ & Video P0:** `MAX_FILE_SIZE_MB=2048`, `TRANSFER_TIMEOUT_SEC=3600`, `TRANSFER_STALL_TIMEOUT_SEC=90`, Lazy Chunk Feeder O(1) RAM, `generate_video_thumbnail()` P0, và nút **Open / Play** cross-OS trong Command Center UI.

---

## Review: `TASK-011` — Ultimate Demo Polish (6-Feature Upgrade Bundle)

- **Ngày review:** 2026-12-02
- **Reviewer:** Chat A (Lead Network Architect & Reviewer)
- **Phase:** `Post-Release Upgrade (Final Polish)`
- **Phán quyết (Verdict):** **`PASS`**

### 1. Kết Quả Xác Minh Độc Lập (Chat A tự chạy lại)
- `.venv\Scripts\pytest.exe tests/test_upgrade_features.py -v` → **`3 passed in 2.22s`** (`exit 0`):
  - `test_smart_zlib_compression_with_aes_encryption` (`PASS`)
  - `test_shared_sender_mission_subdirs_and_two_way_dispatch_file_mysql` (`PASS`)
  - `test_ui_telemetry_chart_add_folder_and_dispatch_file_view` (`PASS`)
- `.venv\Scripts\python.exe scripts/preflight_check.py --mode client` → **`PREFLIGHT_RESULT=READY`** (Client No-MySQL Isolation `[PASS]`, `exit 0`).
- `.venv\Scripts\python.exe scripts/preflight_check.py --mode server` → **`PREFLIGHT_RESULT=READY`** (UDP `9900/9901/9902` available, MySQL 7 tables + 3 seed accounts, `exit 0`).
- Toàn bộ test suite: **`45 passed in 22.13s`**.

### 2. Các Tính Năng Mới Đã Nghiệm Thu
1. **Shared Persistent `RUDPSender`:** Dùng chung 1 `RUDPSender` + `PriorityScheduler` suốt phiên Client.
2. **Mission Subdir Storage:** Lưu file tại `storage/server_uploads/<mission_code>/<filename>` chống ghi đè, kèm fallback `shutil.move` trong `reassembly.py` chống lỗi `WinError 17` khi khác ổ đĩa.
3. **Smart `zlib` Compression (`FLAG_COMPRESSED`):** Compress-then-Encrypt tự động cho file văn bản/CSV/JSON/PDF/BMP.
4. **Live Telemetry Chart (`Network Lab`):** Biểu đồ cột 24 mốc realtime thuần Flet `1.1.4` hiển thị Throughput, Reordered và Dropped/Corrupted.
5. **Nút `Pick Folder` (`Composer`):** Quét & nạp nhanh cả thư mục hiện trường.
6. **Two-Way Dispatch File (Server → Client):** Gửi file chỉ đạo ngược qua Pure UDP RUDP (`PacketFlags.DISPATCH_FILE`), lưu `mission_files(file_role='DISPATCH')` & `transfer_sessions(direction='SERVER_TO_CLIENT')` vào MySQL, Client hiển thị kèm `SHA-256 VERIFIED` và nút **Open File**.
