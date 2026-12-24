# SOSAlert — Trung tâm giám sát & báo động cướp

Một ứng dụng duy nhất: **một backend FastAPI (cổng 8000)** chạy API, WebSocket
và AI cho 2–4 camera trong cùng tiến trình; **một frontend React (cổng 5273)**.
Camera chỉ là một màn hình bên trong app (`/cameras/:id`), không còn là
service riêng.

Đang hosting tại **https://sos.dtree.dev** (Cloudflare Tunnel → `vite preview`
:5273 → proxy `/api`, `/ws`, `/snapshots` sang :8000).

> Lịch sử: trước 18/11/2026 hệ thống tách thành `SOS-Camera` (:8001) và
> `SOS-Monitor` (:8002) + Redis. Hai thư mục đó đã bị xoá; xem lại trong git
> (commit `1bda906` và trước đó) nếu cần.

## Ảnh demo web

| Tổng quan | Xem trực tiếp camera |
|---|---|
| ![Tổng quan](docs/images/web_tong_quan.jpg) | ![Camera trực tiếp](docs/images/web_camera_truc_tiep.jpg) |
| KPI, camera đang có báo động, cảnh báo mới nhất, bản đồ cửa hàng | Video HLS đã vẽ box người + khung xương pose, điểm rủi ro, hành vi phát hiện, nút xử lý |

| Cảnh báo | Bản đồ |
|---|---|
| ![Cảnh báo](docs/images/web_canh_bao.jpg) | ![Bản đồ](docs/images/web_ban_do.jpg) |
| Lọc cảnh báo, chi tiết kèm ảnh bằng chứng, Nhận xử lý / Xác nhận / Báo nhầm / Đã xử lý | Vị trí camera theo trạng thái (có cảnh báo / ngoại tuyến / bình thường) |

Ảnh chụp ở chế độ phát lại demo (`DEMO_REPLAY=true`, xem mục *Chế độ phát lại demo*).

## Dữ liệu và mô hình vũ khí

Mô hình: YOLOv8m, ảnh 960 px, 3 lớp `gun`, `knife`, `blunt_object`. Mã và cấu hình huấn luyện ở `training/`.

**Dữ liệu công khai** (`weapon-det-aug`, hợp nhất khoảng 30 bộ, chia theo nhóm để tránh rò rỉ):
train 80.704 ảnh, val 5.939, test 5.006. Box train: gun 63.955, knife 16.171, blunt_object 10.168
(knife và blunt_object được oversample ×3).

**Dữ liệu tự thu thập** (quay trong phòng, chia theo đoạn 30 giây để train/val/test không trùng cảnh),
gán nhãn bằng labelTool tự viết (có nhãn nháp từ mô hình, duyệt tay):

| Tập | Ảnh | gun | knife | blunt_object | Ảnh âm tính |
|---|---|---|---|---|---|
| train | 417 | 145 | 75 | 109 | 207 |
| val | 84 | 33 | 18 | 25 | 44 |
| test | 102 | 26 | 15 | 11 | 64 |

| Mẫu tự thu thập: súng | Mẫu tự thu thập: dao |
|---|---|
| ![gun](docs/images/data_tu_thu_thap_gun.jpg) | ![knife](docs/images/data_tu_thu_thap_knife.jpg) |

**Augmentation offline** (tạo sẵn một lần cho tập train: phối cảnh/keystone, xoay, làm mờ, thiếu sáng, nhiễu, JPEG):

![Augmentation offline](docs/images/data_aug_offline.jpg)

**Augmentation online** (Ultralytics, ngẫu nhiên mỗi lần nạp ảnh: HSV, lật, scale, mosaic):

![Augmentation online](docs/images/data_aug_online.jpg)

**Quá trình huấn luyện** (E1: YOLOv8m từ COCO, 100 epoch, 3 GPU):

![E1 hội tụ](docs/images/E1_hoi_tu.jpg)

**Kết quả định tính** trên ảnh test tự thu thập (E2, mô hình đang chạy trên web; khung xanh lá là nhãn đúng, khung đỏ là dự đoán):

![Kết quả định tính](docs/images/ket_qua_dinh_tinh_E2.jpg)

Kết quả định lượng: E1 trên test công khai đạt mAP50 0,724 (gun 0,919, knife 0,749, blunt 0,505).
Trên test tự thu thập (102 ảnh, chia tile như trên web), E2 đạt mAP50 0,705 và E3 đạt 0,704
(E3 tính theo checkpoint epoch 9). Chi tiết từng lần train R2–R6 xem `training/README.md`.

## Cấu trúc thư mục

```
C:\Denny\hosting-dtree\
├── management\                 # Bảng điều khiển hosting (localhost:7700) — bật/tắt tunnel + preview
└── sosalert-master\
    ├── newVersionRequirements\ # Tài liệu yêu cầu/kiến trúc bản gộp (ngoài git)
    ├── backups\                # Bản sao lưu DB + config tunnel (ngoài git)
    ├── video\                  # Video mẫu (ngoài git)
    └── sosalert-master\        # ← REPO NÀY
        ├── backend\            # FastAPI :8000
        │   ├── main.py         #   khởi tạo app, mount /snapshots, gắn router
        │   ├── config.py       #   cấu hình (đọc biến môi trường / backend\.env)
        │   ├── models.py       #   SQLAlchemy models
        │   ├── auth.py         #   JWT + phân quyền
        │   ├── api\            #   auth, users, stores, cameras, alerts, dashboard,
        │   │                   #   webhook, stream (snapshot/HLS/panic), ws
        │   ├── services\       #   camera_supervisor, alert_service, background, ws_manager
        │   ├── vision\         #   AI: model_registry, camera_worker, weapon_detector, hls_writer
        │   ├── migrations\     #   Alembic (0001 baseline, 0002 stores/lifecycle/severity)
        │   ├── tests\          #   smoke_api.py (51 phép thử API)
        │   ├── models\         #   weights AI: weapon\, pose\, audio\, pose_landmarker_lite.task  (ngoài git)
        │   ├── venv\           #   Python 3.11 + torch/mediapipe/...                              (ngoài git)
        │   ├── snapshots\      #   ảnh bằng chứng, phục vụ ở /snapshots/<file>                     (ngoài git)
        │   └── yolox_s.pth, yolox_nano.pth                                                          (ngoài git)
        ├── frontend\           # React + Vite :5273
        │   └── src\
        │       ├── pages\      #   Login, Overview (/), Stores (/stores), StoreDetail (/stores/:id),
        │       │               #   Camera (/cameras/:id)
        │       ├── components\ #   Sidebar, CameraTile, StoreMap, Charts, AlertRow, StatusBadge, Common
        │       ├── layout\  auth\  styles\tokens.css
        │       └── api.js      #   client API trung tâm
        ├── training\           # Mã + cấu hình huấn luyện lại các mô hình vũ khí (R2-R6), đánh giá
        │                       #   trên cùng tập test — xem training\README.md
        ├── hosting\            # Bản tham chiếu cấu hình Cloudflare Tunnel
        ├── docs\               # THIET_KE_HE_THONG.md (thiết kế gốc, kiến trúc 2 service cũ)
        ├── logs\               # backend.log, frontend.log khi chạy hosting                       (ngoài git)
        ├── docker-compose.yml  # Postgres + backend + frontend (nginx)
        ├── start.sh / stop.sh  # chạy dev không Docker
        └── .env.example
```

## Chạy trên máy này (đang dùng cho hosting)

Ba tiến trình luôn chạy; Postgres nằm trong Docker container `sos-postgres` (:5432).

| Thành phần | Cổng | Lệnh (chạy trong thư mục) |
|---|---|---|
| Backend | 8000 | `backend\`: `venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000` |
| Frontend (bản build) | 5273 | `frontend\`: `npx vite preview` (đọc `dist\`, proxy API sang :8000) |
| Bảng điều khiển hosting | 7700 | `C:\Denny\hosting-dtree\management\`: `start.bat` |

Bảng điều khiển `http://localhost:7700` bật/tắt Windows service `cloudflared`
và tiến trình `vite preview` (đường dẫn khai báo ở
`management\lib\config.js` → `PROJECT_ROOT`). Backend và Postgres không bị
bảng điều khiển đụng tới.

### Cập nhật giao diện lên sos.dtree.dev

`vite build` xoá `dist\` trước khi build, nên build thẳng vào `dist\` lúc
đang hosting sẽ làm site lỗi vài giây. Build ra thư mục tạm rồi đổi tên:

```bash
cd frontend
npx vite build --outDir dist-new --emptyOutDir
rm -rf dist-old && mv dist dist-old && mv dist-new dist
```

Không cần khởi động lại `vite preview`. Tên file asset có hash + build id
(xem `vite.config.js`) nên trình duyệt và Cloudflare luôn tải bản mới;
`index.html` luôn `no-cache`.

### Cập nhật backend

Khởi động lại tiến trình uvicorn ở cổng 8000. Thay đổi cấu trúc DB phải đi qua
Alembic (xem dưới), sao lưu trước:

```bash
docker exec sos-postgres pg_dump -U postgres -d sosalert > ../backups/sosalert-<ngày>.sql
```

## Chạy bằng Docker

```bash
cp .env.example .env   # rồi sinh JWT_SECRET / STREAM_TOKEN_SECRET / STREAM_VIEW_KEY thật
docker compose up -d --build
```

Backend :8000, frontend (nginx, build tĩnh) :5273, Postgres :5432. Không có
Redis. Model nặng mount từ `./backend/models`, không build vào image.

## Chạy dev (không Docker)

```bash
./start.sh     # backend :8000 + vite dev :5273, Ctrl+C để dừng
./stop.sh
```

`start.sh` tự dùng `backend/venv` nếu có. Tài khoản mặc định
`admin / Admin@SOS2024!` (bị buộc đổi mật khẩu lần đầu).

## Database & migration

Alembic quản lý cấu trúc DB, không dùng `create_all`. DB thật `sosalert` đang ở
revision **0002 (head)**.

```bash
cd backend
DATABASE_URL="postgresql://postgres:postgres@localhost:5432/sosalert" ./venv/Scripts/python.exe -m alembic current
DATABASE_URL="postgresql://postgres:postgres@localhost:5432/sosalert" ./venv/Scripts/python.exe -m alembic upgrade head
```

- Migration dùng **psycopg2** (`postgresql://` hoặc `postgresql+psycopg2://`);
  app dùng `postgresql+asyncpg://`.
- `alembic.ini` phải **thuần ASCII**: Alembic đọc bằng bảng mã hệ thống
  (cp1252 trên Windows), có tiếng Việt là crash.

## AI / model

Cần các file trong `backend\models\` (không có trong git):

| File | Dùng cho |
|---|---|
| `weapon\best_Detector.pt` | phát hiện vũ khí |
| `pose\best_coco_AP_epoch_66.pth` | pose (YOLOX) |
| `pose_landmarker_lite.task` | MediaPipe PoseLandmarker |
| `audio\` | phân loại âm thanh |
| `..\yolox_s.pth` | phát hiện người |

Tải lại MediaPipe nếu thiếu:

```bash
curl -L -o backend/models/pose_landmarker_lite.task \
  https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task
```

Thiếu model nào thì phần AI tương ứng tự tắt và ghi log, API vẫn chạy
(`services/camera_supervisor.py::_load_vision`). Camera chỉ chạy AI khi có
`rtsp_url`; không có camera nào cấu hình thì backend chạy chế độ chỉ API.
`ENABLE_VISION=false` để tắt hẳn AI khi làm giao diện.

### Chế độ phát lại demo

`DEMO_REPLAY=true` (trong `backend\.env`): các camera có trong `backend\demo\replay.json`
phát video đã vẽ sẵn kết quả (box người, súng/dao/vật cùn, khung xương pose) thay vì đọc
camera thật, và sự kiện được đưa lại từ kết quả phân tích trước qua đúng pipeline chấm điểm,
cảnh báo của camera thật (`vision\demo_replay.py`). Dựng dữ liệu demo:

```bash
python scripts/render_demo_video.py <video_goc> --out <video_ve.mp4> --weights <best.pt>
python scripts/build_demo_replay.py --out demo --weights <best.pt> --imgsz 960 \
    --track CAM-C01 <video_goc> <video_ve.mp4>   # lặp --track cho từng camera
```

Huấn luyện mô hình vũ khí: thư mục `training\` (cấu hình lấy từ `args.yaml` thật của từng lần train).

## Kiểm thử API

```bash
PYTHONIOENCODING=utf-8 python backend/tests/smoke_api.py http://127.0.0.1:8000
```

**Chỉ chạy trên DB nháp** (script tạo cảnh báo và xoay webhook key của camera
đầu tiên):

```bash
docker exec sos-postgres psql -U postgres -c "CREATE DATABASE sosalert_migtest;"
docker exec -i sos-postgres psql -U postgres -d sosalert_migtest < ../backups/<ban-sao-luu>.sql
```

## Thang điểm hành vi

Nguồn chuẩn: `backend/config.py` → `BEHAVIOR_SCORES`.

| Hành vi | Mã | Loại | Điểm |
|---|---|---|---|
| Nút báo động vật lý | `physical_button` | hệ thống | 100 · báo động ngay |
| Vũ khí (súng/dao) | `weapon` | hình ảnh | 10 · báo động ngay |
| Giơ tay | `hands_up` | hình ảnh | 3 |
| Đe dọa / ẩu đả | `threat_fight` | hình ảnh | 3 |
| Đeo balo + bịt mặt | `mask_backpack` | hình ảnh | 2 |
| Sợ hãi / cúi rạp | `fear_crouch` | hình ảnh | 2 |
| Tiếng súng | `gunshot` | âm thanh | 3 |
| Kính vỡ | `glass_break` | âm thanh | 1 |
| La hét | `screaming` | âm thanh | 1 |

Ngưỡng (đổi được qua biến môi trường): ≥ 8 điểm (`THRESHOLD_ATTENTION`) → cảnh
báo chú ý; ≥ 10 điểm (`THRESHOLD_ROBBERY`) → báo động cướp. `weapon`, `gunshot`,
`physical_button` đẩy sự việc lên mức nguy cấp ngay (`CRITICAL_BEHAVIORS`).

## Những điểm dễ vướng

- Ảnh bằng chứng lưu **đường dẫn tương đối** `/snapshots/<file>` (bản cũ lưu URL
  tuyệt đối kèm `:8002`, migration 0002 đã chuyển).
- Không seed camera mẫu, không ghi cứng webhook key trong mã nguồn.
- Cờ trong `config.py`: `ENABLE_VISION`, `WS_REQUIRE_AUTH`, `DEBUG_TOOLS` (mặc định tắt
  công cụ debug; bật thì vẫn cần JWT).
- `config.py` đọc `.env` **theo thư mục đang chạy** (tức `backend\.env` khi chạy
  uvicorn trong `backend\`), không phải `.env` ở gốc repo.
