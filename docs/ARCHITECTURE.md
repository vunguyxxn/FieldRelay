# ARCHITECTURE — FieldRelay

Đặc tả kiến trúc chuẩn cho **FieldRelay — Hệ thống Thu thập & Điều phối Dữ liệu Hiện trường qua Priority Reliable UDP**.

---

## 1. Kiến Trúc Tổng Thể (System Overview)

```
+--------------------------------------------+          Priority RUDP (UDP SOCK_DGRAM)          +---------------------------------------------+
|         FIELD STATION (CLIENT)             | <==============================================> |         COMMAND CENTER (SERVER)             |
|       Windows 10/11 or macOS               |   [LAN Discovery | Auth | Priority DATA/ACK/NACK |       macOS or Windows 10/11                |
|                                            |    Fast Thumbnail | AES-256-GCM | Two-way Cmd]   |                                             |
|  - Flet Client UI (No MySQL required)      |                                                  |  - Flet Dark Command Center UI              |
|  - Mission Composer (File/Folder/Webcam)   |         Optional Network Chaos Simulator         |  - Multi-Client RUDP Server Engine          |
|  - Priority Queue & Resume Checkpoint      |         (Loss / Reorder / Jitter / Corrupt)      |  - Out-of-Order Reassembly + SHA-256 Verify |
|  - Pure UDP Socket (SOCK_DGRAM)            |                                                  |  - SQLAlchemy 2.0 + PyMySQL --> MySQL 8.0   |
+--------------------------------------------+                                                  +---------------------------------------------+
```

### Nguyên Tắc Tách Lớp (Strict Layer Separation)
1. **`core/rudp/`**: Giao thức Priority RUDP thuần túy trên `socket.SOCK_DGRAM`. **Tuyệt đối không** import `flet`, `sqlalchemy`, hay bất kỳ thư viện UI/DB nào.
2. **`core/chaos/`**: Lớp bọc giả lập đường truyền xấu (Loss, Reorder, Latency/Jitter, Bit Corruption) nằm ngay giữa RUDP engine và UDP socket, không cần quyền Admin/Root.
3. **`core/security/`**: AES-256-GCM encryption/decryption, SHA-256 streaming hash, bcrypt password hashing.
4. **`database/`**: Schema SQL, Seed SQL, SQLAlchemy 2.0 ORM Models, Engine/Session factory và Repository layer. **Chỉ Server sử dụng.**
5. **`services/`**: Nghiệp vụ Server & Client (LAN Discovery, Auth, Mission Packaging, Fast Thumbnail First, Two-Way Dispatch, PDF/CSV Report Export).
6. **`ui/`**: Giao diện `Flet` đa nền tảng với 2 chế độ **Command Center (Server)** và **Field Station (Client)** trong cùng 1 ứng dụng. Mọi I/O mạng/DB chạy nền (`threading`/`asyncio`), không bao giờ block UI thread.

---

## 2. Cấu Trúc Thư Mục Dự Án

```text
FieldRelay/
├── AGENTS.md
├── README.md
├── requirements.txt
├── docker-compose.yml
├── .env.example
├── .gitignore
├── app.py                          # Entry point (chọn chế độ Server / Client)
├── config/
│   ├── __init__.py
│   └── settings.py                 # Load .env, đường dẫn pathlib.Path chuẩn cross-OS
├── core/
│   ├── __init__.py
│   ├── rudp/
│   │   ├── __init__.py
│   │   ├── constants.py            # Magic, PacketType, Priority, Flags, MTU limits
│   │   ├── packet.py               # 30-byte Binary Header pack/unpack + CRC32
│   │   ├── rtt.py                  # Jacobson/Karels Dynamic RTO + Karn's Algorithm
│   │   ├── window.py               # Selective Repeat Window + AIMD Adaptive Control
│   │   ├── reassembly.py           # Out-of-order Buffer + Checkpoint (.part + .meta)
│   │   ├── scheduler.py            # Priority Scheduler (Strict Priority P0 -> P3)
│   │   └── transport.py            # Reliable UDP Sender / Receiver State Machine
│   ├── chaos/
│   │   ├── __init__.py
│   │   └── simulator.py            # ChaosSocket wrapper (Drop/Reorder/Jitter/Corrupt)
│   └── security/
│       ├── __init__.py
│       ├── crypto.py               # AES-256-GCM + SHA-256 streaming
│       └── auth.py                 # bcrypt password hash & verify
├── database/
│   ├── __init__.py
│   ├── schema.sql                  # DDL 7 bảng chuẩn 3NF (InnoDB, utf8mb4)
│   ├── seed.sql                    # Dữ liệu mẫu (admin, operator, field user, stations)
│   ├── session.py                  # SQLAlchemy 2.0 Engine (pool_pre_ping) & SessionLocal
│   ├── models.py                   # 7 ORM Models ánh xạ 1-1 với schema.sql
│   └── repositories/
│       ├── __init__.py
│       ├── user_repo.py
│       ├── station_repo.py
│       ├── mission_repo.py
│       ├── transfer_repo.py
│       └── audit_repo.py
├── services/
│   ├── __init__.py
│   ├── discovery.py                # UDP Broadcast LAN Discovery + Manual IP fallback
│   ├── media.py                    # Fast Thumbnail First (Pillow) + Webcam (OpenCV)
│   ├── server_service.py           # Multi-client Command Center orchestrator
│   ├── client_service.py           # Field Station orchestrator
│   └── report_service.py           # PDF (ReportLab) & CSV export từ MySQL
├── ui/
│   ├── __init__.py
│   ├── theme.py                    # Dark Command Center palette & typography
│   ├── launcher.py                 # Mode selector (Server / Client)
│   ├── server/                     # Command Center views (Dashboard, Missions, Map, Lab)
│   └── client/                     # Field Station views (Connect, Composer, Queue, Chat)
├── scripts/
│   ├── init_db.py                  # Chạy schema.sql + seed.sql bằng PyMySQL (cross-OS)
│   └── benchmark_rudp.py           # Benchmark ma trận mạng yếu (Phase 03)
├── storage/                        # Runtime storage (ignored by git)
│   ├── server_uploads/             # File nhận hoàn chỉnh + thumbnails
│   ├── checkpoints/                # .part & .meta auto-resume
│   └── exports/                    # PDF / CSV xuất ra
├── tests/
│   ├── conftest.py
│   ├── test_db_foundation.py       # Phase 01: Schema, CRUD, FK, bcrypt
│   ├── test_rudp_packet.py         # Phase 02
│   ├── test_rudp_transfer.py       # Phase 02
│   └── test_chaos_matrix.py        # Phase 03
└── docs/
    ├── PROJECT_STATE.md
    ├── ROADMAP.md
    ├── ARCHITECTURE.md
    ├── ACTIVE_TASK.md
    ├── TASK_REPORT.md
    ├── REVIEW_REPORT.md
    ├── BENCHMARK.md
    ├── DECISIONS.md
    ├── KNOWN_ISSUES.md
    └── HANDOFF.md
```

---

## 3. Đặc Tả Giao Thức Priority RUDP (Binary Protocol)

### 3.1. Kích Thước Gói & Chống Phân Mảnh (MTU Safety)
- **Header Size:** Cố định **30 bytes**, Network Byte Order (Big-Endian, `struct` prefix `!`).
- **Max Payload Size:** **1200 bytes** (`MAX_PAYLOAD_SIZE = 1200`).
- **Max UDP Datagram:** `30 + 1200 = 1230 bytes` (+ 20B IPv4 + 8B UDP = `1258 bytes`), an toàn dưới MTU Ethernet (1500B) và PPPoE/VPN/Hotspot (1400B).

### 3.2. Cấu Trúc Binary Header (`!2sBBBBIIIHHII` — 30 Bytes)

| Offset | Size | Field | Type (`struct`) | Mô Tả |
| --- | --- | --- | --- | --- |
| 0 | 2 | `magic` | `2s` | Hằng số `b"FR"` (`0x46 0x52`) nhận diện gói FieldRelay. |
| 2 | 1 | `version` | `B` (uint8) | Phiên bản giao thức, hiện tại `1`. |
| 3 | 1 | `pkt_type` | `B` (uint8) | Loại gói tin (xem bảng 3.3). |
| 4 | 1 | `priority` | `B` (uint8) | Mức ưu tiên: `0`=CRITICAL/THUMBNAIL, `1`=HIGH, `2`=NORMAL, `3`=LOW. |
| 5 | 1 | `flags` | `B` (uint8) | Bitmask cờ điều khiển (xem bảng 3.4). |
| 6 | 4 | `transfer_id` | `I` (uint32) | Định danh phiên truyền ngắn (ánh xạ `transfer_uid` UUID). |
| 10 | 4 | `seq_num` | `I` (uint32) | Số thứ tự chunk/gói (0-based, tăng dần theo từng chunk). |
| 14 | 4 | `ack_num` | `I` (uint32) | Cumulative ACK: số thứ tự chunk kế tiếp đang kỳ vọng nhận. |
| 18 | 2 | `window_size` | `H` (uint16) | Receiver advertised window (số gói còn chứa được trong buffer). |
| 20 | 2 | `payload_len` | `H` (uint16) | Độ dài thực tế của `payload` (0..1200 bytes). |
| 22 | 4 | `timestamp_ms` | `I` (uint32) | Timestamp monotonic (ms mod 2^32) để đo RTT. |
| 26 | 4 | `crc32` | `I` (uint32) | `zlib.crc32(header_with_zero_crc + payload) & 0xFFFFFFFF`. |

### 3.3. Bảng Mã `pkt_type`

| Mã | Tên | Hướng | Mô Tả |
| --- | --- | --- | --- |
| `0x01` | `SYN` | C → S | Khởi tạo phiên / Xác thực / Khai báo metadata file (`transfer_uid`, `file_size`, `total_chunks`, `sha256`). |
| `0x02` | `SYN_ACK` | S → C | Chấp nhận phiên + gán `transfer_id` + thông tin resume (nếu đã có checkpoint). |
| `0x03` | `DATA` | C ↔ S | Mang chunk dữ liệu file, thumbnail hoặc file dispatch. |
| `0x04` | `ACK` | C ↔ S | Cumulative ACK (`ack_num`) + optional Selective ACK bitmap trong payload. |
| `0x05` | `NACK` | C ↔ S | Danh sách `seq_num` bị thiếu (mảng uint32 `!I`) để kích hoạt Fast Retransmit. |
| `0x06` | `FIN` | C ↔ S | Báo đã gửi xong toàn bộ chunk, yêu cầu đối chiếu SHA-256. |
| `0x07` | `FIN_ACK` | C ↔ S | Xác nhận SHA-256 khớp (`status=0`) hoặc báo lỗi lệch hash (`status!=0`). |
| `0x08` | `HEARTBEAT` | C ↔ S | Giữ kết nối & cập nhật `stations.last_seen_at` / `status=ONLINE`. |
| `0x09` | `DISPATCH` | S ↔ C | Tin nhắn chỉ đạo hai chiều (đồng bộ vào `mission_messages`). |
| `0x0A` | `DISCOVERY_REQ` | C → LAN | UDP Broadcast tìm Command Center trong mạng LAN. |
| `0x0B` | `DISCOVERY_RES` | S → C | Server phản hồi tên trạm trung tâm, IP, UDP port. |
| `0x0C` | `RESUME_REQ` | C → S | Yêu cầu kiểm tra checkpoint theo `transfer_uid`. |
| `0x0D` | `RESUME_RES` | S → C | Trả về bitmap / danh sách các chunk đã nhận hợp lệ. |
| `0x0E` | `ERROR` | C ↔ S | Báo lỗi xác thực, phiên không hợp lệ hoặc từ chối gói. |

### 3.4. Bitmask `flags`
- `0x01` `FLAG_ENCRYPTED`: Payload được mã hóa AES-256-GCM.
- `0x02` `FLAG_COMPRESSED`: Payload đã nén zlib trước khi mã hóa.
- `0x04` `FLAG_THUMBNAIL`: Gói thuộc luồng Fast Thumbnail First (luôn Priority 0).
- `0x08` `FLAG_RETRANSMIT`: Gói gửi lại (bỏ qua mẫu RTT theo Karn's Algorithm).
- `0x10` `FLAG_DISPATCH_FILE`: File gửi ngược từ Server → Client.
- `0x20` `FLAG_HAS_SACK`: Gói `ACK` có kèm Selective ACK bitmap trong payload.

### 3.5. Cơ Chế Đảm Bảo Độ Tin Cậy
1. **CRC32 Per-Packet:** Mọi gói đến đều được kiểm tra `magic`, `version`, `payload_len == len(payload)` và `crc32`. Sai lệch → loại bỏ ngay lập tức, tăng counter `packets_corrupted`.
2. **Selective Repeat + Out-of-Order Buffer:** Bên nhận lưu các gói đến sớm (`seq_num > expected_seq`) vào buffer theo `seq_num`, ghi tuần tự vào file `.part` khi có chuỗi liên tiếp (hoặc ghi random-access theo `seq_num * chunk_size` kèm bitmap chunk đã nhận trong `.meta`).
3. **Dynamic RTO (Jacobson/Karels):**
   - `SRTT = (1 - 1/8) * SRTT + (1/8) * R`
   - `RTTVAR = (1 - 1/4) * RTTVAR + (1/4) * |SRTT - R|`
   - `RTO = clamp(SRTT + 4 * RTTVAR, 80ms, 3000ms)`
   - Áp dụng **Karn's Algorithm**: không cập nhật `SRTT` từ gói có `FLAG_RETRANSMIT`; timeout liên tiếp áp dụng exponential backoff (`RTO *= 2`, max `3000ms`).
4. **Priority Preemption:** Sender duy trì hàng đợi ưu tiên 4 mức (`0..3`). Khi có gói mức `0` (CRITICAL/THUMBNAIL), scheduler ưu tiên cấp slot cửa sổ gửi cho mức `0` trước, tạm nhường băng thông từ mức `2`/`3` mà không hủy phiên đang truyền dở.
5. **Adaptive Window (AIMD):** Tăng tuyến tính (`+1` mỗi RTT sạch) khi loss < 2%; giảm nhân (`max(min_win, int(cwnd * 0.7))`) khi phát hiện loss/timeout cao.
6. **End-to-End SHA-256 & Auto-Resume:** Trước khi đổi tên `.part` thành file chính thức, Server tính SHA-256 toàn file và so khớp `sha256_expected`. Nếu rớt mạng giữa chừng, `.part` + `.meta` (lưu `transfer_uid`, `total_chunks`, `received_bitmap`, `sha256_expected`) cho phép resume chỉ gửi lại các chunk chưa có trong bitmap.

---

## 4. Đặc Tả Cơ Sở Dữ Liệu MySQL (7 Bảng Chuẩn 3NF)

- **Engine:** `InnoDB`
- **Charset / Collation:** `utf8mb4` / `utf8mb4_unicode_ci`
- **Tính tương thích:** Chuẩn SQL chạy sạch trên **MySQL 8.0+** (Docker/Native) và **MariaDB 10.4+** (XAMPP dự phòng).

### 4.1. Sơ Đồ Quan Hệ (ERD)

```mermaid
erDiagram
    users ||--o{ missions : creates
    stations ||--o{ missions : submits
    missions ||--o{ mission_files : contains
    mission_files ||--o{ transfer_sessions : tracks
    missions ||--o{ mission_messages : has
    users ||--o{ mission_messages : sends
    users ||--o{ audit_logs : performs
    stations ||--o{ audit_logs : involves

    users {
        BIGINT id PK
        VARCHAR username UK
        VARCHAR password_hash
        VARCHAR full_name
        ENUM role
        TINYINT is_active
        DATETIME created_at
    }
    stations {
        BIGINT id PK
        VARCHAR station_code UK
        VARCHAR station_name
        VARCHAR os_platform
        VARCHAR last_ip
        ENUM status
        DATETIME last_seen_at
    }
    missions {
        BIGINT id PK
        VARCHAR mission_code UK
        BIGINT station_id FK
        BIGINT user_id FK
        VARCHAR title
        VARCHAR category
        VARCHAR location
        DECIMAL latitude
        DECIMAL longitude
        ENUM priority
        ENUM status
        TEXT description
        TEXT command_note
        DATETIME created_at
        DATETIME updated_at
    }
    mission_files {
        BIGINT id PK
        BIGINT mission_id FK
        ENUM file_role
        VARCHAR original_name
        VARCHAR stored_path
        BIGINT file_size
        VARCHAR mime_type
        CHAR sha256_expected
        CHAR sha256_actual
        TINYINT is_verified
        INT total_chunks
        INT received_chunks
    }
    transfer_sessions {
        BIGINT id PK
        BIGINT file_id FK
        CHAR transfer_uid UK
        ENUM direction
        DATETIME started_at
        DATETIME completed_at
        INT packets_sent
        INT packets_lost
        INT packets_retransmitted
        INT packets_out_of_order
        INT packets_corrupted
        DECIMAL avg_rtt_ms
        DECIMAL avg_speed_kbps
        DECIMAL simulated_loss_pct
        DECIMAL simulated_reorder_pct
        ENUM result
    }
    mission_messages {
        BIGINT id PK
        BIGINT mission_id FK
        BIGINT sender_user_id FK
        ENUM sender_role
        TEXT content
        DATETIME created_at
    }
    audit_logs {
        BIGINT id PK
        BIGINT user_id FK
        BIGINT station_id FK
        VARCHAR action
        TEXT detail
        DATETIME created_at
    }
```

### 4.2. Chi Tiết 7 Bảng & Ràng Buộc

1. **`users`**
   - `id` `BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY`
   - `username` `VARCHAR(64) NOT NULL UNIQUE`
   - `password_hash` `VARCHAR(255) NOT NULL` (bcrypt hash, tuyệt đối không plaintext)
   - `full_name` `VARCHAR(128) NOT NULL`
   - `role` `ENUM('ADMIN', 'COMMANDER', 'FIELD_AGENT') NOT NULL DEFAULT 'FIELD_AGENT'`
   - `is_active` `TINYINT(1) NOT NULL DEFAULT 1`
   - `created_at` `DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)`

2. **`stations`**
   - `id` `BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY`
   - `station_code` `VARCHAR(32) NOT NULL UNIQUE` (VD: `ST-WIN-01`, `ST-MAC-01`)
   - `station_name` `VARCHAR(128) NOT NULL`
   - `os_platform` `VARCHAR(64) NOT NULL` (VD: `Windows 11`, `macOS 15`)
   - `last_ip` `VARCHAR(45) NULL` (hỗ trợ IPv4/IPv6)
   - `status` `ENUM('ONLINE', 'OFFLINE', 'TRANSFERRING') NOT NULL DEFAULT 'OFFLINE'`
   - `last_seen_at` `DATETIME(3) NULL`

3. **`missions`**
   - `id` `BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY`
   - `mission_code` `VARCHAR(32) NOT NULL UNIQUE` (VD: `MSN-20261202-0001`)
   - `station_id` `BIGINT UNSIGNED NOT NULL` → FK `stations(id)` `ON DELETE RESTRICT`
   - `user_id` `BIGINT UNSIGNED NOT NULL` → FK `users(id)` `ON DELETE RESTRICT`
   - `title` `VARCHAR(200) NOT NULL`
   - `category` `VARCHAR(64) NOT NULL` (VD: `RESCUE`, `SURVEY`, `INFRASTRUCTURE`, `INCIDENT`, `MEDIA`)
   - `location` `VARCHAR(200) NULL`
   - `latitude` `DECIMAL(9, 6) NULL`
   - `longitude` `DECIMAL(9, 6) NULL`
   - `priority` `ENUM('CRITICAL', 'HIGH', 'NORMAL', 'LOW') NOT NULL DEFAULT 'NORMAL'`
   - `status` `ENUM('RECEIVING', 'PENDING_REVIEW', 'APPROVED', 'DISPATCHED', 'REJECTED', 'FAILED') NOT NULL DEFAULT 'RECEIVING'`
   - `description` `TEXT NULL`
   - `command_note` `TEXT NULL`
   - `created_at` `DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)`
   - `updated_at` `DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)`
   - Indexes: `(priority, status, created_at)`, `(station_id)`, `(user_id)`

4. **`mission_files`**
   - `id` `BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY`
   - `mission_id` `BIGINT UNSIGNED NOT NULL` → FK `missions(id)` `ON DELETE CASCADE`
   - `file_role` `ENUM('ORIGINAL', 'THUMBNAIL', 'DISPATCH') NOT NULL DEFAULT 'ORIGINAL'`
   - `original_name` `VARCHAR(255) NOT NULL`
   - `stored_path` `VARCHAR(512) NOT NULL` (lưu relative path chuẩn POSIX `/`, ghép bằng `pathlib.Path`)
   - `file_size` `BIGINT UNSIGNED NOT NULL DEFAULT 0`
   - `mime_type` `VARCHAR(128) NOT NULL DEFAULT 'application/octet-stream'`
   - `sha256_expected` `CHAR(64) NOT NULL`
   - `sha256_actual` `CHAR(64) NULL`
   - `is_verified` `TINYINT(1) NOT NULL DEFAULT 0`
   - `total_chunks` `INT UNSIGNED NOT NULL DEFAULT 0`
   - `received_chunks` `INT UNSIGNED NOT NULL DEFAULT 0`
   - Indexes: `(mission_id, file_role)`, `(is_verified)`

5. **`transfer_sessions`**
   - `id` `BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY`
   - `file_id` `BIGINT UNSIGNED NOT NULL` → FK `mission_files(id)` `ON DELETE CASCADE`
   - `transfer_uid` `CHAR(36) NOT NULL UNIQUE` (UUIDv4)
   - `direction` `ENUM('CLIENT_TO_SERVER', 'SERVER_TO_CLIENT') NOT NULL DEFAULT 'CLIENT_TO_SERVER'`
   - `started_at` `DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)`
   - `completed_at` `DATETIME(3) NULL`
   - `packets_sent` `INT UNSIGNED NOT NULL DEFAULT 0`
   - `packets_lost` `INT UNSIGNED NOT NULL DEFAULT 0`
   - `packets_retransmitted` `INT UNSIGNED NOT NULL DEFAULT 0`
   - `packets_out_of_order` `INT UNSIGNED NOT NULL DEFAULT 0`
   - `packets_corrupted` `INT UNSIGNED NOT NULL DEFAULT 0`
   - `avg_rtt_ms` `DECIMAL(10, 2) NOT NULL DEFAULT 0.00`
   - `avg_speed_kbps` `DECIMAL(12, 2) NOT NULL DEFAULT 0.00`
   - `simulated_loss_pct` `DECIMAL(5, 2) NOT NULL DEFAULT 0.00`
   - `simulated_reorder_pct` `DECIMAL(5, 2) NOT NULL DEFAULT 0.00`
   - `result` `ENUM('IN_PROGRESS', 'COMPLETED', 'PAUSED', 'FAILED', 'HASH_MISMATCH') NOT NULL DEFAULT 'IN_PROGRESS'`
   - Indexes: `(file_id)`, `(result, started_at)`

6. **`mission_messages`**
   - `id` `BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY`
   - `mission_id` `BIGINT UNSIGNED NOT NULL` → FK `missions(id)` `ON DELETE CASCADE`
   - `sender_user_id` `BIGINT UNSIGNED NOT NULL` → FK `users(id)` `ON DELETE RESTRICT`
   - `sender_role` `ENUM('COMMAND_CENTER', 'FIELD_STATION') NOT NULL`
   - `content` `TEXT NOT NULL`
   - `created_at` `DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)`
   - Indexes: `(mission_id, created_at)`

7. **`audit_logs`**
   - `id` `BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY`
   - `user_id` `BIGINT UNSIGNED NULL` → FK `users(id)` `ON DELETE SET NULL`
   - `station_id` `BIGINT UNSIGNED NULL` → FK `stations(id)` `ON DELETE SET NULL`
   - `action` `VARCHAR(64) NOT NULL` (VD: `LOGIN_SUCCESS`, `MISSION_CREATED`, `TRANSFER_VERIFIED`, `REPORT_EXPORTED`)
   - `detail` `TEXT NULL`
   - `created_at` `DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)`
   - Indexes: `(created_at)`, `(action)`, `(user_id)`, `(station_id)`

---

## 5. Yêu Cầu Đa Nền Tảng (Windows ↔ macOS)

1. **Đường dẫn:** Toàn bộ code dùng `pathlib.Path`. Đường dẫn lưu trong cột `mission_files.stored_path` luôn là đường dẫn tương đối kiểu POSIX (`missions/MSN-xxx/file.jpg`).
2. **Sanitize tên file:** Loại bỏ/thay thế ký tự cấm trên Windows/macOS (`< > : " / \ | ? *` và control chars) trước khi ghi đĩa.
3. **Cổng mạng mặc định:**
   - RUDP Data/Control Port: `UDP 9900` (cấu hình được qua `.env`).
   - LAN Discovery Broadcast Port: `UDP 9901` (cấu hình được qua `.env`).
   - MySQL Port (chỉ trên máy Server): `TCP 3306`.
4. **Socket Buffer:** Đặt `SO_RCVBUF` và `SO_SNDBUF` (VD: `2 * 1024 * 1024` bytes) kèm `try/except OSError` để không lỗi nếu macOS giới hạn `kern.ipc.maxsockbuf`.
