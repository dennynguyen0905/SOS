#!/usr/bin/env bash
# Tạo venv và cài thư viện (Linux / server):  bash setup_venv.sh
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3.11}
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c "import torch, ultralytics; print('torch', torch.__version__, '| cuda', torch.cuda.is_available(), '| ultralytics', ultralytics.__version__)"
echo "Xong. Kich hoat: source .venv/bin/activate"
