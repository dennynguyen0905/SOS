> **Tài liệu thiết kế gốc (trước 18/11/2026)** — mô tả kiến trúc 2 service `SOS-Camera` + `SOS-Monitor` + Redis, nay đã gộp thành một app (xem `README.md` ở gốc repo). Phần mô tả tính năng, thang điểm, nghiệp vụ vẫn dùng tham khảo được; phần kiến trúc/cổng/thư mục đã lỗi thời.

# 🚨 TÀI LIỆU THIẾT KẾ HỆ THỐNG & MÔ TẢ TÍNH NĂNG SOSALERT

## Hệ Thống Phát Hiện & Cảnh Báo Hành Vi Cướp Ngân Hàng (Bank Robbery Detection System)

---

## MỤC LỤC

1. [Giới Thiệu Tổng Quan Hệ Thống](#1-giới-thiệu-tổng-quan-hệ-thống)
2. [Kiến Trúc Tổng Thể Hệ Thống (Architecture Design)](#2-kiến-trúc-tổng-thể-hệ-thống-architecture-design)
3. [Mô Tả Chi Tiết Các Phân Hệ &amp; Module](#3-mô-tả-chi-tiết-các-phân-hệ--module)
   - 3.1. Phân hệ Edge AI Camera (`SOS-Camera`)
   - 3.2. Phân hệ Trung tâm Chỉ huy Giám sát (`SOS-Monitor`)
4. [Mô Tả Chi Tiết Các Tính Năng Hệ Thống (System Features)](#4-mô-tả-chi-tiết-các-tính-năng-hệ-thống-system-features)
   - 4.1. Nhóm tính năng AI & Thị giác máy tính
   - 4.2. Nhóm tính năng Đánh giá Hành vi & Chấm điểm Bất thường
   - 4.3. Nhóm tính năng Quản lý Cảnh báo & Vòng đời Sự cố
   - 4.4. Nhóm tính năng Truyền dẫn Video Thời gian thực & Bảo mật Luồng
   - 4.5. Nhóm tính năng Giám sát Tập trung & Bản đồ Số GIS
   - 4.6. Nhóm tính năng Quản trị Thiết bị, Người dùng & Phân quyền (RBAC)
5. [Thang Điểm Hành Vi &amp; Ma Trận Cảnh Báo (Scoring Engine)](#5-thang-điểm-hành-vi--ma-trận-cảnh-báo-scoring-engine)
6. [Thiết Kế Cơ Sở Dữ Liệu (Database Design)](#6-thiết-kế-cơ-sở-dữ-liệu-database-design)
7. [Đặc Tả Giao Diện Lập Trình (API &amp; Webhook Specification)](#7-đặc-tả-giao-diện-lập-trình-api--webhook-specification)
8. [Quy Trình Hoạt Động Thời Gian Thực (Sequence Flow)](#8-quy-trình-hoạt-động-thời-gian-thực-sequence-flow)
9. [Cấu Hình &amp; Triển Khai Hệ Thống (Deployment &amp; Configuration)](#9-cấu-hình--triển-khai-hệ-thống-deployment--configuration)

---

## 1. Giới Thiệu Tổng Quan Hệ Thống

### 1.1. Bối cảnh & Mục tiêu

Các vụ cướp ngân hàng, tiệm vàng, tổ chức tài chính thường diễn ra rất nhanh và bất ngờ. Các hệ thống an ninh truyền thống (nút bấm khẩn cấp dưới bàn, camera CCTV chỉ ghi hình thụ động) bộc lộ nhiều hạn chế:

- Nhân viên hoảng loạn hoặc bị uy hiếp, không thể bấm chuông báo động.
- Lực lượng an ninh/cảnh sát tiếp nhận thông tin chậm trễ, thiếu bằng chứng hình ảnh trực quan tại hiện trường.
- Băng thông mạng bị nghẽn nếu liên tục truyền tải toàn bộ luồng video HD/4K từ hàng trăm chi nhánh về trung tâm.

**SOSAlert** được thiết kế để giải quyết triệt để bài toán trên thông qua mô hình **Edge AI kết hợp Trung tâm chỉ huy thông minh (Command Center)**:

- **Tự động nhận diện thời gian thực:** Kết hợp đa phương thức (Multi-modal) gồm nhận diện đối tượng (vũ khí súng/dao, ba lô + bịt mặt), ước lượng tư thế người (MediaPipe Pose: giơ tay hàng, cúi rạp sợ hãi, đánh nhau) và nhận dạng âm thanh (tiếng súng nổ, kính vỡ, la hét).
- **Chấm điểm hành vi (Behavior Scoring Engine):** Tích lũy điểm số bất thường theo cửa sổ thời gian, chống báo động giả và kích hoạt cảnh báo tức thời khi phát hiện hung khí.
- **Bảo mật luồng video theo cơ chế Zero-Trust:** Bình thường luồng RTSP chỉ xử lý cục bộ tại Camera Edge; khi xảy ra sự cố, hệ thống sinh **Stream Token có thời hạn (TTL)** kèm ảnh chụp hiện trường để gửi về Trung tâm giám sát mở luồng HLS/WebRTC trực tiếp.

---

## 2. Kiến Trúc Tổng Thể Hệ Thống (Architecture Design)

Hệ thống được xây dựng theo kiến trúc **Microservices phân tán**, chia làm hai khối độc lập:

```mermaid
flowchart TD
    subgraph RTSP_SOURCE ["Nguồn Video / Âm thanh"]
        RTSP_CAM["RTSP Camera / IP Camera / Stream Giả lập\n(rtsp://host:8554/cam1)"]
        PHYS_BTN["Nút Bấm Vật Lý Khẩn Cấp (SOS Button)"]
    end

    subgraph EDGE_NODE ["Phân Hệ SOS-Camera (Edge Processing - Port 8001 / 5173)"]
        SM["Stream Manager\n(OpenCV RTSP Ingest, MJPEG Proxy)"]
        HLS_SVC["HLS Manager\n(FFmpeg Transmuxing: .m3u8 & .ts)"]
      
        subgraph AI_PIPELINE ["AI Multi-Modal Engine"]
            WD["Weapon Detector\n(Model riêng YOLOX / YOLOv8 Súng & Dao)"]
            YOLO["YOLOX Object Detector\n(Người, Ba lô, Hung khí COCO)"]
            POSE["MediaPipe Pose Estimator\n(33 Keypoints: Giơ tay, Cúi rạp, Xô xát)"]
            AUDIO["PANNs CNN14 Audio Tagging\n(Tiếng súng, Kính vỡ, Tiếng hét)"]
        end

        SCORE_ENG["Score Engine\n(Redis State Store, Rolling Window, Session Lock)"]
        ALERT_MGR["Alert Manager\n(Token HMAC-SHA256, Snapshots Base64, Webhook Caller)"]
        CAM_FE["SOS-Camera Frontend (React + HLS.js)\n(Giám sát cục bộ, Bounding Box Overlay, Giả lập âm thanh)"]
    end

    subgraph COMMAND_CENTER ["Phân Hệ SOS-Monitor (Command Center - Port 8002 / 5174)"]
        WH_RECV["Webhook Receiver\n(Xác thực X-Webhook-Key & Camera ID)"]
        BE_MONITOR["FastAPI Backend\n(REST API, JWT Auth & RBAC)"]
        WS_HUB["WebSocket Broadcast Hub\n(/ws/alerts to Active Operators)"]
        DB[(PostgreSQL Database\nusers, cameras, alerts, audit_logs)]
        SNAP_DIR["Lưu trữ Snapshots Bằng chứng"]
      
        subgraph MONITOR_FE ["SOS-Monitor Frontend (React + Vite + MapLibre GL)"]
            DASH["Dashboard Thống kê Số liệu & Tỉ lệ cảnh báo"]
            GIS_MAP["Bản đồ GIS Thời gian thực (MapLibre GL)\nĐịnh vị chi nhánh, nhấp nháy đỏ khi có cướp"]
            MODAL_ALERT["Emergency Robbery Modal\nCòi hú báo động, Play video HLS, Xem 3 ảnh hiện trường"]
            CAM_MGT["Quản lý Camera & Sinh khóa Webhook Key"]
            USR_MGT["Quản lý Tài khoản & Phân quyền RBAC"]
            AUDIT_VIEW["Nhật ký Điều hành & Xử lý sự cố"]
        end
    end

    RTSP_CAM --> SM
    RTSP_CAM --> HLS_SVC
    PHYS_BTN --> SCORE_ENG
    SM --> AI_PIPELINE
    AI_PIPELINE --> SCORE_ENG
    SCORE_ENG --> ALERT_MGR
    ALERT_MGR -->|HTTP POST Webhook + HMAC Token| WH_RECV
    ALERT_MGR -.->|HLS / MJPEG Stream via Token| MODAL_ALERT

    WH_RECV --> BE_MONITOR
    BE_MONITOR --> DB
    BE_MONITOR --> SNAP_DIR
    BE_MONITOR --> WS_HUB
    WS_HUB -->|Realtime Push Notification| MONITOR_FE
    BE_MONITOR <--> MONITOR_FE
```

---

## 3. Mô Tả Chi Tiết Các Phân Hệ & Module

### 3.1. Phân hệ Edge AI Camera (`SOS-Camera`)

Phân hệ chạy trực tiếp tại thiết bị biên (Edge Device / NVR Server / Mini PC tại chi nhánh ngân hàng):

- **FastAPI Core (`main.py`):** Cung cấp các RESTful API quản lý trạng thái, stream info, trigger nút bấm vật lý, endpoint HLS playlist (`.m3u8`), các phân đoạn video (`.ts`), snapshot JPEG và WebSocket push dữ liệu phát hiện khung hình thời gian thực.
- **Stream Manager (`stream_manager.py`):** Thu nhận luồng RTSP bằng OpenCV không tạo độ trễ tích lũy, quản lý bộ đệm frame chia sẻ giữa AI engine và các client, phát hành và kiểm tra `StreamToken` (bảo vệ bằng thuật toán HMAC-SHA256).
- **HLS Manager (`hls_manager.py`):** Khởi chạy tiến trình nền `ffmpeg` để phân mảnh luồng RTSP thành định dạng HLS (HTTP Live Streaming) chuẩn H.264 / AAC, tương thích hoàn toàn với trình duyệt web HTML5 hiện đại qua `hls.js`.
- **AI Multi-Modal Engine (`ai_engine.py` & `weapon_detector.py`):**
  - **Weapon Detector:** Sử dụng mô hình chuyên biệt được huấn luyện trên tập dữ liệu vũ khí (súng ngắn, súng trường, dao lam, dao găm, mã tấu). Hỗ trợ định dạng PyTorch `.pth`, ONNX Runtime và Ultralytics YOLOv8/v11.
  - **YOLOX COCO Object Detection:** Nhận diện người (`person`), ba lô (`backpack`), túi xách và các hung khí thông dụng (gậy bóng chày, dao gọt, kéo).
  - **MediaPipe Pose 33 Keypoints:** Ước lượng khung xương tư thế người trong không gian 3D.
  - **PANNs CNN14 Audio Classifier:** Phân loại âm thanh môi trường từ mic của camera hoặc micro chuyên dụng.
- **Behavior Score Engine (`score_engine.py`):** Lưu trữ trạng thái trên Redis cục bộ, tính tổng điểm nguy cơ theo thuật toán cửa sổ trượt (rolling window) và cơ chế khóa phiên (Session Lock).
- **Alert Manager (`alert_manager.py`):** Điều phối việc tạo mã truy cập video token, trích xuất 3 khung hình chụp hiện trường (`snapshots`), đóng gói và gửi Webhook bất đồng bộ có retry 3 lần tới Trung tâm chỉ huy.
- **Camera Frontend (`SOS-Camera/frontend`):** Giao diện React hiển thị luồng video HLS thời gian thực với lớp phủ Canvas vẽ khung Bounding Box của YOLOX, hộp điều khiển giả lập âm thanh và kích hoạt cảnh báo thử nghiệm.

### 3.2. Phân hệ Trung tâm Chỉ huy Giám sát (`SOS-Monitor`)

Phân hệ máy chủ đặt tại trụ sở chính của ngân hàng hoặc Trung tâm chỉ huy an ninh/cảnh sát:

- **FastAPI Core (`main.py`):** Tiếp nhận Webhook từ tất cả các camera Edge trong mạng lưới, cung cấp API quản lý người dùng, camera, dữ liệu cảnh báo, thống kê và kênh WebSocket đa kênh cho các giám sát viên.
- **Cơ sở dữ liệu Quan hệ (`models.py`, `database.py`):** Sử dụng PostgreSQL với cơ chế bất đồng bộ SQLAlchemy (asyncpg) để lưu trữ thông tin thiết bị, người dùng, lịch sử cảnh báo, đường dẫn snapshot và nhật ký thao tác (Audit Logs).
- **Hệ thống Phân quyền RBAC (`auth.py`):** Xác thực qua chuẩn JWT (JSON Web Token), mã hóa mật khẩu bcrypt, phân cấp 4 nhóm quyền: `super_admin`, `admin`, `operator`, `viewer`.
- **Monitor Frontend (`SOS-Monitor/frontend`):** Ứng dụng Single Page Application (SPA) viết bằng React 18, Vite và Router v6:
  - **Dashboard:** Thống kê tổng số camera, cảnh báo hôm nay, phân loại cấp độ (Chú ý vs. Cướp), camera đang hoạt động/mất kết nối.
  - **Bản đồ số MapLibre GL:** Hiển thị tọa độ địa lý trực quan của tất cả chi nhánh ngân hàng và tiệm vàng. Marker tự động đổi màu và tạo hiệu ứng nhấp nháy báo động đỏ khi có vụ cướp.
  - **Emergency Robbery Modal:** Cửa sổ cảnh báo khẩn cấp toàn màn hình, tự động bật còi hú âm thanh cảnh báo bằng Web Audio API, hiển thị 3 ảnh bằng chứng hiện trường và phát trực tiếp luồng video HLS qua token xác thực.

---

## 4. Mô Tả Chi Tiết Các Tính Năng Hệ Thống (System Features)

```mermaid
mindmap
  root((Tính Năng SOSAlert))
    AI & Thị Giác Máy Tính
      Phát hiện súng, dao chuyên biệt
      Nhận diện đối tượng người & ba lô YOLOX
      Nhận diện tư thế đầu hàng, sợ hãi, ẩu đả MediaPipe
      Phân tích âm thanh tiếng súng, kính vỡ, la hét PANNs
      Tích hợp nút bấm vật lý khẩn cấp SOS
    Đánh Giá Hành Vi & Điểm Số
      Bảng ma trận trọng số hành vi
      Cơ chế tích lũy cửa sổ trượt 15 phút
      Khóa phiên chống trùng lặp điểm khi đang báo động
      Tự động leo thang cảnh báo
    Bảo Mật & Truyền Dẫn Luồng
      Zero-Trust Stream Token HMAC-SHA256
      Chuyển mã HLS H.264/AAC độ trễ thấp
      Fallback dự phòng sang MJPEG Snapshot
      Tự động hủy Token khi sự cố kết thúc
    Trung Tâm Giám Sát SOS-Monitor
      Bản đồ số MapLibre GL định vị chi nhánh
      Emergency Modal với còi báo động đa tần
      Hiển thị 3 ảnh chụp hiện trường bằng chứng
      Điều tra viên Xác nhận & Đóng phiên từ xa
    Quản Trị & Hệ Thống
      Quản lý danh sách Camera & Tọa độ GIS
      Sinh khóa bảo mật Webhook Key độc lập
      Phân quyền người dùng RBAC 4 cấp bậc
      Ghi nhận vết lịch sử Audit Logs
```

### 4.1. Nhóm tính năng AI & Thị giác máy tính

1. **Phát hiện vũ khí tự động (Dedicated Weapon Detection - Tier 0):**
   - Chạy song song độc lập với luồng nhận diện thông thường.
   - Nhận diện tức thì súng ngắn, súng trường, dao găm với độ nhạy cao (`conf_threshold` 0.25).
   - Khi phát hiện vũ khí, lập tức cho điểm tối đa (10 điểm) để kích hoạt báo động khẩn cấp không cần chờ hành vi khác.
2. **Nhận diện đối tượng tình nghi (Suspicious Object Detection - Tier 1):**
   - YOLOX quét khung hình để nhận diện người mang ba lô hoặc túi xách lớn trong quầy giao dịch (`mask_backpack`).
   - Dự phòng các loại hung khí có sẵn trong tập nhãn COCO (kéo, dao, gậy bóng chày).
3. **Phân tích cử chỉ & tư thế người (Pose Behavior Analysis - Tier 2 & Tier 3):**
   - **Giơ tay đầu hàng (`hands_up`):** Cổ tay vượt cao hơn vai, góc khuỷu tay mở rộng hướng lên trên.
   - **Cúi rạp / Trốn chạy sợ hãi (`fear_crouch`):** Trọng tâm hông hạ thấp, khoảng cách giữa vai và đầu gối bị co hẹp bất thường so với tư thế đứng chuẩn.
   - **Đe dọa / Xô xát (`threat_fight`):** Vận tốc chuyển động tay nhanh, hai người tiến vào vùng đệm khoảng cách gần và có cử chỉ giằng co.
   - **Tư thế giương súng (`weapon_hold`):** Cánh tay duỗi thẳng hướng về phía trước, cổ tay ở xa tâm cơ thể.
4. **Phân tích âm thanh bất thường (Audio Scene Analysis):**
   - Xử lý âm thanh dạng sóng (Waveform) qua mạng nơ-ron PANNs CNN14.
   - Phân loại chính xác tiếng súng nổ (Gunshot IDs: 58-63), tiếng kính bể vỡ (Glass IDs: 261, 262) và tiếng la hét cầu cứu (Scream IDs: 12-15).
5. **Nút bấm khẩn cấp vật lý (Physical SOS Button Integration):**
   - Cung cấp API endpoint `/api/physical-button/trigger` cho phép nút bấm vật lý dưới quầy giao dịch tích hợp trực tiếp, kích hoạt báo động cấp độ cướp (10 điểm) ngay lập tức.

### 4.2. Nhóm tính năng Đánh giá Hành vi & Chấm điểm Bất thường

1. **Bộ đệm cửa sổ trượt (Rolling Time Window):**
   - Trong điều kiện bình thường, các sự kiện hành vi được lưu trong Redis với dấu thời gian (`timestamp`).
   - Các hành vi quá hạn (mặc định sau 15 phút) sẽ tự động bị loại bỏ khỏi tổng điểm nếu không có thêm hành vi nguy hiểm mới.
2. **Cơ chế Khóa phiên cảnh báo (Alert Session Mode):**
   - Ngay khi tổng điểm vượt ngưỡng báo động cướp, hệ thống chuyển sang trạng thái `session_active = 1`.
   - Trong suốt phiên, mỗi loại hành vi chỉ được cộng điểm một lần duy nhất, ngăn chặn tình trạng camera nhìn thấy khẩu súng liên tục làm tăng điểm số lên hàng trăm điểm.
   - Hành vi mới xuất hiện lần đầu trong phiên (ví dụ: sau khi có súng thì có thêm tiếng nổ) vẫn được ghi nhận bổ sung.
3. **Giải tỏa phiên (Resolve & Reset Session):**
   - Khi cán bộ giám sát tại Trung tâm nhấn "Giải quyết" (Resolve Alert), hệ thống gửi lệnh về camera để reset toàn bộ điểm số về 0 và thu hồi token stream, đưa hệ thống về trạng thái sẵn sàng cho phiên tiếp theo.

### 4.3. Nhóm tính năng Quản lý Cảnh báo & Vòng đời Sự cố

1. **Phân loại cấp độ cảnh báo đa tầng:**
   - **Bình thường (`normal`):** Dưới 8 điểm.
   - **Cảnh báo chú ý (`attention`):** Từ 8 đến 9 điểm. Gửi thông báo nhắc nhở giám sát viên theo dõi sát camera.
   - **Báo động cướp (`robbery`):** Từ 10 điểm trở lên hoặc phát hiện vũ khí/nhấn nút khẩn cấp. Kích hoạt toàn bộ chuông còi, gửi SMS/Webhook và đẩy cảnh báo tức thì.
2. **Cơ chế xác nhận trễ chống nhiễu (Confirmation Window & Cooldown):**
   - Yêu cầu hành vi duy trì tối thiểu trong 2 giây để tránh trường hợp người qua lại đưa tay vuốt tóc bị nhận diện nhầm là giơ tay hàng.
   - Áp dụng thời gian làm nguội (`cooldown` 30 giây) tránh việc spam liên tục hàng chục webhook cho cùng một vụ việc.
3. **Chụp ảnh bằng chứng đa khung hình (Multi-Snapshot Evidence Capture):**
   - Khi báo động nổ ra, camera tự động lưu 3 ảnh liên tiếp cách nhau 300ms với độ nét gốc.
   - Mã hóa dạng Base64 truyền trực tiếp trong payload Webhook giúp Trung tâm lưu trữ ngay cả khi đường truyền video trực tiếp bị ngắt.

### 4.4. Nhóm tính năng Truyền dẫn Video Thời gian thực & Bảo mật Luồng

1. **Truyền dẫn HLS độ trễ thấp (Low-latency HLS):**
   - FFmpeg chia nhỏ luồng video thành các đoạn 1 giây (`.ts`) cùng danh sách playlist (`.m3u8`), cho phép phát mượt mà trên tất cả trình duyệt hiện đại (Chrome, Edge, Firefox, Safari) mà không cần cài plugin bên ngoài.
2. **Bảo mật Zero-Trust Stream Access Token:**
   - Luồng video giám sát không được mở công khai.
   - Chỉ khi có sự cố cảnh báo, một chuỗi token ngẫu nhiên bảo mật bằng HMAC-SHA256 được cấp với thời gian tồn tại giới hạn (`TTL` mặc định 300 giây).
   - Hết thời gian sự cố hoặc khi được giải tỏa, token lập tức vô hiệu hóa, ngăn chặn việc nhân viên xem lén đời tư hoặc lộ lọt hình ảnh nội bộ.
3. **Cơ chế hiển thị AI Overlay thời gian thực:**
   - Dữ liệu tọa độ Bounding Box của YOLOX được đẩy qua WebSocket đồng bộ với video.
   - Canvas trên frontend tự động scale và vẽ khung màu nhận diện (Màu đỏ cho vũ khí, màu vàng cho người tình nghi, màu xanh cho nhân viên).

### 4.5. Nhóm tính năng Giám sát Tập trung & Bản đồ Số GIS

1. **Bản đồ số tương tác (MapLibre GL Integration):**
   - Hiển thị vị trí trực quan của hàng trăm điểm giao dịch trên nền bản đồ số độ phân giải cao.
   - Điểm đánh dấu (Marker) phân loại theo loại hình (🏦 Ngân hàng, 🏪 Tiệm vàng) và trạng thái kết nối (🟢 Online, ⚫ Offline).
   - Khi có cảnh báo, marker chuyển sang màu đỏ rực kèm hiệu ứng sóng âm nhấp nháy động (`blink-map`), tự động điều hướng tâm bản đồ đến điểm xảy ra sự cố.
2. **Cửa sổ Khẩn cấp Robbery Modal:**
   - Tự động chiếm quyền ưu tiên hiển thị trên màn hình của giám sát viên.
   - Phát âm thanh còi hú báo động ba chu kỳ bằng Web Audio API tần số 880Hz.
   - Cho phép giám sát viên chuyển đổi giữa xem Video trực tiếp (Live HLS) và duyệt xem chi tiết 3 ảnh chụp bằng chứng.
3. **Quy trình Xác nhận & Giải quyết Sự cố (Ack & Resolve Flow):**
   - **Xác nhận (Acknowledge):** Giám sát viên đánh dấu "Đã tiếp nhận xử lý", còi hú tắt để điều phối lực lượng.
   - **Giải quyết (Resolve):** Nhập kết luận xử lý vụ việc, đóng sự cố, hệ thống tự động gọi API đồng bộ để xóa trạng thái báo động tại Camera Edge.

### 4.6. Nhóm tính năng Quản trị Thiết bị, Người dùng & Phân quyền (RBAC)

1. **Quản trị Thiết bị Camera:**
   - Thêm mới, chỉnh sửa thông tin vị trí địa lý (Kinh độ, vĩ độ), tên chi nhánh, luồng RTSP và URL API camera.
   - Mỗi camera được cấp một `Webhook Key` độc nhất; hỗ trợ tính năng tạo lại khóa mới (`Regenerate Key`) khi cần bảo mật.
2. **Phân quyền người dùng (Role-Based Access Control):**
   - **Super Admin:** Toàn quyền hệ thống, quản lý người dùng, cấu hình bảo mật.
   - **Admin:** Quản lý danh mục camera, người dùng cấp dưới, xem và xử lý cảnh báo.
   - **Operator (Vận hành viên):** Theo dõi bản đồ số, tiếp nhận cảnh báo, xác nhận sự cố, theo dõi video trực tiếp.
   - **Viewer (Người xem):** Chỉ xem dữ liệu thống kê và danh sách cảnh báo, không có quyền can thiệp hay sửa đổi.
3. **Nhật ký Hoạt động (Audit Logs):**
   - Tự động ghi lại mọi thao tác của người dùng: Đăng nhập, thêm/sửa/xóa camera, xác nhận báo động, xóa tài khoản, kèm địa chỉ IP và dấu thời gian chính xác.

---

## 5. Thang Điểm Hành Vi & Ma Trận Cảnh Báo (Scoring Engine)

### 5.1. Bảng Trọng Số Hành Vi (Behavior Matrix)

| STT | Mã hành vi (`behavior`) | Nhãn hành vi                                  | Điểm số (`score`) |     Nguồn phân tích     | Kích hoạt cướp tức thì? |
| :-: | :-------------------------- | :---------------------------------------------- | :--------------------: | :-------------------------: | :---------------------------: |
|  1  | `weapon`                  | Xuất hiện vũ khí (Súng / Dao / Mã tấu)   |      **10**      |  Hình ảnh (Model riêng)  |   **CÓ (Tức thì)**   |
|  2  | `physical_button`         | Bấm nút khẩn cấp vật lý tại quầy        |      **10**      |   Tín hiệu phần cứng   |   **CÓ (Tức thì)**   |
|  3  | `threat_fight`            | Hành vi đe dọa, xô xát, ẩu đả           |      **3**      | Hình ảnh (MediaPipe Pose) |            Không            |
|  4  | `hands_up`                | Nạn nhân/Nhân viên giơ hai tay đầu hàng |      **3**      | Hình ảnh (MediaPipe Pose) |            Không            |
|  5  | `gunshot`                 | Tiếng súng nổ                                |      **3**      |   Âm thanh (PANNs CNN14)   |            Không            |
|  6  | `mask_backpack`           | Đeo ba lô to kết hợp che kín mặt          |      **2**      |     Hình ảnh (YOLOX)     |            Không            |
|  7  | `fear_crouch`             | Người cúi rạp, ngồi bệt sợ hãi          |      **2**      | Hình ảnh (MediaPipe Pose) |            Không            |
|  8  | `glass_break`             | Tiếng đập phá, kính vỡ                    |      **1**      |   Âm thanh (PANNs CNN14)   |            Không            |
|  9  | `screaming`               | Tiếng la hét lớn, kêu cứu hoảng loạn     |      **1**      |   Âm thanh (PANNs CNN14)   |            Không            |

### 5.2. Ngưỡng Cảnh Báo & Hành Động Kích Hoạt

```mermaid
graph LR
    A[Tổng Điểm Hành Vi] -->|Điểm < 8| B[Cấp độ: NORMAL]
    A -->|8 <= Điểm < 10| C[Cấp độ: ATTENTION]
    A -->|Điểm >= 10 hoặc Vũ Khí| D[Cấp độ: ROBBERY]

    B --> B1[Ghi log cục bộ, không gửi webhook]
    C --> C1[Gửi Webhook cảnh báo chú ý, đổi màu marker vàng trên bản đồ]
    D --> D1[Gửi Webhook khẩn cấp, Bật còi hú, Bật Emergency Modal, Cấp Stream Token]
```

- **Mức Bình thường (Score < 8):** Hệ thống giám sát âm thầm, luồng RTSP chỉ chạy AI tại biên, không truyền tải dữ liệu về máy chủ trung tâm.
- **Mức Cảnh báo chú ý (8 ≤ Score < 10):** Đánh dấu trạng thái chú ý trên bản đồ, ghi nhận vào hệ thống để vận hành viên để mắt theo dõi.
- **Mức Báo động cướp (Score ≥ 10 hoặc có Vũ khí):**
  - Chuyển sang trạng thái khẩn cấp cấp quốc gia / toàn ngân hàng.
  - Cấp mã `StreamToken` mở luồng HLS cho Trung tâm.
  - Chụp tức thì 3 ảnh hiện trường gửi qua Webhook.
  - Giao diện Monitor phát còi hú và hiển thị hộp thoại khẩn cấp.

---

## 6. Thiết Kế Cơ Sở Dữ Liệu (Database Design)

Cơ sở dữ liệu được xây dựng trên PostgreSQL, đảm bảo tính toàn vẹn dữ liệu và hỗ trợ truy vấn hiệu năng cao với cấu trúc JSON linh hoạt:

```mermaid
erDiagram
    users ||--o{ users : "created_by"
    users ||--o{ alerts : "acknowledged_by"
    users ||--o{ audit_logs : "performs"
    cameras ||--o{ alerts : "belongs_to"

    users {
        string id PK "UUID"
        string username UK "Tên đăng nhập duy nhất"
        string password_hash "Mật khẩu mã hóa bcrypt"
        string full_name "Họ và tên"
        string email "Thư điện tử"
        string role "super_admin | admin | operator | viewer"
        boolean is_active "Trạng thái kích hoạt"
        float created_at "Thời gian tạo"
        float last_login "Thời gian đăng nhập cuối"
        string created_by FK "ID người tạo"
    }

    cameras {
        string id PK "Mã định danh camera (VD: CAM-001)"
        string name "Tên vị trí camera"
        string location "Địa chỉ chi nhánh"
        string type "ngan_hang | tiem_vang"
        float lat "Vĩ độ địa lý"
        float lon "Kinh độ địa lý"
        string rtsp_url "Đường dẫn RTSP camera"
        string stream_api_url "URL gọi dịch vụ SOS-Camera"
        string webhook_key "Khóa API bảo mật Webhook"
        boolean is_active "Đang kích hoạt"
        boolean is_online "Trạng thái online"
        float last_heartbeat "Lần cuối gửi tín hiệu sống"
        float created_at "Thời gian khởi tạo"
        text notes "Ghi chú bổ sung"
    }

    alerts {
        string id PK "Mã cảnh báo UUID"
        string camera_id FK "Liên kết bảng cameras"
        string alert_level "attention | robbery"
        integer total_score "Tổng điểm hành vi tại thời điểm báo"
        json behaviors "Danh sách chi tiết các hành vi cấu thành"
        float timestamp "Thời gian xảy ra sự việc"
        string stream_url "Đường dẫn luồng MJPEG"
        string stream_token "Mã token bảo mật"
        float stream_expires_at "Thời hạn hết hạn của token"
        json snapshots "Mảng 3 ảnh chụp Base64 bằng chứng"
        boolean is_acknowledged "Trạng thái đã xử lý"
        string acknowledged_by FK "Người tiếp nhận xử lý"
        float acknowledged_at "Thời điểm tiếp nhận"
        text notes "Ghi chú điều tra"
        json raw_payload "Dữ liệu webhook gốc đầy đủ"
    }

    audit_logs {
        integer id PK "Tự tăng"
        string user_id FK "Người thực hiện"
        string action "Hành động thực hiện"
        string resource_type "Loại tài nguyên (camera/user/alert)"
        string resource_id "ID tài nguyên"
        json details "Chi tiết thay đổi"
        float timestamp "Thời gian thực hiện"
        string ip_address "Địa chỉ IP người dùng"
    }
```

---

## 7. Đặc Tả Giao Diện Lập Trình (API & Webhook Specification)

### 7.1. Danh mục API Phân hệ SOS-Camera (Port 8001)

| Method   | Endpoint                          | Quyền / Xác thực | Mô tả chức năng                                                |
| :------- | :-------------------------------- | :------------------ | :----------------------------------------------------------------- |
| `GET`  | `/api/health`                   | Public              | Kiểm tra tình trạng dịch vụ Edge AI                           |
| `GET`  | `/api/config`                   | Public              | Xem cấu hình ngưỡng điểm và cài đặt camera               |
| `GET`  | `/api/status`                   | Public              | Lấy trạng thái luồng video, FPS và điểm số hiện tại      |
| `GET`  | `/api/stream/snapshot`          | Public              | Chụp một khung hình JPEG kèm Bounding Box                      |
| `GET`  | `/api/stream/info`              | Public              | Trả về URL HLS và trạng thái xác thực xem cục bộ          |
| `GET`  | `/api/stream/hls/playlist.m3u8` | Query `token`     | Cung cấp file playlist phát luồng HLS                           |
| `GET`  | `/api/stream/hls/{segment}`     | Query `token`     | Cung cấp các phân đoạn video định dạng `.ts`             |
| `GET`  | `/api/stream/token`             | Query `key`       | Cấp token xem luồng video dựa trên quyền                      |
| `POST` | `/api/alerts/{id}/resolve`      | Internal / Monitor  | Giải tỏa cảnh báo, tắt phiên chấm điểm và thu hồi token |
| `POST` | `/api/physical-button/trigger`  | Public              | Nhận tín hiệu kích hoạt từ nút bấm khẩn cấp vật lý     |
| `WS`   | `/ws/detection`                 | WebSocket           | Kênh phát liên tục tọa độ phát hiện đối tượng         |

### 7.2. Danh mục API Phân hệ SOS-Monitor (Port 8002)

| Method     | Endpoint                             | Quyền hạn            | Mô tả chức năng                                          |
| :--------- | :----------------------------------- | :--------------------- | :----------------------------------------------------------- |
| `POST`   | `/api/auth/login`                  | Public                 | Đăng nhập hệ thống, trả về JWT access token           |
| `GET`    | `/api/auth/me`                     | Logged In              | Lấy thông tin tài khoản và danh sách quyền            |
| `GET`    | `/api/dashboard/stats`             | `view_dashboard`     | Trả về tổng quan số liệu báo động, camera online     |
| `GET`    | `/api/cameras`                     | `view_cameras`       | Danh sách các camera trong toàn bộ hệ sinh thái        |
| `POST`   | `/api/cameras`                     | `manage_cameras`     | Thêm mới một camera chi nhánh                            |
| `PUT`    | `/api/cameras/{id}`                | `manage_cameras`     | Cập nhật thông số camera, tọa độ GPS                  |
| `POST`   | `/api/cameras/{id}/regenerate-key` | `manage_cameras`     | Tạo mới khóa bí mật Webhook cho camera                  |
| `DELETE` | `/api/cameras/{id}`                | `manage_cameras`     | Xóa camera khỏi hệ thống                                 |
| `POST`   | `/api/webhook/alert`               | `X-Webhook-Key`      | **Nhận thông báo cảnh báo từ các Camera Edge**  |
| `GET`    | `/api/alerts`                      | `view_alerts`        | Truy vấn lịch sử báo động kèm bộ lọc phân trang    |
| `GET`    | `/api/alerts/{id}`                 | `view_alerts`        | Xem chi tiết 1 vụ cảnh báo kèm ảnh snapshot            |
| `POST`   | `/api/alerts/{id}/acknowledge`     | `acknowledge_alerts` | Tiếp nhận hoặc Đóng giải quyết sự cố                |
| `GET`    | `/api/users`                       | `manage_users`       | Danh sách tài khoản quản trị viên và vận hành viên |
| `POST`   | `/api/users`                       | `manage_users`       | Tạo tài khoản người dùng mới                          |
| `WS`     | `/ws/alerts`                       | Logged In              | Kênh WebSocket truyền thông báo khẩn cấp tới UI       |

### 7.3. Cấu trúc Webhook Payload gửi từ Camera lên Monitor

```json
{
  "alert_id": "c1f7b892-9a3b-4e89-b1d2-094857201a4f",
  "camera": {
    "id": "CAM-001",
    "name": "Camera Sảnh Chính",
    "lat": 10.7769,
    "lon": 106.7009,
    "location": "Ngân hàng Chi nhánh Quận 1, TP.HCM"
  },
  "alert": {
    "level": "robbery",
    "total_score": 10,
    "behaviors": [
      {
        "behavior": "weapon",
        "label": "Vũ khí (súng/dao)",
        "score": 10,
        "confidence": 0.89,
        "source": "image",
        "timestamp": 1728980000.12
      }
    ],
    "timestamp": 1728980000.12,
    "timestamp_iso": "2026-10-15T14:40:00.120000"
  },
  "stream": {
    "url": "http://100.112.163.178:8001/api/stream/video?token=st_8f29d...",
    "hls_url": "http://100.112.163.178:8001/api/stream/hls/playlist.m3u8?token=st_8f29d...",
    "token": "st_8f29d1c0-...",
    "expires_at": 1728980300.12,
    "expires_iso": "2026-10-15T14:45:00.120000"
  },
  "snapshots": [
    "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQ...",
    "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQ...",
    "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQ..."
  ]
}
```

---

## 8. Quy Trình Hoạt Động Thời Gian Thực (Sequence Flow)

Quy trình khép kín từ thời điểm đối tượng xuất hiện đến khi cảnh báo được Trung tâm chỉ huy xử lý thành công:

```mermaid
sequenceDiagram
    autonumber
    actor Robber as Kẻ Cướp
    participant Cam as SOS-Camera (Edge)
    participant AI as AI & Score Engine
    participant MonitorBE as SOS-Monitor Backend
    participant DB as PostgreSQL
    actor Operator as Giám Sát Viên (Monitor UI)

    Robber->>Cam: Rút súng / Đe dọa / La hét
    Cam->>AI: Chuyển giao Frame hình ảnh & Âm thanh
    AI->>AI: Model Weapon Detector phát hiện súng (Conf: 0.91)
    AI->>AI: MediaPipe phát hiện nhân viên giơ tay (hands_up)
    AI->>AI: Tính điểm: 10 điểm (Vũ khí) -> Cấp độ: ROBBERY
    AI->>Cam: Kích hoạt Alert Manager
  
    Cam->>Cam: Sinh StreamToken (TTL: 300s, HMAC)
    Cam->>Cam: Chụp 3 khung hình Snapshot hiện trường
    Cam->>MonitorBE: HTTP POST /api/webhook/alert (Payload + 3 Base64 Snapshots)
  
    MonitorBE->>DB: Lưu sự cố vào bảng `alerts` & ghi file ảnh
    MonitorBE->>Operator: WebSocket Broadcast: Tin báo động khẩn cấp
  
    Note over Operator: Trình duyệt phát còi hú 880Hz<br/>Marker trên Map chớp nháy đỏ<br/>Mở Emergency Robbery Modal
  
    Operator->>Cam: Trình phát HLS tải playlist.m3u8?token=st_xxx
    Cam-->>Operator: Truyền luồng Video H.264/AAC trực tiếp
  
    Operator->>MonitorBE: Nhấn "Xác nhận xử lý" (Acknowledge)
    Note over Operator: Tắt còi hú, liên hệ công an khu vực
  
    Operator->>MonitorBE: Xử lý xong -> Nhấn "Giải quyết sự cố" (Resolve)
    MonitorBE->>DB: Cập nhật is_acknowledged = True, ghi chú điều tra
    MonitorBE->>Cam: POST /api/alerts/{id}/resolve
    Cam->>Cam: score_engine.end_alert_session() -> Reset điểm về 0
    Cam->>Cam: stream_manager.revoke_token() -> Hủy quyền xem video
    Note over Cam,MonitorBE: Hệ thống an toàn trở về trạng thái giám sát nền
```

---

## 9. Cấu Hình & Triển Khai Hệ Thống (Deployment & Configuration)

### 9.1. Môi trường Yêu cầu

- **Hệ điều hành:** Linux (Ubuntu 20.04/22.04 LTS hoặc RedHat/CentOS) / WSL2 trên Windows.
- **Python:** Python 3.10 trở lên.
- **Node.js:** Node.js v18.x trở lên, NPM v9.x trở lên.
- **Cơ sở dữ liệu & Bộ đệm:**
  - PostgreSQL 14+ (Port 5432)
  - Redis Server (Port 6379)
- **Công cụ Đa phương tiện:** `ffmpeg` installed trên máy chủ Camera Edge.

### 9.2. Ma trận Cổng Mạng (Port Allocation)

- **8001:** SOS-Camera Backend (FastAPI).
- **5173:** SOS-Camera Frontend (React + Vite).
- **8002:** SOS-Monitor Central Backend (FastAPI).
- **5174:** SOS-Monitor Frontend Dashboard (React + Vite).
- **8554:** RTSP Server (MediaMTX / FakeRTSP / Camera IP).

### 9.3. Vận Hành Nhanh Bằng Kịch Bản

Hệ thống được trang bị sẵn kịch bản Shell tự động hóa toàn diện:

1. **Khởi động toàn bộ 4 dịch vụ:**
   ```bash
   # Chạy với IP nội mạng (để các máy trạm trong LAN truy cập được)
   SERVER_HOST=192.168.1.100 ./start.sh
   ```
2. **Dừng toàn bộ hệ thống & dọn dẹp tiến trình rác:**
   ```bash
   ./stop.sh
   ```

---

*Tài liệu được biên soạn phục vụ công tác thiết kế kiến trúc, đánh giá bảo mật và hướng dẫn bàn giao kỹ thuật cho dự án SOSAlert.*
