<div align="center">

# 🛰️ FieldRelay — Priority Reliable UDP Field Data & Two-Way Dispatch System

**Hệ thống thu thập, truyền tải dữ liệu hiện trường & điều phối 2 chiều đa nền tảng chạy 100% trên Pure UDP (`socket.SOCK_DGRAM`)**

[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Transport](https://img.shields.io/badge/Transport-100%25%20Pure%20UDP-0EA5E9?style=for-the-badge&logo=cloudflare&logoColor=white)](#2-kiến-trúc-giao-thức-priority-rudp)
[![UI](https://img.shields.io/badge/UI-Flet%201.1.4%20Dark%20Command-10B981?style=for-the-badge&logo=flutter&logoColor=white)](#1-giao-diện-dark-command-center)
[![Database](https://img.shields.io/badge/MySQL-7%20Tables%203NF%20(Server--Only)-4479A1?style=for-the-badge&logo=mysql&logoColor=white)](#3-cài-đặt-đa-nền-tảng-windows--macos)
[![Security](https://img.shields.io/badge/Crypto-AES--256--GCM%20%2B%20SHA--256-F59E0B?style=for-the-badge&logo=letsencrypt&logoColor=white)](#2-kiến-trúc-giao-thức-priority-rudp)
[![Cross-OS](https://img.shields.io/badge/Cross--OS-Windows%20%E2%86%94%20macOS-8B5CF6?style=for-the-badge&logo=apple&logoColor=white)](#3-cài-đặt-đa-nền-tảng-windows--macos)

---

**FieldRelay** được thiết kế cho các kịch bản **mạng yếu, băng thông hạn chế, mất gói/đảo gói cao** (hiện trường cứu hộ, khảo sát drone, trạm quan trắc). Toàn bộ luồng truyền file media nặng (2 GB+), ảnh hiện trường, telemetry và lệnh chỉ đạo 2 chiều chạy hoàn toàn trên **Priority Reliable UDP (RUDP)** tự cài đặt từ `socket.SOCK_DGRAM` — **không dùng TCP/HTTP/FTP ngầm**.

[Giao Diện](#-1-giao-diện-dark-command-center) • [Kiến Trúc](#-2-kiến-trúc-giao-thức-priority-rudp) • [Benchmark](#-3-kết-quả-benchmark-thực-tế) • [Cài Đặt](#-4-cài-đặt-đa-nền-tảng-windows--macos) • [Kịch Bản Demo](#-6-kịch-bản-demo-5-phút-windows--macbook)

</div>

---

## ✨ Điểm Nổi Bật (Highlights)

| Tính năng | Mô tả kỹ thuật | Trạng thái |
| --- | --- | :---: |
| 🚀 **100% Pure UDP (`SOCK_DGRAM`)** | Giao thức Priority RUDP tự thiết kế với **Binary Header 30 bytes** (`!2sBBBBIIIHHII`) + `CRC32` + `MAX_PAYLOAD_SIZE = 1200B` (an toàn dưới MTU Wi-Fi/Hotspot). | ✅ |
| ⚡ **Strict Priority Preemption (P0–P3)** | **Fast Thumbnail First (P0)** và hồ sơ **CRITICAL (P0)** luôn vượt lên trước luồng **NORMAL (P2)** đang chạy qua 1 `PriorityScheduler` dùng chung, không làm hủy phiên P2. | ✅ |
| 🔄 **Auto-Resume Checkpoint** | Ghi random-access `.part` + `.meta` atomic; mất mạng/Pause giữa chừng tự khôi phục đúng các chunk còn thiếu, hỗ trợ Pause/Cancel riêng từng file. | ✅ |
| 🔐 **Compress-then-Encrypt & Integrity** | Nén `zlib` thông minh cho file văn bản/CSV/JSON + mã hóa **AES-256-GCM** (AAD gắn `transfer_id`, `seq_num`) + đối chiếu **SHA-256** streaming toàn file. | ✅ |
| 🧪 **User-Space Network Chaos Lab** | Mô phỏng trực tiếp **Packet Loss (0–50%)**, **Reorder (0–50%)**, **Jitter (0–500ms)**, **Bit Corruption (0–20%)** không cần quyền Admin/Root kèm **Live Telemetry Chart**. | ✅ |
| 🗄️ **Server-Only MySQL (3NF)** | Chỉ **Command Center (Server)** kết nối MySQL 7 bảng (`SQLAlchemy 2.0` + `PyMySQL`). **Field Station (Client)** hoàn toàn không cần cài MySQL. | ✅ |
| 📄 **Two-Way Dispatch & Reports** | Chỉ đạo 2 chiều qua UDP (Text + **Send Dispatch File** ngược Server → Client) và xuất báo cáo **PDF (ReportLab)** / **CSV (UTF-8-SIG)** chuẩn đẹp. | ✅ |

---

## 🖼️ 1. Giao Diện Dark Command Center

### 🧭 Mode Launcher — Chọn vai trò Server / Client trên cùng 1 codebase
![FieldRelay Mode Launcher](docs/screenshots/01_launcher.png)

### 🖥️ Command Center (Server) — Missions Review, Fast Thumbnail & Two-Way Dispatch
> Duyệt hồ sơ theo mức ưu tiên, xem trước ảnh **Fast Thumbnail First (P0)** tức thì, kiểm tra trạng thái **SHA-256 VERIFIED**, chat & gửi file chỉ đạo ngược xuống trạm, xuất PDF/CSV chỉ với 1 click.

![Command Center Missions](docs/screenshots/02_server_missions.png)

### ⚡ Command Center (Server) — Network Chaos Lab & Live Telemetry Chart
> Kéo thanh trượt mô phỏng mạng yếu theo thời gian thực và quan sát biểu đồ cột **24 ticks** (`Throughput #38BDF8`, `Reordered #F59E0B`, `Dropped/Corrupted #EF4444`).

![Network Chaos Lab](docs/screenshots/03_server_network_lab.png)

### 📦 Field Station (Client) — Mission Package Composer (No-MySQL)
> Chọn nhiều file / nguyên thư mục (`Pick Files`, `Pick Folder` async native), chụp ảnh **Live Webcam**, bật **AES-256-GCM**, **Fast Thumbnail First (P0)** và **Smart Compression (zlib)**.

![Field Station Composer](docs/screenshots/04_client_composer.png)

### 🚀 Field Station (Client) — Live Transfer Queue, ETA & Per-File Pause/Resume
> Theo dõi tiến độ toàn gói, `Verified X/Y`, `ETA` thực tế, huy hiệu `SHA-256 VERIFIED` ngay khi từng file hoàn tất và nút **Pause / Resume** độc lập từng file.

![Field Station Queue](docs/screenshots/05_client_queue.png)

---

## 🧠 2. Kiến Trúc & Giao Thức Priority RUDP

```mermaid
flowchart LR
    subgraph CLIENT["Field Station (Client — No MySQL)"]
        UI_C["Flet Client UI\n(Connect / Composer / Queue / Dispatch)"]
        SVC_C["FieldStationService\n(Shared RUDPSender + Dispatch Receiver)"]
        CHAOS_C["ChaosSocket (Optional)"]
    end

    subgraph UDP["100% Pure UDP (socket.SOCK_DGRAM)"]
        P9900["UDP 9900: Priority RUDP Data\n30B Header + CRC32 + SACK/NACK + AES-256-GCM"]
        P9901["UDP 9901: LAN Broadcast Discovery"]
        P9902["UDP 9902: Auth, Metadata, Heartbeat, 2-Way Dispatch"]
    end

    subgraph SERVER["Command Center (Server)"]
        SVC_S["CommandCenterService\n(RUDPReceiver + Idempotent Control)"]
        UI_S["Flet Server UI\n(Dashboard / Missions / Map / Stations / Chaos Lab)"]
        DB[("MySQL 8.0 / MariaDB\n7 Tables 3NF + bcrypt")]
        PDF["ReportLab PDF / CSV Export"]
    end

    UI_C --> SVC_C --> CHAOS_C
    CHAOS_C <-->|Pure UDP| P9900
    SVC_C <-->|Broadcast| P9901
    SVC_C <-->|Control| P9902
    P9900 <--> SVC_S
    P9901 <--> SVC_S
    P9902 <--> SVC_S
    SVC_S <--> DB
    SVC_S --> UI_S
    DB --> PDF
```

### Cấu Trúc Binary Header RUDP (`30 bytes` — `!2sBBBBIIIHHII`)

| Field | Size | Mô tả |
| --- | :---: | --- |
| `magic` | `2B` | `b"FR"` — nhận diện gói FieldRelay |
| `version` | `1B` | Phiên bản giao thức (`1`) |
| `pkt_type` | `1B` | `SYN`, `SYN_ACK`, `DATA`, `ACK`, `NACK`, `FIN`, `FIN_ACK`, `RESUME_REQ`, `RESUME_RES`, `CTRL_*`, `DISCOVERY_*` |
| `priority` | `1B` | `0 = CRITICAL (P0)`, `1 = HIGH (P1)`, `2 = NORMAL (P2)`, `3 = LOW (P3)` |
| `flags` | `1B` | `ENCRYPTED (0x01)`, `COMPRESSED (0x02)`, `DISPATCH_FILE (0x04)` |
| `transfer_id` | `4B` | ID phiên truyền 32-bit |
| `seq_num` | `4B` | Số thứ tự chunk (0-indexed) |
| `ack_num` | `4B` | Cumulative ACK |
| `window_size` | `2B` | Cửa sổ Selective Repeat hiện tại |
| `payload_len` | `2B` | Độ dài payload (`0..1200` bytes) |
| `timestamp_ms` | `4B` | Nhãn thời gian tính RTT (Jacobson/Karels + Karn's Algorithm) |
| `crc32` | `4B` | Checksum CRC32 phát hiện mọi bit-flip trên header & payload |

---

## 📊 3. Kết Quả Benchmark Thực Tế

> Đo thực tế trên Windows (`Python 3.12.10`, Pure UDP `127.0.0.1` + `ChaosSocket`, trích từ [docs/BENCHMARK.md](docs/BENCHMARK.md)).

| Kịch Bản | File Size | Loss / Reorder / Jitter / Corrupt | SHA-256 Match | Packets Sent | Retransmitted | Corrupted Caught | Avg Speed | Elapsed | Kết Quả |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1. Mạng sạch (Baseline)** | `5 MB` | `0% / 0% / 0ms / 0%` | **100%** | 4,370 | 0 | 0 | `2,061.19 KB/s` | `2.48s` | `PASS` |
| **2. Mạng yếu nhẹ** | `5 MB` | `10% / 15% / 30ms / 0%` | **100%** | 11,725 | 7,355 | 0 | `527.67 KB/s` | `9.70s` | `PASS` |
| **3. Mạng cực xấu** | `5 MB` | `25% / 30% / 80ms / 5%` | **100%** | 14,449 | 10,079 | 561 | `453.22 KB/s` | `11.30s` | `PASS` |
| **4. Kill & Auto-Resume** (`3929/8739`) | `10 MB` | `10% / 15% / 30ms / 0%` | **100%** | 13,416 | 8,606 | 0 | `1,083.25 KB/s` | `9.45s` | `PASS` |
| **5a. Preemption P0 `CRITICAL`** | `2 MB` | `10% / 15% / 30ms / 0%` | **100%** | 4,336 | 2,588 | 0 | `936.44 KB/s` | `2.19s` *(xong trước)* | `PASS` |
| **5b. Preemption P2 `NORMAL`** | `20 MB` | `10% / 15% / 30ms / 0%` | **100%** | 49,837 | 32,360 | 0 | `269.03 KB/s` | `76.12s` | `PASS` |

---

## 🛠️ 4. Cài Đặt Đa Nền Tảng (Windows ↔ macOS)

> **Lưu ý:** Chỉ máy **Command Center (Server)** cần MySQL. Máy **Field Station (Client)** chỉ cần Python `3.11`/`3.12` + `.venv`, **tuyệt đối không cần cài MySQL**.

### 🪟 Windows 10/11 (PowerShell)

```powershell
# 1. Tạo môi trường ảo Python 3.12 (hoặc 3.11)
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Cấu hình biến môi trường
Copy-Item .env.example .env

# 3. [CHỈ MÁY SERVER] Khởi chạy MySQL 8.0 bằng Docker (hoặc XAMPP) & init DB
docker compose up -d
.venv\Scripts\python.exe scripts/init_db.py

# 4. Kiểm tra Preflight & Chạy ứng dụng
.venv\Scripts\python.exe scripts/preflight_check.py --mode server   # (hoặc --mode client)
.venv\Scripts\python.exe app.py --mode server                      # (hoặc --mode client)
```

### 🍎 macOS Intel & Apple Silicon (zsh)

```bash
# 1. Tạo môi trường ảo Python 3.11 / 3.12
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

# 2. Cấu hình .env & kiểm tra Client (không cần MySQL)
cp .env.example .env
.venv/bin/python scripts/preflight_check.py --mode client
.venv/bin/python app.py --mode client
```

### 🔑 Tài Khoản Mẫu (Seed Data)
- `admin` / `Admin@123` (`ADMIN`)
- `commander` / `Cmd@123` (`COMMANDER`)
- `field01` / `Field@123` (`FIELD_AGENT`)

---

## 🔥 5. Tường Lửa UDP & Mạng Wi-Fi Trường Học (AP Isolation)

FieldRelay dùng 3 cổng UDP: **`9900`** (RUDP Data), **`9901`** (LAN Broadcast Discovery), **`9902`** (Control / Auth / Dispatch).

- **Windows Firewall (PowerShell Administrator):**
  ```powershell
  New-NetFirewallRule -DisplayName "FieldRelay UDP Ports" -Direction Inbound -Protocol UDP -LocalPort 9900,9901,9902 -Action Allow
  ```
- **macOS Firewall:** Vào *System Settings → Network → Firewall → Options...* và cho phép `Python` / `Terminal` nhận kết nối đến.
- **Wi-Fi có AP Isolation:** Bật **Mobile Hotspot** trên điện thoại cho cả 2 máy nối chung, hoặc nhập trực tiếp **Server LAN IP** (hiển thị trên Top Bar của Command Center) vào tab **Connect** của Client.

---

## 🎬 6. Kịch Bản Demo 5 Phút (Windows ↔ MacBook)

1. **Khởi chạy Server (0:00 – 0:45):** Mở `app.py --mode server`, xác nhận Top Bar hiện `MySQL: OK`, `UDP 9900 / 9901 / 9902` và **LAN IP**.
2. **Kết nối Client (0:45 – 1:30):** Trên máy thứ 2 mở `app.py --mode client`, bấm **Auto-Discover LAN Servers** → đăng nhập `field01` / `Field@123` → trạng thái chuyển `ONLINE`.
3. **Fast Thumbnail First & AES-256-GCM (1:30 – 2:30):** Chọn ảnh + file CSV + bật **AES-256-GCM** + **Smart Compression** → Server nhận ảnh Thumbnail `P0` gần như tức thì trước khi file gốc hoàn tất và khớp **SHA-256 VERIFIED**.
4. **Chaos Lab + Priority Preemption (2:30 – 3:45):** Bật **Network Lab** (`15% loss / 20% reorder / 45ms jitter`), gửi file nặng `NORMAL` rồi gửi tiếp `CRITICAL (P0)` → P0 vượt lên hoàn tất trước trong khi **Live Telemetry Chart** nhảy cột realtime.
5. **Two-Way Dispatch & Xuất PDF (3:45 – 5:00):** Server gửi tin nhắn + **Send Dispatch File** ngược về Client → bấm **Approve** & **Export PDF** xuất báo cáo hoàn chỉnh.

---

## 📁 Cấu Trúc Thư Mục

```text
FieldRelay/
├── app.py                     # Entry point (--mode server | client | launcher)
├── config/                    # Settings & .env loader
├── core/
│   ├── rudp/                  # Binary packet 30B, RTT, Selective Repeat, Reassembly, Scheduler, Transport
│   ├── chaos/                 # User-space ChaosSocket simulator
│   └── security/              # AES-256-GCM, SHA-256, bcrypt, path sanitization
├── database/                  # SQLAlchemy 2.0 models (7 bảng 3NF), schema.sql, seed.sql, repositories
├── services/                  # Discovery, Media/Thumbnail, ServerService, ClientService (No-MySQL), ReportLab PDF
├── ui/
│   ├── server/                # Command Center (Dashboard, Missions, Map, Stations, Network Lab)
│   └── client/                # Field Station (Connect, Composer, Queue, Dispatch)
├── scripts/                   # init_db.py, preflight_check.py, benchmark_rudp.py
├── tests/                     # 52 automated unit, integration, chaos, MySQL & UI regression tests
└── docs/                      # Architecture, Roadmap, Benchmark, Security Audit & Screenshots
```
