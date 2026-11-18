#!/bin/bash
# SOSAlert - Docker Stop Script
set -e

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BASE_DIR"

GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${RED}Đang dừng toàn bộ container SOSAlert...${NC}"

if docker compose version >/dev/null 2>&1; then
    docker compose down
elif which docker-compose >/dev/null 2>&1; then
    docker-compose down
fi

echo -e "${GREEN}Đã tắt tất cả các container thành công!${NC}"
