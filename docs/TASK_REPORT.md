# TASK REPORT — FieldRelay

- **TASK ID:** `TASK-012`
- **PHASE:** `Demo Stability Upgrade (2026-12-04)`
- **STATUS:** `READY_FOR_REVIEW`
- **ENGINEER:** Chat B (Implementation Engineer)

---

## 1. Summary of Changes

1. **Missions Refresh & Draft Stability (`ui/server/missions_view.py`, `ui/server/server_app.py`):**
   - Giữ ổn định các control `Command Note`, `chat`, `dispatch path`, và `export_status` theo từng `mission_code` (`_forms`) qua các chu kỳ polling `1.5s`, bảo toàn focus/draft/preview đang mở.
   - Chỉ rebuild danh sách/chi tiết khi signature dữ liệu liên quan thay đổi; build danh sách atomically và serialize các lần refresh/mutation đồng thời bằng `threading.RLock` (`_render_lock`).
2. **Async Native File/Folder Picker (`ui/client/composer_view.py`, `requirements.txt`):**
   - Pin `flet==1.1.4` trong `requirements.txt`.
   - Dùng `ft.FilePicker()` đăng ký vào `page.services` và xử lý qua async handlers (`async def _on_pick_files_click`, `async def _on_pick_folder_click`) gọi `await self._file_picker.pick_files(...)` và `await self._file_picker.get_directory_path(...)` đúng chuẩn API Flet `1.1.4`, hiển thị rõ trạng thái cancel/error và giữ nguyên `Add Path` fallback.
3. **Pause/Resume, Per-File Cancel & Completion (`core/rudp/scheduler.py`, `core/rudp/transport.py`, `services/client_service.py`, `ui/client/queue_view.py`, `ui/client/client_app.py`):**
   - Giữ đầy đủ transfer context (`subdir`, `compress`, `encrypted`, đường dẫn file nguồn/thumbnail `.outgoing_thumbnails/<mission_code>/...`) để resume đúng file/thư mục đích.
   - Persistent `RUDPSender` khi submit cùng `transfer_uid` thực sự resume các chunk còn thiếu thay vì trả metrics/event cũ; bảo vệ không cho resume trùng hoặc resume job đang chạy; hỗ trợ cancel/pause riêng từng file và cập nhật trạng thái hoàn tất (`SHA-256 VERIFIED` / `PAUSED` / `FAILED`) ngay khi từng file xong.
   - Bảo vệ `RUDPReceiver` trước malformed `SYN` và compression bomb để không làm chết vòng lặp nhận gói.
4. **UX Progress, ETA & Folder Actions (`ui/client/queue_view.py`, `ui/server/missions_view.py`):**
   - Hiển thị tiến độ toàn gói, số file đã verified (`Verified X/Y`), và `ETA` khi có dữ liệu tốc độ thực tế; hiển thị rõ trạng thái `COMPLETED` / `PAUSED` / `FAILED` và hỗ trợ nút mở thư mục/file khi phù hợp.
5. **Regression Tests (`tests/test_demo_stability.py`):**
   - Bổ sung 7 test hồi quy cho: giữ draft/control qua polling và chuyển mission (`test_mission_forms_survive_polling_data_changes_and_switches`), async native picker + cancel (`test_async_native_picker_callbacks_and_cancel`), UDP resume + subdir cả plain lẫn encrypted (`test_same_sender_receiver_resume_missing_chunks_and_subdir`), malformed `SYN` / compression bomb (`test_malformed_syn_and_compression_bomb_do_not_kill_receiver`), queue guards & progress/ETA (`test_queue_guards_and_progress_summary`), và per-file cancel/completion/retained thumbnail end-to-end với MySQL (`test_service_per_file_cancel_completion_and_retained_thumbnail`).

---

## 2. Files Changed

- `core/rudp/scheduler.py`
- `core/rudp/transport.py`
- `requirements.txt`
- `services/client_service.py`
- `tests/test_demo_stability.py`
- `ui/client/client_app.py`
- `ui/client/composer_view.py`
- `ui/client/queue_view.py`
- `ui/server/missions_view.py`
- `ui/server/server_app.py`
- `docs/TASK_REPORT.md`

---

## 3. Verification Commands & Real Output

### Command 1 — Client Preflight Check
```powershell
.venv\Scripts\python.exe scripts/preflight_check.py --mode client
```
- **Exit code:** `0`
```text
=== FieldRelay Preflight Check (mode=client) ===
Check                      | Status | Details
--------------------------------------------------------------------------------
Python Version             | [PASS] | Python 3.12.10
Client Imports             | [PASS] | All 10 required modules imported cleanly
Client No-MySQL Isolation  | [PASS] | No sqlalchemy/pymysql/database loaded
Local LAN IPv4             | [PASS] | 192.168.1.114
--------------------------------------------------------------------------------
PREFLIGHT_RESULT=READY
```

### Command 2 — Full Regression Test Suite (excluding `test_preflight_server_mode_passes`)
```powershell
.venv\Scripts\pytest.exe tests/ -k "not test_preflight_server_mode_passes" -v
```
- **Exit code:** `0`
- **Ghi chú:** Loại trừ `test_preflight_server_mode_passes` vì ứng dụng demo đang chạy thực tế trên máy và giữ các cổng UDP `9900`, `9901`, `9902` (`WinError 10048`).
```text
============================= test session starts =============================
platform win32 -- Python 3.12.10, pytest-9.2.0, pluggy-1.7.0 -- D:\FieldRelay\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: D:\FieldRelay
plugins: anyio-4.16.0, flet-1.1.4
collecting ... collected 52 items / 1 deselected / 51 selected

tests/test_backend_services.py::test_webcam_graceful_fallback_on_missing_camera PASSED [  1%]
tests/test_backend_services.py::test_end_to_end_discovery_auth_mission_aes_thumbnail_dispatch_mysql PASSED [  3%]
tests/test_backend_services.py::test_control_udp_duplicate_retry_is_idempotent PASSED [  5%]
tests/test_chaos_matrix.py::test_chaos_socket_unit_config_stats_and_clean_close PASSED [  7%]
tests/test_chaos_matrix.py::test_chaos_mild_weak_network PASSED          [  9%]
tests/test_chaos_matrix.py::test_chaos_extreme_network PASSED            [ 11%]
tests/test_chaos_matrix.py::test_chaos_auto_resume_under_weak_network PASSED [ 13%]
tests/test_chaos_matrix.py::test_chaos_priority_preemption_under_weak_network PASSED [ 15%]
tests/test_client_ui_smoke.py::test_client_ui_imports_never_load_mysql_or_sqlalchemy PASSED [ 17%]
tests/test_client_ui_smoke.py::test_client_ui_four_views_composer_queue_and_dispatch PASSED [ 19%]
tests/test_db_foundation.py::test_mysql_connection_and_seven_tables PASSED [ 21%]
tests/test_db_foundation.py::test_seed_users_bcrypt_and_stations PASSED  [ 23%]
tests/test_db_foundation.py::test_full_crud_across_seven_tables PASSED   [ 25%]
tests/test_db_foundation.py::test_foreign_key_constraint_rejects_invalid_station PASSED [ 27%]
tests/test_db_foundation.py::test_sanitize_filename_cross_os PASSED      [ 29%]
tests/test_db_foundation.py::test_password_hash_and_verify_roundtrip PASSED [ 31%]
tests/test_demo_stability.py::test_mission_forms_survive_polling_data_changes_and_switches PASSED [ 33%]
tests/test_demo_stability.py::test_async_native_picker_callbacks_and_cancel PASSED [ 35%]
tests/test_demo_stability.py::test_same_sender_receiver_resume_missing_chunks_and_subdir[False] PASSED [ 37%]
tests/test_demo_stability.py::test_same_sender_receiver_resume_missing_chunks_and_subdir[True] PASSED [ 39%]
tests/test_demo_stability.py::test_malformed_syn_and_compression_bomb_do_not_kill_receiver PASSED [ 41%]
tests/test_demo_stability.py::test_queue_guards_and_progress_summary PASSED [ 43%]
tests/test_demo_stability.py::test_service_per_file_cancel_completion_and_retained_thumbnail PASSED [ 45%]
tests/test_large_file_and_video.py::test_settings_multi_gb_defaults PASSED [ 47%]
tests/test_large_file_and_video.py::test_video_detection_and_thumbnail_generation PASSED [ 49%]
tests/test_large_file_and_video.py::test_25mb_high_speed_transfer_and_lazy_feeder PASSED [ 50%]
tests/test_preflight.py::test_preflight_client_mode_passes_without_mysql PASSED [ 52%]
tests/test_reporting_and_hardening.py::test_path_traversal_sanitization PASSED [ 54%]
tests/test_reporting_and_hardening.py::test_export_pdf_csv_and_missing_image_fallback PASSED [ 56%]
tests/test_rudp_core_units.py::test_header_size_and_packet_roundtrip PASSED [ 58%]
tests/test_rudp_core_units.py::test_every_single_bit_flip_detected_by_crc32 PASSED [ 60%]
tests/test_rudp_core_units.py::test_packet_validation_errors PASSED      [ 62%]
tests/test_rudp_core_units.py::test_nack_and_sack_payload_helpers PASSED [ 64%]
tests/test_rudp_core_units.py::test_rtt_estimator_jacobson_karels_karn_and_backoff PASSED [ 66%]
tests/test_rudp_core_units.py::test_selective_repeat_window_sack_nack_and_aimd PASSED [ 68%]
tests/test_rudp_core_units.py::test_reassembly_buffer_reversed_order_and_sha256 PASSED [ 70%]
tests/test_rudp_core_units.py::test_reassembly_buffer_checkpoint_resume_from_45_percent PASSED [ 72%]
tests/test_rudp_core_units.py::test_reassembly_buffer_detects_hash_mismatch PASSED [ 74%]
tests/test_rudp_core_units.py::test_priority_scheduler_strict_preemption_without_loss PASSED [ 76%]
tests/test_rudp_core_units.py::test_crypto_sha256_and_aes_gcm_tamper_detection PASSED [ 78%]
tests/test_rudp_transfer.py::test_real_udp_binary_file_transfer PASSED   [ 80%]
tests/test_rudp_transfer.py::test_real_udp_encrypted_aes_gcm_transfer PASSED [ 82%]
tests/test_rudp_transfer.py::test_priority_preemption_p0_over_p2 PASSED  [ 84%]
tests/test_rudp_transfer.py::test_auto_resume_checkpoint_mid_transfer PASSED [ 86%]
tests/test_rudp_transfer.py::test_empty_zero_byte_file_transfer PASSED   [ 88%]
tests/test_server_ui_smoke.py::test_get_local_lan_ip_valid_ipv4 PASSED   [ 90%]
tests/test_server_ui_smoke.py::test_app_cli_parser_and_launcher_imports PASSED [ 92%]
tests/test_server_ui_smoke.py::test_server_ui_all_five_views_and_network_lab_chaos_binding PASSED [ 94%]
tests/test_upgrade_features.py::test_smart_zlib_compression_with_aes_encryption PASSED [ 96%]
tests/test_upgrade_features.py::test_shared_sender_mission_subdirs_and_two_way_dispatch_file_mysql PASSED [ 98%]
tests/test_upgrade_features.py::test_ui_telemetry_chart_add_folder_and_dispatch_file_view PASSED [100%]

====================== 51 passed, 1 deselected in 23.22s ======================
```

---

## 4. Known Limits (Native UI & macOS)

- **Native UI Dialogs:** Kiểm thử tự động `test_async_native_picker_callbacks_and_cancel` kiểm chứng async handler, cancel/error handling và luồng Flet `1.1.4` qua mock `FilePicker`; hộp thoại OS native thực tế (Windows Explorer / macOS Finder) cần thao tác tay trên cửa sổ app đang chạy để xác nhận trực quan.
- **macOS:** Các lệnh kiểm thử trên được chạy trên Windows 11 (`win32`, Python `3.12.10`); chưa chạy trực tiếp trên macOS trong phiên này.
