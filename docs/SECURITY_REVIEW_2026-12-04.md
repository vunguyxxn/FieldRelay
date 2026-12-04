# Security review — FieldRelay (2026-12-04)

## Phạm vi và kết luận

Chat A đọc mã control/RUDP/crypto/repository và chạy một kiểm tra UDP thật trên Server cô lập ở 127.0.0.1, cổng ephemeral, dữ liệu giả lập trong TemporaryDirectory. Không capture traffic người dùng, không thử tải nặng, không thao tác database người dùng. Đây là audit giới hạn, không phải penetration test toàn diện.

**Kết luận: Chưa đạt mức dùng production hoặc mạng không tin cậy.** TASK-012 sửa ổn định demo và validation nhỏ; không được diễn giải suite test PASS thành xác nhận bảo mật end-to-end.

## Những điểm đã có

- File SHA-256 streaming, AES-256-GCM có random 12-byte nonce và AAD (transfer_id, seq).
- Password trong MySQL dùng bcrypt; kiểm tra user active trước đăng nhập.
- Tên file/subdir được sanitize; Client không import trực tiếp MySQL.
- Header CRC32 bắt lỗi truyền; CRC32 không thay thế MAC/chữ ký.

## Finding S1 — Credentials và khóa truyền rõ (High)

Nguồn: FieldStationService.connect_and_authenticate/_send_control_request và CommandCenterService._op_auth/_send_ctrl_reply. AUTH_REQ có username/password JSON trong payload RUDPPacket không AEAD; AUTH response chứa session_token và aes_key_hex nếu server có khóa. Vì vậy AES mã hóa file không bảo vệ được trước đối tượng quan sát control traffic. Chưa chạy capture packet trong audit này; kết luận dựa trên đọc luồng serialize/sendto trực tiếp. Không lưu giá trị password/token/key vào report.

Hướng sửa riêng: handshake có xác thực server (khóa server được pin hoặc PSK được provision ngoài băng), derive khóa control/file theo session bằng HKDF, AEAD bảo vệ control cả hai chiều, không gửi raw file key trong ACK. Không dùng DH không xác thực để tuyên bố chống MITM. Phải có test wrong-key/tamper/replay/reconnect/downgrade, UDP thật.

## Finding S2 — Data receiver không ràng buộc admission (High, chạy thật)

CommandCenterService.start tạo RUDPReceiver chỉ với callback khi hoàn tất; _handle_syn không kiểm tra registry/session trước khi tạo buffer và nhận file. Callback _on_rudp_file_received không ngăn file lạ đã ghi xuống đĩa.

Lệnh inline Python audit: tạo CommandCenterService(host='127.0.0.1', rudp_port=0, discovery_port=0, control_port=0) trong TemporaryDirectory; RUDPSender.send_file gửi file giả lập 36 bytes vào subdir AUDIT-ISOLATED, không gọi auth hay FILE_REGISTER. Exit code 0; stdout:

```text
NO_AUTH_OR_FILE_REGISTER_USED=True
SERVER_SESSION_COUNT= 0
UNREGISTERED_FILE_RECEIVED= True
SHA256_MATCH= True
TRANSFER_VERIFIED= True
```

Hướng sửa riêng: receiver admission hook/capability trước SYN allocation, bind UID/filename/size/hash/subdir/encryption policy với đăng ký file của session và station, authenticated packet MAC/capability thay vì chỉ allowlist IP. Áp dụng tương tự chiều Server -> Client.

## Finding S3 — Session, quyền sở hữu, replay/source binding chưa đủ (High, static)

- _sessions token lookup không có TTL/logout revoke hoặc ràng buộc authenticated peer; heartbeat cũng dùng bearer token.
- FILE_REGISTER không nhận sess để kiểm tra mission owner; TRANSFER_REPORT nhận sess nhưng không kiểm tra quyền sở hữu transfer; CHAT_SEND tìm mission bằng code mà chưa enforce owner/role theo station.
- _reply_cache được key bởi req_id toàn cục, trả cache trước auth. Idempotency phục vụ retry không phải authenticated replay protection.
- Client _control_recv_loop và _handle_server_dispatch chưa xác thực nguồn/MAC; sender/receiver ACK/data source chưa được bind an toàn.

Cần test hai station độc lập, expired/revoked token, replay khác peer/session, forged dispatch/ACK. Không chạy khai thác với dữ liệu demo hiện có.

## Finding S4 — Validation và giới hạn tài nguyên (High, static)

Baseline trước TASK-012: transfer_uid từ SYN được ghép thẳng vào tên .part/.meta; required metadata/int conversion chưa được chặn đầy đủ; total_chunks ảnh hưởng bitmap allocation; zlib.decompress không giới hạn output. MAX_FILE_SIZE_MB được Client kiểm tra nhưng receiver cần enforce độc lập. Chat A đã giao Chat B vá validation nhỏ tương thích trong TASK-012; trạng thái cuối xem REVIEW_REPORT/TASK_REPORT.

Cần tiếp tục giới hạn active sessions, per-peer/global bytes/checkpoints, timeout/eviction, bounded replay cache/TTL và login rate limit. Không chứng minh bằng stress test và không đánh giá khả năng chịu DoS trong audit này.

## Thứ tự nâng cấp tiếp theo

1. Chốt TASK-012 với UI/regression/validation thật; ghi rõ các finding S1-S3 còn mở.
2. TASK bảo mật riêng: threat model, provisioning và handshake AEAD UDP có server authentication; admission + owner checks, replay/TTL/source binding, negative integration tests.
3. Kiểm chứng Windows/macOS hai máy thật, firewall/hotspot và reconnect. Hiện chưa có bằng chứng chạy macOS trong phiên này.

Không sửa schema/seed, không thay header30B, không dùng TCP/HTTP thay transport trong các đề xuất trên.
