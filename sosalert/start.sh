#!/bin/bash
# SOSAlert (bản gộp) - Startup Script
# Thay cho root start.sh: MỘT backend (8000) + MỘT frontend (5273), không còn
# Monitor(8002)/Camera(8001) hay Redis riêng. Dùng khi chạy trực tiếp bằng
# Python/npm, không qua Docker (xem docker-compose.yml cho bản container).

set -e
BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
RED='\033[0;31m'
NC='\033[0m'

detect_local_ip() {
    local ip=""
    if command -v ip >/dev/null 2>&1; then
        ip=$(ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if ($i=="src") print $(i+1)}')
    fi
    if [ -z "$ip" ] && command -v hostname >/dev/null 2>&1; then
        for addr in $(hostname -I 2>/dev/null); do
            if [[ ! "$addr" =~ ^172\.(1[7-9]|2[0-9]|3[0-1])\. ]] && [[ ! "$addr" =~ ^127\. ]]; then
                ip="$addr"
                break
            fi
        done
        [ -z "$ip" ] && ip=$(hostname -I 2>/dev/null | awk '{print $1}')
    fi
    echo "${ip:-localhost}"
}

CLI_SERVER_HOST="${SERVER_HOST:-}"
if [ -f .env ] && [ -z "$CLI_SERVER_HOST" ]; then
    ENV_HOST=$(grep -E '^\s*SERVER_HOST=' .env 2>/dev/null | cut -d '=' -f2- | tr -d ' "\r\n')
    [ -n "$ENV_HOST" ] && SERVER_HOST="$ENV_HOST"
fi
[ -z "$SERVER_HOST" ] && SERVER_HOST="$(detect_local_ip)"
export SERVER_HOST
export VITE_API_BASE="${VITE_API_BASE:-http://${SERVER_HOST}:8000}"

echo ""
echo -e "${RED}╔══════════════════════════════════════════════════╗${NC}"
echo -e "${RED}║        🚨  SOSAlert - Khởi động (bản gộp)        ║${NC}"
echo -e "${RED}╚══════════════════════════════════════════════════╝${NC}"
echo -e "  Server IP: ${GREEN}${SERVER_HOST}${NC}"
echo ""

pick_python() {
    if [ -x "$1/venv/bin/python" ]; then
        echo "$1/venv/bin/python"
    elif [ -x "$1/venv/Scripts/python.exe" ]; then
        echo "$1/venv/Scripts/python.exe"
    else
        echo "python3"
    fi
}

echo -e "${BLUE}▶ Khởi động SOSAlert Backend (port 8000)...${NC}"
cd "$BASE_DIR/backend"
"$(pick_python "$BASE_DIR/backend")" -m uvicorn main:app --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!
echo -e "${GREEN}  ✔ Backend PID: $BACKEND_PID${NC}"

sleep 2

echo -e "${BLUE}▶ Khởi động SOSAlert Frontend (port 5273)...${NC}"
cd "$BASE_DIR/frontend"
npm run dev -- --port 5273 &
FRONTEND_PID=$!
echo -e "${GREEN}  ✔ Frontend PID: $FRONTEND_PID${NC}"

cleanup() {
    echo ""
    echo -e "${RED}Đang dừng tất cả service và dọn dẹp process con...${NC}"
    kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true
    pkill -9 -f "sosalert/backend.*uvicorn" 2>/dev/null || true
    pkill -9 -f "sosalert/frontend.*vite" 2>/dev/null || true
}

sleep 4
FAILED=0
for entry in "Backend:$BACKEND_PID" "Frontend:$FRONTEND_PID"; do
    name="${entry%%:*}"; pid="${entry##*:}"
    if ! kill -0 "$pid" 2>/dev/null; then
        echo -e "${RED}  ✘ $name (PID $pid) đã dừng - xem lỗi ở trên${NC}"
        FAILED=1
    fi
done
if [ "$FAILED" -eq 1 ]; then
    echo -e "${RED}✘ Một số service khởi động thất bại.${NC}"
    cleanup
    exit 1
fi

echo ""
echo -e "${GREEN}╔══════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║           ✅  Hệ thống đã khởi động!             ║${NC}"
echo -e "${GREEN}╠══════════════════════════════════════════════════╣${NC}"
echo -e "${GREEN}║  🖥  SOSAlert UI:    http://${SERVER_HOST}:5273${NC}"
echo -e "${GREEN}║  🔌 SOSAlert API:   http://${SERVER_HOST}:8000${NC}"
echo -e "${GREEN}╠══════════════════════════════════════════════════╣${NC}"
echo -e "${GREEN}║  👤 Tài khoản mặc định:                          ║${NC}"
echo -e "${GREEN}║     admin / Admin@SOS2024!                       ║${NC}"
echo -e "${GREEN}╚══════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "Nhấn ${RED}Ctrl+C${NC} để dừng tất cả service"

trap "cleanup; exit 0" SIGINT SIGTERM
wait
