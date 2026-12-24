# Mã huấn luyện mô hình phát hiện vũ khí (SOSAlert)

Thư mục này chứa mã và cấu hình để **huấn luyện lại** các lần train được trình bày trong báo cáo. Có thêm script **đánh giá lại** chúng trên cùng một tập test.

Mỗi file cấu hình được sinh từ `args.yaml` thật của lần train đó. `args.yaml` là file Ultralytics tự ghi khi train; bản gốc giữ nguyên trong `configs/original_args/`. Khi sinh cấu hình, chỉ đường dẫn server được thay bằng đường dẫn tương đối, còn mọi siêu tham số giữ đúng như lúc train.

## Cấu trúc

```
training/
├── README.md
├── requirements.txt         # torch 2.11 (CUDA 12.8), ultralytics 8.4.244, ...
├── setup_venv.ps1 / .sh     # tạo .venv và cài thư viện
├── train.py                 # chạy một lần train từ file cấu hình
├── configs/
│   ├── R2_yolov8n_1280.yaml
│   ├── R3_yolo26s_960.yaml
│   ├── R4_E1_yolov8m_960.yaml
│   ├── R5_E2_room_ft.yaml
│   ├── R6_E3_ft_room.yaml
│   └── original_args/       # args.yaml gốc của từng lần (+ launch_config.json của R3)
├── data/                    # file mô tả dữ liệu (data yaml) cho từng lần
├── eval/eval_same_test.py   # đánh giá lại mọi mô hình trên cùng tập test
├── tools/
│   ├── make_room_train.py   # tạo room_train.txt (79 ảnh phòng × 12) cho E3
│   └── verify_dataset.py    # kiểm tra số ảnh/nhãn của weapon-det-aug
└── weights/                 # đặt best.pt của E1 vào đây khi chạy R5/R6
```

## Các lần train

| Mã | Cấu hình | Khởi tạo | Dữ liệu | imgsz | Phần cứng gốc |
|---|---|---|---|---|---|
| R1 | (không có: mô hình công khai Kaggle, không do tôi train) | | Kaggle "threat-detection", 4 lớp | 640 | |
| R2 | `configs/R2_yolov8n_1280.yaml` | yolov8n.pt (COCO) | train-weapon-00, 5 lớp | 1280 | 1 GPU |
| R3 | `configs/R3_yolo26s_960.yaml` | yolo26s.pt (COCO) | weapon-det-aug bản 26/10 | 960 | 1 × RTX 6000 Ada |
| R4 = E1 | `configs/R4_E1_yolov8m_960.yaml` | yolov8m.pt (COCO) | weapon-det-aug 80k | 960 | 3 × RTX 6000 Ada (DDP) |
| R5 = E2 | `configs/R5_E2_room_ft.yaml` | best.pt của E1 | E1 + ảnh phòng tự thu thập | 960 | 1 × RTX 6000 Ada |
| R6 = E3 | `configs/R6_E3_ft_room.yaml` | best.pt của E1 | E1 + 79 ảnh phòng đã duyệt × 12 | 960 | 1 × RTX 6000 Ada |

Các điểm chung của mọi lần train:
- Fine-tune toàn bộ mạng: `freeze: null`. `dropout: 0.0`, vì mạng phát hiện YOLO không có lớp dropout.
- Lịch learning rate cosine (`cos_lr: true`) và AMP (FP16).
- Augment online: mosaic 1.0, HSV, scale 0.5, lật ngang 0.5. Riêng R2 có thêm xoay ±5°.
- Từ R3 trở đi `degrees: 0`, vì bộ dữ liệu đã có sẵn biến thể xoay ±25° và biến dạng phối cảnh (augment offline).

## Cài đặt

Cần Python 3.11 và driver NVIDIA hỗ trợ CUDA 12.8.

```powershell
# Windows
powershell -ExecutionPolicy Bypass -File setup_venv.ps1
.\.venv\Scripts\Activate.ps1
```
```bash
# Linux / server
bash setup_venv.sh
source .venv/bin/activate
```

## Chạy

`--data-root` là thư mục bộ dữ liệu: thư mục chứa `train/`, `val/`, `test/` và các file danh sách `.txt` (ví dụ `train_oversample.txt`).

```bash
# Xem cấu hình sẽ dùng, không train
python train.py configs/R4_E1_yolov8m_960.yaml --data-root D:/weapon-det-aug --dry-run

# Kiểm tra pipeline: 1 epoch trên 1% dữ liệu
python train.py configs/R4_E1_yolov8m_960.yaml --data-root D:/weapon-det-aug --smoke

# E1 đúng như gốc: 3 GPU, batch 48
python train.py configs/R4_E1_yolov8m_960.yaml --data-root D:/weapon-det-aug

# E1 trên 1 GPU ít VRAM hơn
python train.py configs/R4_E1_yolov8m_960.yaml --data-root D:/weapon-det-aug --device 0 --batch 16

# E3: tạo danh sách ảnh phòng, rồi fine-tune từ best.pt của E1
python tools/make_room_train.py --data-root D:/weapon-det-aug --repeat 12
python train.py configs/R6_E3_ft_room.yaml --data-root D:/weapon-det-aug --model weights/E1_best.pt

# Chạy tiếp sau khi bị ngắt
python train.py configs/R6_E3_ft_room.yaml --data-root D:/weapon-det-aug --resume
```

Kết quả nằm trong `runs/<tên lần train>/`: `weights/best.pt`, `results.csv`, các đường cong và ma trận nhầm lẫn.

## Đánh giá lại trên cùng tập test

```bash
python eval/eval_same_test.py
```

Cách đánh giá:
- Hai tập test: test công khai (`weapon-det-aug/test`, 5.006 ảnh) và test tự thu thập (`web-split/test`, 102 ảnh). Test tự thu thập chạy hai chế độ: cả khung, và chia mảnh 2×2 như hệ thống web.
- conf 0.001, IoU NMS 0.7, FP16, AP nội suy 101 điểm.
- Các lớp được gộp về gun / knife / blunt_object để so được các mô hình có bộ lớp khác nhau.
- Đường dẫn mô hình và tập test khai báo ở đầu file (`MODELS`, `TESTS`). Sửa cho đúng máy trước khi chạy.

## Ghi chú, những chỗ còn cần xác minh

- **R3** dùng `weapon-det-aug` bản ngày 26/10, gồm 65.843 ảnh train. Tên file danh sách giống E1 (`train_oversample.txt`) nhưng nội dung khác, nên cần đúng bản danh sách của ngày đó.
- **R5 (E2)** trên server dùng `data_room_full.yaml`, file này chưa được kéo về. `data/weapon_det_aug_E2_room.yaml` tương ứng bản cục bộ `data_room.yaml`, nên số lần lặp ảnh phòng còn cần xác minh.
- **R2:** số ảnh của bộ train-weapon-00 còn cần xác minh.
- **Phiên bản Ultralytics lúc train**, ghi trong khoá `ultralytics_goc` của mỗi cấu hình: R2/R3 8.4.115, E1 8.4.183, E2/E3 8.4.244. `requirements.txt` cài 8.4.244; các siêu tham số trong cấu hình đều có ở cả ba bản.
- **Bộ dữ liệu `weapon-det-aug`** (gộp nguồn, chia train/val/test theo nhóm nguồn, augment offline) đã được dựng sẵn từ trước; nhật ký dựng nằm trong `weapon-det-aug/report.txt`. Thư mục này chỉ chứa phần huấn luyện và đánh giá.
