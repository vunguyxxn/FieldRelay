# ACTIVE TASK — FieldRelay

## TASK-012 — Demo stability upgrade (2026-12-04)

- **STATUS:** `TODO`
- **Owner:** Chat B triển khai; Chat A review độc lập.
- **Authorization:** Người dùng yêu cầu sửa và nâng cấp sau demo trực tiếp.
- **Supersedes:** TASK-011 đã PASS được giữ phía dưới làm lịch sử.

### Phạm vi bắt buộc

1. **Missions refresh:** Giữ control Command Note/chat/dispatch path/export status ổn định khi polling 1.5s; giữ draft riêng theo mission, focus/preview không mất. Chỉ rebuild khi dữ liệu liên quan thay đổi. Build list atomically, serialize concurrent refresh/mutations để không sinh thẻ trùng. Không tắt realtime để né lỗi.
2. **File/folder picker:** Đọc API/source Flet 1.1.4 đã cài, dùng async handlers/service đúng chuẩn. Native Pick Files/Pick Folder mở được, cancel/error rõ ràng, giữ Add Path. Sửa picker khác nếu cùng lỗi; pin Flet vào bản đã kiểm chứng.
3. **Pause/Resume:** Giữ transfer context (mission subdir, compress/encrypted, nguồn thumbnail còn tồn tại). Persistent sender submit cùng UID phải thực sự resume, không trả metrics/event cũ. Guard resume trùng và resume trên job đang chạy. Cancel riêng từng file. Hoàn tất từng file phải cập nhật ngay, không chờ toàn gói. Client/DB/Server thống nhất verified.
4. **UX:** Tiến độ toàn gói, ETA khi đủ dữ liệu; trạng thái completed/paused/failed và thông báo hoàn tất rõ ràng; nút mở thư mục nhận/exports nếu phù hợp. Không bịa tốc độ/ETA, không thiết kế lại toàn UI.
5. **Regression tests:** Draft/control identity qua refresh và dữ liệu đổi, native picker async paths+cancel, pause/resume cùng UID đúng subdir trên UDP thật, completion từng file. Callback tests có giá trị thay vì chỉ build/import. Chạy toàn suite và client preflight; app demo giữ 9900-9902 thì exclude đúng test bind-server và ghi rõ.
6. **Report:** `docs/TASK_REPORT.md` ghi READY_FOR_REVIEW, file đổi, lệnh+exitcode+log thật, giới hạn native UI/macOS. Không tự PASS.

### Bất biến và nghiệm thu

Pure UDP SOCK_DGRAM, header 30B/MAX_PAYLOAD_SIZE=1200 giữ nguyên; Client không import MySQL; pathlib Windows/macOS. Không sửa schema/seed, không sửa docs quản lý Chat A. Không xóa dữ liệu demo/không truyền ảnh cá nhân. Workspace hiện không phải git repo; không commit/push. Bắt buộc UDP resume thật SHA-256 match và form ổn định khi Server đang chạy. Chat A review độc lập và chạy lại kiểm tra.

### Security audit riêng của Chat A

Kiểm toán auth/token/AES, replay/source binding/admission limits, ghi tài liệu riêng. Không coi AES file là bảo mật end-to-end nếu control UDP truyền rõ password/key. Thay giao thức bảo mật cần thiết kế và kiểm thử riêng, không gộp thay đổi chưa kiểm chứng vào vá demo.

---

# Archived TASK-011

- **TASK ID:** `TASK-011`
- **PHASE:** `Post-Release Upgrade — Ultimate Demo Polish (Shared Priority Sender, Mission Subdirs, Smart Compression, Live Telemetry Chart, Pick Folder & Two-Way Dispatch File)`
- **PRIORITY:** `High`
- **TITLE:** Triển khai gói nâng cấp hoàn thiện toàn diện: Shared Persistent `RUDPSender`, lưu file theo thư mục `mission_code`, Smart `zlib` Compression (`FLAG_COMPRESSED`), Live Telemetry Chart, nút `Pick Folder`, và gửi File Chỉ đạo ngược Server → Client (`DISPATCH_FILE`)
- **STATUS:** `PASS`

---

## CONTEXT

Toàn bộ 8 Phase + bản nâng cấp tốc độ `TASK-010` (`6,277 – 7,187 KB/s` cho 25 MB, 2 GB+ Video P0) đều đã được nghiệm thu **`PASS`**.

Người dùng yêu cầu gom toàn bộ **6 cải tiến giá trị cao nhất** thành 1 gói hoàn thiện **`TASK-011`** để sẵn sàng trình diễn đồ án đạt điểm tối đa trước giảng viên trên Windows ↔ MacBook.

---

## PROBLEM

1. Mỗi lần bấm *Send Mission Package* trên Client tạo 1 `RUDPSender` mới thay vì dùng chung 1 `RUDPSender` → 2 Mission gửi liên tiếp trên UI chưa đi qua cùng 1 `PriorityScheduler`.
2. File nhận trên Server đang lưu phẳng ở `storage/server_uploads/<filename>`, có nguy cơ ghi đè khi 2 trạm gửi trùng tên file.
3. Cờ `PacketFlags.COMPRESSED` (`0x02`) đã có trong header 30B nhưng chưa cài đặt Smart Compression (`zlib`).
4. Tab **Network Lab** chưa có biểu đồ realtime trực quan để giảng viên nhìn thấy biến động tốc độ / dropped / reordered / corrupted khi kéo slider.
5. Tab **Composer** trên Client chưa có nút **Pick Folder** để chọn nguyên thư mục.
6. Chỉ đạo 2 chiều mới hỗ trợ text (`mission_messages`), chưa hỗ trợ Command Center gửi file chỉ đạo ngược về Client (`file_role='DISPATCH'`, `direction='SERVER_TO_CLIENT'`, `PacketFlags.DISPATCH_FILE`).

---

## ROOT CAUSE

Các hạng mục nâng cao trên nằm ngoài phạm vi tối thiểu của Phase 01–08 và được gom vào gói tối ưu hậu kỳ `TASK-011`.

---

## OBJECTIVE

Triển khai đầy đủ, sạch sẽ, không regression 6 hạng mục sau:
1. **Shared Persistent `RUDPSender` trên `FieldStationService` (`services/client_service.py`):**
   - Khởi tạo/tái sử dụng **1 `RUDPSender` duy nhất** (khởi động khi `connect_and_authenticate` thành công, đóng sạch trong `stop()`) để mọi Mission Package gửi nối tiếp từ UI Client đều chạy chung qua **1 `PriorityScheduler`** — đảm bảo gửi thêm hồ sơ `CRITICAL` (P0) lúc đang gửi `NORMAL` (P2) sẽ preempt thật sự!
   - Lưu ý thread-safety: `RUDPSender.submit_transfer()` hỗ trợ gọi đồng thời từ nhiều thread gửi Mission; khi `aes_key` khác nhau giữa encrypted/plain thì truyền cờ `encrypted=True/False` theo từng transfer trên cùng 1 `RUDPSender` (đã hỗ trợ sẵn!).
2. **Lưu file theo thư mục `mission_code` trên Server (`core/rudp/transport.py`, `services/server_service.py`, `ui/server/missions_view.py`, `services/report_service.py`):**
   - Cho phép truyền tùy chọn `subdir: str = ""` (VD: `mission_code`) trong `SYN` payload của `RUDPSender.submit_transfer(..., subdir=...)`.
   - `RUDPReceiver` lưu file vào `self.output_dir / sanitize_filename(subdir) / filename` nếu `subdir` không rỗng (nếu rỗng vẫn lưu ở `self.output_dir / filename` để tương thích ngược 100% với tất cả test cũ!).
   - `CommandCenterService` lưu `stored_path` dạng POSIX `<mission_code>/<filename>` trong bảng `mission_files`; `missions_view.py` và `report_service.py` ưu tiên tìm `uploads_dir / stored_path` (fallback `uploads_dir / original_name`).
3. **Smart Compression (`PacketFlags.COMPRESSED` — Compress-then-Encrypt):**
   - Trong `core/rudp/transport.py`:
     - Thêm danh sách đuôi file dễ nén (`COMPRESSIBLE_EXTENSIONS = {".txt", ".csv", ".json", ".log", ".xml", ".md", ".pdf", ".bmp", ".wav", ".svg"}`) và cờ `compress: bool = False` (hoặc `auto_compress: bool = True` trên `ClientService`).
     - Phía `RUDPSender`: khi chunk đến từ file nén được, thử `zlib.compress(chunk_data, level=6)`; **chỉ** gắn `PacketFlags.COMPRESSED` và dùng dữ liệu nén nếu `len(compressed) < len(chunk_data)` (tránh phình ngược với dữ liệu ngẫu nhiên!). Thứ tự bắt buộc: **Compress trước → Encrypt AES-256-GCM sau**.
     - Phía `RUDPReceiver`: giải mã AES-256-GCM trước (nếu `PacketFlags.ENCRYPTED`) → giải nén `zlib.decompress` sau (nếu `PacketFlags.COMPRESSED`), rồi ghi vào `ReassemblyBuffer`!
4. **Live Telemetry Chart trong `ui/server/network_lab_view.py`:**
   - Thêm biểu đồ cột/đường realtime thuần `Flet 1.1.4` (không cài thêm thư viện ngoài — VD: chuỗi bar/sparkline động trong `ft.Row` gồm 24–30 mốc thời gian gần nhất) hiển thị:
     - **Throughput (`KB/s`) / Active Packets** và **Chaos Events/tick (Dropped / Reordered / Corrupted)** cập nhật mỗi `1.5s` trong `refresh()`.
   - Có chú thích màu rõ ràng (`#38BDF8` Throughput, `#EF4444` Dropped/Corrupt, `#F59E0B` Reordered) để giảng viên thấy biểu đồ biến động trực tiếp khi kéo thanh trượt Chaos!
5. **Nút `Pick Folder` trên Client Composer (`ui/client/composer_view.py`):**
   - Bổ sung nút **Pick Folder** (dùng `FilePicker.get_directory_path` nếu Flet 1.1.4 hỗ trợ, kèm ô nhập đường dẫn thư mục dự phòng) và hàm `add_folder(folder_path: Path) -> int`: quét tất cả file thường trong thư mục (không đệ quy quá sâu hoặc giới hạn cấp 1–2, bỏ qua file ẩn bắt đầu bằng `.`) và thêm vào danh sách đính kèm.
6. **Gửi File Chỉ đạo ngược Server → Client (`DISPATCH_FILE`):**
   - `FieldStationService`: khi `connect_and_authenticate()`, khởi chạy 1 `RUDPReceiver` nhẹ trên port ephemeral `0` (`client_rudp_port`, lưu file nhận vào `storage/client_downloads/`), báo `client_rudp_port` lên Server trong `AUTH_REQ`, và bắn callback `on_dispatch_file_received(mission_code, file_path, verified, sha256)` khi nhận xong file chỉ đạo!
   - `CommandCenterService`: thêm phương thức `send_dispatch_file(mission_code, sender_user_id, file_path, target_station_code)` — dùng `RUDPSender` gửi file tới `(station_ip, client_rudp_port)` với `Priority.HIGH` và `PacketFlags.DISPATCH_FILE`, lưu đầy đủ bản ghi `mission_files` (`file_role='DISPATCH'`) + `transfer_sessions` (`direction='SERVER_TO_CLIENT'`, `result='COMPLETED'`) + `mission_messages` thông báo kèm tên file + `audit_logs` (`DISPATCH_FILE_SENT`) vào MySQL!
   - UI:
     - `ui/server/missions_view.py`: thêm nút **Send Dispatch File** (chọn file hoặc nhập đường dẫn) trong khung Two-Way Dispatch để gửi file chỉ đạo ngược xuống trạm.
     - `ui/client/dispatch_view.py`: hiển thị danh sách file chỉ đạo đã nhận từ Command Center kèm huy hiệu `SHA-256 VERIFIED` và nút **Open File** (`os.startfile` / `open`).

---

## FILES TO INSPECT

- `core/rudp/transport.py`, `core/rudp/constants.py`
- `services/server_service.py`, `services/client_service.py`, `services/report_service.py`
- `ui/server/network_lab_view.py`, `ui/server/missions_view.py`
- `ui/client/composer_view.py`, `ui/client/dispatch_view.py`, `ui/client/client_app.py`

---

## CONSTRAINTS

- **KHÔNG** thay đổi Binary Header 30 bytes (`!2sBBBBIIIHHII`) hay `MAX_PAYLOAD_SIZE = 1200`.
- **100% Pure UDP (`socket.SOCK_DGRAM`)** cho cả chiều lên lẫn chiều **Server → Client (`DISPATCH_FILE`)**.
- **Client No-MySQL:** `preflight_check.py --mode client` vẫn phải `PREFLIGHT_RESULT=READY` (không nạp `sqlalchemy`/`pymysql`).
- Không thêm dependency ngoài `requirements.txt`.
- Không làm regression bất kỳ test nào trong 42 tests hiện có.
- Không sửa tài liệu quản trị của Chat A (`AGENTS.md`, `docs/*` trừ `docs/TASK_REPORT.md`).

---

## ACCEPTANCE CRITERIA

1. **Smart Compression:** Truyền thật file text/CSV lặp nội dung (~2 MB) bật `compress=True` + `encrypted=True` → `verified == True`, `sha256_actual == sha256_expected`, và tổng số byte payload truyền đi thực tế nhỏ hơn rõ rệt kích thước file gốc.
2. **Mission Subdir Storage:** File gửi trong Mission `MSN-xxx` được lưu tại `<output_dir>/<mission_code>/<filename>` trên đĩa và `stored_path` trong MySQL khớp `<mission_code>/<filename>`, không ghi đè khi 2 Mission gửi trùng tên file.
3. **Shared Persistent `RUDPSender`:** `FieldStationService` tái sử dụng cùng 1 `RUDPSender` cho các Mission gửi liên tiếp trong phiên.
4. **Two-Way Dispatch File (Server → Client):** `CommandCenterService.send_dispatch_file(...)` truyền file thật qua UDP xuống `FieldStationService`, Client nhận đủ callback `on_dispatch_file_received(..., verified=True)`, file trên đĩa khớp 100% SHA-256, và MySQL ghi đủ `mission_files(file_role='DISPATCH')` + `transfer_sessions(direction='SERVER_TO_CLIENT')`.
5. **UI:** `NetworkLabView` có Live Telemetry Chart cập nhật không crash; `ComposerView.add_folder()` nạp được nhiều file từ thư mục; `MissionsView` có nút Send Dispatch File và `DispatchView` hiển thị file nhận được.
6. `.venv\Scripts\pytest.exe tests/test_upgrade_features.py -v` **PASS 100%** và `preflight_check.py --mode client` trả `PREFLIGHT_RESULT=READY`.
7. Toàn bộ suite `tests/` (trừ `test_preflight_server_mode_passes` nếu cổng UDP đang bận do app mở sẵn) **PASS 100%**.

---

## TEST PLAN

Chat B bắt buộc chạy và ghi log nguyên văn vào `docs/TASK_REPORT.md`:
1. `.venv\Scripts\pytest.exe tests/test_upgrade_features.py -v`
2. `.venv\Scripts\python.exe scripts/preflight_check.py --mode client`
3. `.venv\Scripts\pytest.exe tests/ -v`

---

## EXPECTED OUTPUT

- `core/rudp/transport.py` (Smart `zlib` Compression + `subdir` + `DISPATCH_FILE` flag)
- `services/client_service.py` (Shared persistent `RUDPSender`, `RUDPReceiver` nhận `DISPATCH_FILE`, `auto_compress`)
- `services/server_service.py` (`send_dispatch_file()`, lưu file theo `mission_code`)
- `services/report_service.py` (đọc đúng `stored_path` có thư mục con)
- `ui/server/network_lab_view.py` (Live Telemetry Chart)
- `ui/server/missions_view.py` (đọc `stored_path` con + nút Send Dispatch File)
- `ui/client/composer_view.py` (nút Pick Folder + `add_folder()`)
- `ui/client/dispatch_view.py` & `ui/client/client_app.py` (hiển thị & mở file chỉ đạo nhận từ Server)
- `tests/test_upgrade_features.py`
- Cập nhật `docs/TASK_REPORT.md` cho `TASK-011`.

---

## DO NOT CHANGE

- `AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/PROJECT_STATE.md`, `docs/DECISIONS.md`, `docs/BENCHMARK.md`, `docs/ACTIVE_TASK.md`, `docs/REVIEW_REPORT.md`.
- `database/schema.sql`, `database/seed.sql`.

---

## REPORT REQUIREMENTS

Ghi vào `docs/TASK_REPORT.md`:
1. `TASK ID` (`TASK-011`) và trạng thái `READY_FOR_REVIEW`.
2. Tóm tắt triển khai cả 6 tính năng mới trong `TASK-011`.
3. Kết quả nguyên văn (stdout + exit code) của 3 lệnh trong **TEST PLAN**.
