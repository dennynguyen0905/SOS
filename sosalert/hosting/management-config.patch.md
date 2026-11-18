# Patch nháp cho `management/lib/config.js` + `hosting.js`

**File thật nằm ngoài `sosalert/`**, ở `C:\Denny\hosting-dtree\management\lib\{config.js,hosting.js}`
— panel điều khiển hosting tại `localhost:7700`. File đó có thể đang được
panel dùng trực tiếp lúc này nên **không sửa trực tiếp ở đây**; đây chỉ là
mô tả đúng chỗ cần đổi, áp dụng tay khi cắt sang bản gộp.

## 1. `config.js`

Hiện tại (`PROJECT_ROOT` đã đúng, không cần đổi — đã trỏ `C:\Denny\sosalert-master\sosalert-master`):

```js
CAMERA_PREVIEW: {
  name: 'camera-preview', label: 'Camera preview (vite)',
  cwd: path.join(PROJECT_ROOT, 'SOS-Camera', 'frontend'),
  port: 5273, env: { VITE_BASE_PATH: '/camera/' },
},
MONITOR_PREVIEW: {
  name: 'monitor-preview', label: 'Monitor preview (vite)',
  cwd: path.join(PROJECT_ROOT, 'SOS-Monitor', 'frontend'),
  port: 5274, env: { VITE_BASE_PATH: '/monitor/' },
},

CAMERA_BACKEND: { name: 'camera-backend', label: 'Camera backend (8001)', port: 8001 },
MONITOR_BACKEND: { name: 'monitor-backend', label: 'Monitor backend (8002)', port: 8002 },

DOCKER_CONTAINERS: [
  { name: 'sos-redis', label: 'Redis (docker)' },
  { name: 'sos-postgres', label: 'Postgres (docker)' },
],
```

Đổi thành (một mục preview, một mục backend, bỏ `sos-redis` — bản gộp không
dùng Redis, xem ghi chú trong `sosalert/docker-compose.yml`):

```js
SOSALERT_PREVIEW: {
  name: 'sosalert-preview', label: 'SOSAlert preview (vite)',
  cwd: path.join(PROJECT_ROOT, 'sosalert', 'frontend'),
  port: 5273, env: { VITE_BASE_PATH: '/' },
},

SOSALERT_BACKEND: { name: 'sosalert-backend', label: 'SOSAlert backend (8000)', port: 8000 },

DOCKER_CONTAINERS: [
  { name: 'sos-postgres', label: 'Postgres (docker)' },
],
```

Bỏ `VITE_BASE_PATH: '/camera/'` / `'/monitor/'` luôn, vì `base` của Vite đã
chốt về `'/'` (KIEN-TRUC-GOP-MOT-APP.md §2.5) — không còn 2 app cùng domain
cần phân vùng đường dẫn.

## 2. `hosting.js`

**Quan trọng — không chỉ đổi `config.js` là xong.** `hosting.js` hiện
tham chiếu `cfg.CAMERA_PREVIEW`/`cfg.MONITOR_PREVIEW` TRỰC TIẾP theo tên ở
4 chỗ (dòng 65-66, 89, 92, 96-97, 109-110 ở bản đọc lúc soạn patch này — kiểm
tra lại số dòng thật khi áp dụng), không lặp qua danh sách tổng quát. Phải
sửa từng chỗ, ví dụ:

```js
// trước
isPortOpen(cfg.CAMERA_PREVIEW.port),
isPortOpen(cfg.MONITOR_PREVIEW.port),
...
spawnPreview(cfg.CAMERA_PREVIEW)
spawnPreview(cfg.MONITOR_PREVIEW)
...
waitForPort(cfg.CAMERA_PREVIEW.port),
waitForPort(cfg.MONITOR_PREVIEW.port),
...
await stopPreview(cfg.CAMERA_PREVIEW)
await stopPreview(cfg.MONITOR_PREVIEW)

// sau
isPortOpen(cfg.SOSALERT_PREVIEW.port),
...
spawnPreview(cfg.SOSALERT_PREVIEW)
...
waitForPort(cfg.SOSALERT_PREVIEW.port),
...
await stopPreview(cfg.SOSALERT_PREVIEW)
```

Đọc lại toàn bộ `hosting.js` trước khi sửa — có thể còn chỗ khác tham chiếu
`CAMERA_BACKEND`/`MONITOR_BACKEND` cho mục hiển thị trạng thái trên dashboard
panel, cũng phải gộp thành `SOSALERT_BACKEND`.

## 3. Thời điểm áp dụng

Chỉ áp dụng patch này **sau khi** `sosalert/frontend` build chạy ổn định ở
cổng 5273 và `sosalert/backend` chạy ổn định ở cổng 8000 độc lập (ngoài panel),
để tránh panel điều khiển nhầm sang app chưa xong trong lúc SOS-Camera/SOS-Monitor
vẫn là bản đang hosting thật.
