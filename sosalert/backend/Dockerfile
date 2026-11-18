FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    libportaudio2 \
    git \
    build-essential \
    cmake \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir --upgrade pip setuptools wheel

# YOLOX setup.py cần torch import được lúc build.
RUN pip install --no-cache-dir "numpy>=1.24.0,<2.0.0" torch torchvision
RUN pip install --no-cache-dir --no-build-isolation --no-deps "yolox>=0.3.0"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Model nặng (yolox_*.pth, models/weapon, models/audio) mount từ ngoài vào,
# xem docker-compose.yml — không copy vào image.
RUN mkdir -p /app/snapshots /app/hls_output

EXPOSE 8000

# Migration (alembic upgrade head) KHÔNG tự chạy ở đây — chạy tay, có backup
# trước, theo sosalert/README.md. Tự chạy trong CMD rủi ro sửa schema DB
# thật ngoài ý muốn mỗi lần container khởi động lại.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
