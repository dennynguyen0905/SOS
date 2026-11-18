#!/bin/bash
# Dừng bản gộp SOSAlert (backend 8000 + frontend 5273).

GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${RED}Đang dừng SOSAlert (bản gộp)...${NC}"

pkill -f "sosalert/start\.sh" 2>/dev/null || true
pkill -9 -f "sosalert/backend.*uvicorn" 2>/dev/null
pkill -9 -f "sosalert/frontend.*vite" 2>/dev/null

echo -e "${GREEN}Đã tắt SOSAlert.${NC}"
