#!/bin/bash
# Script để tắt toàn bộ service (Frontend, Backend, và các tiến trình con) của SOSAlert

GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${RED}Đang dừng toàn bộ hệ thống SOSAlert...${NC}"

# Kill start.sh process
pkill -f "start\.sh" 2>/dev/null || true

# Force kill Python backend processes
pkill -9 -f "SOS-Camera/backend.*python" 2>/dev/null
pkill -9 -f "SOS-Monitor/backend.*python" 2>/dev/null

# Force kill Frontend (Vite/Node) processes
pkill -9 -f "vite" 2>/dev/null

# Force kill any lingering FFmpeg RTSP streams started by the camera AI
# pkill -9 -f "ffmpeg.*rtsp" 2>/dev/null

echo -e "${GREEN}Đã tắt tất cả các service thành công!${NC}"
