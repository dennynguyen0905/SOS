#!/bin/bash
# Dừng bản gộp SOSAlert (backend 8000 + frontend 5273).

GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${RED}Đang dừng SOSAlert (bản gộp)...${NC}"

pkill -f "sosalert-master/start[.]sh" 2>/dev/null || true
pkill -9 -f "uvicorn main:app.*--port 8000" 2>/dev/null
pkill -9 -f "vite.*--port 5273" 2>/dev/null

echo -e "${GREEN}Đã tắt SOSAlert.${NC}"
