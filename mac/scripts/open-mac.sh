#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"
PORT="${IELTS_PORT:-8765}"
URL="http://127.0.0.1:${PORT}/"

APP_VER="$(grep -E '^APP_VERSION\s*=' db.py 2>/dev/null | head -n1 | sed -E 's/.*"([^"]+)".*/\1/' || true)"
if command -v curl >/dev/null 2>&1; then
  HEALTH_JSON="$(curl -fsS --max-time 2 "${URL}api/health" 2>/dev/null || true)"
  if [[ -n "$HEALTH_JSON" && -n "$APP_VER" && "$HEALTH_JSON" == *"\"version\":\"${APP_VER}\""* ]]; then
    open "$URL"
    exit 0
  fi
fi

bash start-mac.sh --port "$PORT"
