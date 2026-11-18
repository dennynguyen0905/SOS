#!/bin/bash
# SOSAlert - Startup Script
# Khởi động tất cả 4 service cùng lúc

set -e
BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
RED='\033[0;31m'
NC='\033[0m'

# Tự động nhận diện IP LAN (vd 192.168.x.x, 10.x.x.x), fallback về localhost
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

# Lưu biến môi trường từ CLI nếu người dùng truyền vào
CLI_SERVER_HOST="${SERVER_HOST:-}"
CLI_RTSP_URL="${RTSP_URL:-}"
CLI_CAM_IP="${CAM_IP:-}"

# Đọc cấu hình từ .env nếu có (chỉ cho các biến chưa được truyền từ CLI)
if [ -f .env ]; then
    if [ -z "$CLI_SERVER_HOST" ]; then
        ENV_HOST=$(grep -E '^\s*SERVER_HOST=' .env 2>/dev/null | cut -d '=' -f2- | tr -d ' "\r\n')
        [ -n "$ENV_HOST" ] && SERVER_HOST="$ENV_HOST"
    else
        SERVER_HOST="$CLI_SERVER_HOST"
    fi

    if [ -z "$CLI_RTSP_URL" ]; then
        ENV_RTSP=$(grep -E '^\s*RTSP_URL=' .env 2>/dev/null | cut -d '=' -f2- | tr -d ' "\r\n')
        [ -n "$ENV_RTSP" ] && RTSP_URL="$ENV_RTSP"
    else
        RTSP_URL="$CLI_RTSP_URL"
    fi

    if [ -z "$CLI_CAM_IP" ]; then
        ENV_CAM=$(grep -E '^\s*CAM_IP=' .env 2>/dev/null | cut -d '=' -f2- | tr -d ' "\r\n')
        [ -n "$ENV_CAM" ] && CAM_IP="$ENV_CAM"
    else
        CAM_IP="$CLI_CAM_IP"
    fi
fi

# IP của server (tự động nhận diện IP LAN của máy nếu không truyền, fallback về localhost)
if [ -z "$SERVER_HOST" ]; then
    SERVER_HOST="$(detect_local_ip)"
fi
export SERVER_HOST                     # dùng bởi 2 backend (config.py) + vite.config.js
export VITE_SERVER_HOST="$SERVER_HOST"  # dùng bởi code frontend (import.meta.env)

# IP Camera RTSP (mặc định cùng host server, hoặc camera ngoài)
CAM_IP="${CAM_IP:-$SERVER_HOST}"
RTSP_URL="${RTSP_URL:-rtsp://${CAM_IP}:8554/cam1}"
export RTSP_URL

echo ""
echo -e "${RED}╔══════════════════════════════════════════════════╗${NC}"
echo -e "${RED}║        🚨  SOSAlert - Khởi động Hệ Thống         ║${NC}"
echo -e "${RED}╚══════════════════════════════════════════════════╝${NC}"
echo -e "  Server IP: ${GREEN}${SERVER_HOST}${NC}"
echo -e "  Camera IP: ${GREEN}${CAM_IP}${NC} (${RTSP_URL})"
echo ""
redis-cli flushall 2>/dev/null || true

# Check RTSP is running
echo -e "${YELLOW}▶ Kiểm tra RTSP camera (${CAM_IP}:8554)...${NC}"
if nc -z "$CAM_IP" 8554 2>/dev/null || (exec 3<>"/dev/tcp/$CAM_IP/8554") 2>/dev/null; then
    echo -e "${GREEN}  ✔ RTSP camera đang online tại ${RTSP_URL}${NC}"
else
    echo -e "${YELLOW}  ⚠ Chưa kết nối được RTSP tại ${CAM_IP}:8554 - Hãy kiểm tra camera thực${NC}"
fi

echo ""

# Ưu tiên Python trong virtualenv (venv/) của từng backend, nếu có
pick_python() {
    if [ -x "$1/venv/bin/python" ]; then
        echo "$1/venv/bin/python"
    else
        echo "python3"
    fi
}

echo -e "${BLUE}▶ Khởi động SOS-Monitor Backend (port 8002)...${NC}"
cd "$BASE_DIR/SOS-Monitor/backend"
"$(pick_python "$BASE_DIR/SOS-Monitor/backend")" main.py &
MONITOR_BE_PID=$!
echo -e "${GREEN}  ✔ Monitor Backend PID: $MONITOR_BE_PID${NC}"

sleep 1

echo -e "${BLUE}▶ Khởi động SOS-Camera Backend (port 8001)...${NC}"
cd "$BASE_DIR/SOS-Camera/backend"
"$(pick_python "$BASE_DIR/SOS-Camera/backend")" main.py &
CAMERA_BE_PID=$!
echo -e "${GREEN}  ✔ Camera Backend PID: $CAMERA_BE_PID${NC}"

sleep 2

echo -e "${BLUE}▶ Khởi động SOS-Monitor Frontend (port 5174)...${NC}"
cd "$BASE_DIR/SOS-Monitor/frontend"
npm run dev &
MONITOR_FE_PID=$!
echo -e "${GREEN}  ✔ Monitor Frontend PID: $MONITOR_FE_PID${NC}"

echo -e "${BLUE}▶ Khởi động SOS-Camera Frontend (port 5173)...${NC}"
cd "$BASE_DIR/SOS-Camera/frontend"
npm run dev &
CAMERA_FE_PID=$!
echo -e "${GREEN}  ✔ Camera Frontend PID: $CAMERA_FE_PID${NC}"

# Hàm dọn dẹp toàn bộ process khi script dừng
cleanup() {
    echo ""
    echo -e "${RED}Đang dừng tất cả service và dọn dẹp process con...${NC}"
    kill $MONITOR_BE_PID $CAMERA_BE_PID $MONITOR_FE_PID $CAMERA_FE_PID 2>/dev/null || true
    
    # Force kill các process con có thể bị kẹt lại (như Python multiprocessing, ffmpeg, vite)
    pkill -9 -f "SOS-Camera/backend.*python" 2>/dev/null || true
    pkill -9 -f "SOS-Monitor/backend.*python" 2>/dev/null || true
    #pkill -9 -f "ffmpeg.*rtsp" 2>/dev/null || true
    pkill -9 -f "vite" 2>/dev/null || true
}

# Kiểm tra service nào đã chết ngay sau khi khởi động
sleep 4
FAILED=0
for entry in "Monitor Backend:$MONITOR_BE_PID" "Camera Backend:$CAMERA_BE_PID" \
             "Monitor Frontend:$MONITOR_FE_PID" "Camera Frontend:$CAMERA_FE_PID"; do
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
echo -e "${GREEN}║  📹 SOS-Camera UI:   http://${SERVER_HOST}:5173${NC}"
echo -e "${GREEN}║  🖥  SOS-Monitor UI:  http://${SERVER_HOST}:5174${NC}"
echo -e "${GREEN}║  🔌 Camera API:      http://${SERVER_HOST}:8001${NC}"
echo -e "${GREEN}║  🔌 Monitor API:     http://${SERVER_HOST}:8002${NC}"
if [ "$SERVER_HOST" != "localhost" ] && [ "$SERVER_HOST" != "127.0.0.1" ]; then
echo -e "${GREEN}╠══════════════════════════════════════════════════╣${NC}"
echo -e "${GREEN}║  🏠 Truy cập Local:  http://localhost:5173       ║${NC}"
echo -e "${GREEN}║                      http://localhost:5174       ║${NC}"
fi
echo -e "${GREEN}╠══════════════════════════════════════════════════╣${NC}"
echo -e "${GREEN}║  👤 Tài khoản mặc định:                          ║${NC}"
echo -e "${GREEN}║     admin / Admin@SOS2024!                       ║${NC}"
echo -e "${GREEN}╚══════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "Nhấn ${RED}Ctrl+C${NC} để dừng tất cả service"

# Wait and cleanup on exit
trap "cleanup; exit 0" SIGINT SIGTERM

wait
