FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install system dependencies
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

# Upgrade packaging tools
RUN pip install --no-cache-dir --upgrade pip setuptools wheel

# Step 1: Pre-install numpy and torch/torchvision.
# YOLOX setup.py requires torch to be importable at build time.
RUN pip install --no-cache-dir "numpy>=1.24.0,<2.0.0" torch torchvision

# Step 2: Install YOLOX with --no-build-isolation and --no-deps
# --no-deps prevents trying to install legacy pinned onnxruntime==1.8.0
RUN pip install --no-cache-dir --no-build-isolation --no-deps "yolox>=0.3.0"

# Step 3: Install remaining dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code and pretrained weights
COPY . .

# Ensure data directories exist
RUN mkdir -p /app/snapshots /app/hls_output

EXPOSE 8001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
