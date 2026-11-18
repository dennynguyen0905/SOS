#!/bin/bash
# SOSAlert - Docker Startup Script
set -e

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BASE_DIR"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
RED='\033[0;31m'
NC='\033[0m'

# Auto-detect local LAN IP (e.g. 192.168.x.x, 10.x.x.x), fallback to localhost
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

# Save any CLI/caller-provided SERVER_HOST and RTSP_URL
CLI_SERVER_HOST="${SERVER_HOST:-}"
CLI_RTSP_URL="${RTSP_URL:-}"

# Load from .env if present (only for variables not explicitly provided via CLI)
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
fi

# If SERVER_HOST still empty, auto-detect from system (or fallback localhost)
if [ -z "$SERVER_HOST" ]; then
    SERVER_HOST="$(detect_local_ip)"
fi
export SERVER_HOST

# RTSP URL: Use user provided, or point to local MediaMTX
if [ -n "$RTSP_URL" ]; then
    export RTSP_URL
    DISPLAY_RTSP="$RTSP_URL"
else
    DISPLAY_RTSP="rtsp://${SERVER_HOST}:8554/cam1"
fi

echo ""
echo -e "${RED}╔══════════════════════════════════════════════════╗${NC}"
echo -e "${RED}║        🚨  SOSAlert - Khởi động Docker           ║${NC}"
echo -e "${RED}╚══════════════════════════════════════════════════╝${NC}"
echo -e "  Server IP/Host: ${GREEN}${SERVER_HOST}${NC}"
echo -e "  Camera RTSP:    ${GREEN}${DISPLAY_RTSP}${NC}"
echo ""

# Check Docker Compose command
if docker compose version >/dev/null 2>&1; then
    DOCKER_COMPOSE="docker compose"
elif which docker-compose >/dev/null 2>&1; then
    DOCKER_COMPOSE="docker-compose"
else
    echo -e "${RED}✘ Không tìm thấy docker compose. Vui lòng cài đặt Docker!${NC}"
    exit 1
fi

echo -e "${BLUE}▶ Đang build và khởi động các container...${NC}"
$DOCKER_COMPOSE up -d --build

echo ""
echo -e "${GREEN}╔══════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║      ✅  Tất cả containers đã khởi động!         ║${NC}"
echo -e "${GREEN}╠══════════════════════════════════════════════════╣${NC}"
echo -e "${GREEN}║  📹 SOS-Camera UI:   http://${SERVER_HOST}:5173${NC}"
echo -e "${GREEN}║  🖥  SOS-Monitor UI:  http://${SERVER_HOST}:5174${NC}"
echo -e "${GREEN}║  🔌 Camera API:      http://${SERVER_HOST}:8001${NC}"
echo -e "${GREEN}║  🔌 Monitor API:     http://${SERVER_HOST}:8002${NC}"
echo -e "${GREEN}║  📡 Camera RTSP:     ${DISPLAY_RTSP}${NC}"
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
echo -e "Xem logs:  ${YELLOW}$DOCKER_COMPOSE logs -f${NC}"
echo -e "Dừng lại:  ${YELLOW}./docker-stop.sh${NC} hoặc ${YELLOW}$DOCKER_COMPOSE down${NC}"
