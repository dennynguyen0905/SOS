# 🚨 SOSAlert - Bank Robbery Detection System

Hệ thống phát hiện và cảnh báo hành vi cướp ngân hàng theo kiến trúc microservice.

## Kiến trúc hệ thống

```
┌─────────────────────────────────────────────────────────────────────┐
│                        SOSAlert System                               │
│                                                                      │
│  ┌──────────────────────────┐    ┌───────────────────────────────┐  │
│  │   SOS-Camera (Edge)      │    │   SOS-Monitor (Command Center) │  │
│  │  ┌────────────────────┐  │    │  ┌─────────────────────────┐  │  │
│  │  │ FastAPI Backend    │  │    │  │ FastAPI Backend          │  │  │
│  │  │ - RTSP Consumer   │  │    │  │ - Webhook API            │  │  │
│  │  │ - YOLOv8 AI       │  │    │  │ - Dashboard API          │  │  │
│  │  │ - Score Engine    │──┼────┼─▶│ - Camera Management      │  │  │
│  │  │ - Alert Manager   │  │    │  │ - User Auth (JWT)        │  │  │
│  │  │ - Stream Token    │  │    │  └─────────────────────────┘  │  │
│  │  └────────────────────┘  │    │  ┌─────────────────────────┐  │  │
│  │  ┌────────────────────┐  │    │  │ Vue.js Frontend          │  │  │
│  │  │ Vue.js Frontend    │  │    │  │ - Dashboard              │  │  │
│  │  │ - Live Stream      │  │    │  │ - MapLibre GL Map        │  │  │
│  │  │ - AI Overlay       │  │    │  │ - Alert Modal            │  │  │
│  │  │ - Score Display    │  │    │  │ - User Management        │  │  │
│  │  └────────────────────┘  │    │  └─────────────────────────┘  │  │
│  └──────────────────────────┘    └───────────────────────────────┘  │
│                                                                      │
│  RTSP Camera: rtsp://localhost:8554/stream                           │
└─────────────────────────────────────────────────────────────────────┘
```

## Cấu trúc thư mục

```
SOSAlert/
├── SOS-Camera/              # Edge Camera Service
│   ├── backend/             # FastAPI backend
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── ai_engine.py     # YOLOv8 + Audio analysis
│   │   ├── score_engine.py  # Behavior scoring
│   │   ├── alert_manager.py # Alert & webhook caller
│   │   ├── stream_manager.py# RTSP stream handler
│   │   └── requirements.txt
│   ├── frontend/            # Vue.js frontend
│   │   ├── src/
│   │   └── ...
│   └── docker-compose.yml
├── SOS-Monitor/             # Command Center Service
│   ├── backend/             # FastAPI backend
│   │   ├── main.py
│   │   ├── models.py
│   │   ├── auth.py          # JWT auth + RBAC
│   │   ├── webhook.py       # Webhook receiver
│   │   └── requirements.txt
│   ├── frontend/            # Vue.js frontend
│   │   ├── src/
│   │   └── ...
│   └── docker-compose.yml
└── README.md
```

## Cài đặt & Chạy

### 🐳 Chạy với Docker (Khuyến nghị - Nhanh nhất & Tự động hoá toàn bộ)

Hệ thống đã được đóng gói hoàn chỉnh bằng Docker & Docker Compose:
- **Tự động cấu hình:** PostgreSQL 16, Redis 7, RTSP Streaming (MediaMTX), 2 backend FastAPI, 2 frontend Nginx.
- **Không cần cài đặt thủ công:** Python, OpenCV, FFmpeg, Node.js trên máy host.

#### 1. Khởi động toàn bộ hệ thống bằng script:
```bash
# Khởi động (tự động nhận diện IP LAN của máy, fallback về localhost nếu offline):
./docker-start.sh

# Hoặc chỉ định chạy riêng với localhost:
SERVER_HOST=localhost ./docker-start.sh

# Hoặc ghi đè IP cụ thể theo ý muốn:
SERVER_HOST=192.168.1.50 ./docker-start.sh
```

#### 2. Hoặc sử dụng trực tiếp lệnh `docker compose`:
```bash
# Khởi chạy ngầm & build các container
docker compose up -d --build

# Xem logs thời gian thực
docker compose logs -f

# Dừng hệ thống
docker compose down
# hoặc dùng script:
./docker-stop.sh
```

#### 3. Chạy độc lập từng phân hệ (Kiến trúc Microservice phân tán):
- **Chạy riêng SOS-Camera tại thiết bị Edge:**
  ```bash
  cd SOS-Camera && docker compose up -d --build
  ```
- **Chạy riêng SOS-Monitor tại Trung tâm giám sát:**
  ```bash
  cd SOS-Monitor && docker compose up -d --build
  ```

---

### 💻 Chạy thủ công trên máy chủ (Không dùng Docker)

#### SOS-Camera (Cổng 8001 backend, 5173 frontend)
```bash
cd SOS-Camera/backend
pip install -r requirements.txt
python main.py

cd SOS-Camera/frontend
npm install && npm run dev
```

#### SOS-Monitor (Cổng 8002 backend, 5174 frontend)
```bash
cd SOS-Monitor/backend
pip install -r requirements.txt
python main.py

cd SOS-Monitor/frontend
npm install && npm run dev
```

## Thang điểm hành vi

| Hành vi | Điểm | Loại |
|---------|------|------|
| Cầm vũ khí (súng/dao) | 10 | Hình ảnh |
| Đeo balo + bịt mặt | 3 | Hình ảnh |
| Hành vi giơ tay | 2 | Hình ảnh |
| Hành vi sợ hãi (cúi rạp) | 2 | Hình ảnh |
| Hành vi đe dọa/ẩu đả | 3 | Hình ảnh |
| Tiếng súng nổ | 3 | Âm thanh |
| Kính vỡ | 2 | Âm thanh |
| Tiếng la hét lớn | 1 | Âm thanh |

**Ngưỡng cảnh báo:**
- ≥ 5 điểm → ⚠️ Cảnh báo chú ý
- ≥ 10 điểm → 🚨 Báo động cướp
- Vũ khí → 🚨 Báo động cướp tức thì (10 điểm)
