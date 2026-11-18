# SOSAlert — bản hợp nhất (một app, một backend)

Gộp `SOS-Camera` (:8001) + `SOS-Monitor` (:8002) thành một tiến trình duy nhất
ở cổng **8000**, chạy 2–4 camera trong cùng tiến trình.

Tài liệu quyết định: `hosting-dtree/sosalert-master/newVersionRequirements/`
→ `KIEN-TRUC-GOP-MOT-APP.md` (kiến trúc) và `YEU-CAU-BACKEND-CHO-UI-MOI.md` (nghiệp vụ).

**Hai thư mục cũ `SOS-Camera/` và `SOS-Monitor/` vẫn còn nguyên, chưa xoá gì** —
bản đang hosting vẫn chạy được như trước trong lúc bản này hoàn thiện.

## Tình trạng

| Phần | Trạng thái |
|---|---|
| Cấu trúc thư mục, cấu hình, model, Alembic | xong |
| API: auth, users, stores, cameras, alerts, dashboard, webhook, WebSocket | xong, 51/51 kiểm thử đạt |
| Tác vụ nền: offline 60s, tự đóng 30 phút | xong |
| `vision/`: `ModelRegistry`, `CameraWorker` (phần AI) | xong — xem ghi chú MediaPipe dưới |
| Endpoint luồng: snapshot, HLS, stream token, panic | xong (`api/stream.py`) |
| Frontend 4 màn theo thiết kế mới | xong, build thật thành công (`sosalert/frontend/`) |
| Docker: Dockerfile + requirements.txt backend/frontend, docker-compose, start/stop | xong |
| Migration trên DB thật `sosalert` | **chưa chạy** — chỉ chạy thử trên DB nháp |
| Cutover hosting thật (`cloudflared`, control panel :7700) | **chưa làm** — chỉ có bản nháp, xem `hosting/` |

Thiếu `vision/` thì supervisor tự tắt phần AI và ghi log; toàn bộ API vẫn chạy
bình thường (xem `services/camera_supervisor.py::_load_vision`).

**MediaPipe**: đã viết lại để dùng **Tasks API** (`PoseLandmarker`) thay cho
`solutions.pose` cũ (bị gỡ khỏi mediapipe >=0.10.15). Giờ pose load **dùng
chung** trong `ModelRegistry` (không còn mỗi camera một instance), qua
`infer_lock` giống YOLOX/weapon. Cần file model:

```bash
mkdir -p sosalert/backend/models
curl -L -o sosalert/backend/models/pose_landmarker_lite.task \
  https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task
```

Thiếu file này thì pose heuristics (hands_up/fear_crouch/threat_fight/tư thế
cầm vũ khí qua skeleton) tự tắt, có log cảnh báo, không crash — xem
`vision/model_registry.py::_init_pose_landmarker`. Đã test: nạp model, gọi
`detect()` trên khung trống không lỗi.

## Chạy bằng Docker (khuyên dùng cho cutover)

```bash
cd sosalert
cp .env.example .env   # rồi tự sinh JWT_SECRET/STREAM_TOKEN_SECRET/STREAM_VIEW_KEY thật
docker compose up -d --build
```

Backend ở `:8000`, frontend (nginx, build tĩnh) ở `:5273`, Postgres ở `:5432`.
Không có Redis — bản gộp bỏ hẳn vì điểm hành vi giờ sống trong RAM của từng
`CameraWorker` (một tiến trình, không cần chia sẻ state qua Redis nữa).
Model nặng (`*.pth`, `models/weapon`, `models/audio`) mount từ
`./backend/models` vào container, không build vào image.

Xem `hosting/cloudflared-config.draft.yml` và `hosting/management-config.patch.md`
cho bước cutover tunnel + control panel :7700 — **cả hai chỉ là bản nháp**,
chưa áp dụng vào hệ thống thật.

## Chạy

Dùng venv của SOS-Camera (đã có torch/yolox/mediapipe, đã bổ sung
sqlalchemy/asyncpg/alembic/bcrypt/jose/psycopg2):

```bash
PY=../../SOS-Camera/backend/venv/Scripts/python.exe
cd sosalert/backend
```

**Migration** (Alembic quản lý cấu trúc DB; không dùng `create_all` nữa):

```bash
# DB đã có 4 bảng cũ do create_all tạo → đánh dấu baseline TRƯỚC, rồi nâng cấp
DATABASE_URL="postgresql://postgres:postgres@localhost:5432/sosalert" $PY -m alembic stamp 0001
DATABASE_URL="postgresql://postgres:postgres@localhost:5432/sosalert" $PY -m alembic upgrade head

# DB trắng: chỉ cần
$PY -m alembic upgrade head
```

Sao lưu trước khi chạy trên DB thật:
```bash
docker exec sos-postgres pg_dump -U postgres -d sosalert > backups/sosalert-<ngày>.sql
```

**Ứng dụng**:

```bash
# đủ cả AI (cần model trong SOS-Camera/backend/models/)
$PY -m uvicorn main:app --host 0.0.0.0 --port 8000

# chỉ API/DB, không nạp model — dùng khi làm giao diện
ENABLE_VISION=false $PY -m uvicorn main:app --port 8000
```

**Kiểm thử API** (51 phép thử: xác thực, cửa hàng, camera, webhook, gộp cảnh
báo, dashboard, vòng đời sự cố):

```bash
PYTHONIOENCODING=utf-8 python tests/smoke_api.py http://127.0.0.1:8000
```

Chạy trên DB nháp, đừng chạy trên DB thật: script có tạo cảnh báo và **xoay
webhook key** của camera đầu tiên.

```bash
docker exec sos-postgres psql -U postgres -c "CREATE DATABASE sosalert_migtest;"
docker exec -i sos-postgres psql -U postgres -d sosalert_migtest < backups/<ban-sao-luu>.sql
```

## Những điểm khác bản cũ, dễ vướng

- **Cổng 8000**, không còn 8001/8002.
- **Alembic**, không `Base.metadata.create_all` — `create_all` không bao giờ
  thêm được cột mới vào bảng đã có, đúng cái bẫy làm bản trước không migrate được.
- **Không seed camera mẫu** và không ghi cứng webhook key trong mã nguồn nữa.
  Tài khoản admin mặc định bị đặt `must_change_password = True`.
- **Ảnh bằng chứng lưu đường dẫn tương đối** `/snapshots/<file>`. Bản cũ lưu URL
  tuyệt đối kèm `:8002` nên ảnh hỏng hoàn toàn khi xem qua `sos.dtree.dev`.
  Migration 0002 đã chuyển các bản ghi cũ.
- **`alembic.ini` phải thuần ASCII**: Alembic đọc file này bằng bảng mã hệ thống
  (cp1252 trên Windows), có tiếng Việt là crash ngay khi khởi động.
- Migration dùng **psycopg2** (`postgresql+psycopg2://`): SQLAlchemy 2.1 mặc
  định hiểu `postgresql://` là psycopg v3, môi trường này không có.
- Có **9** mã hành vi, không phải 8: `physical_button` (nút báo động vật lý,
  100 điểm) được SOS-Camera tạo trực tiếp trong code, không khai báo trong
  `BEHAVIOR_SCORES`, nên thống kê theo hành vi của bản cũ thiếu nhãn cho nó.
- `ENABLE_VISION=false`, `WS_REQUIRE_AUTH=false`, `DEBUG_TOOLS=false` là các cờ
  mới trong `config.py`.
