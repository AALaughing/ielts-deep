#!/usr/bin/env bash
ROOT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "$ROOT_DIR"
bash open-mac.sh
STATUS=$?
echo
read -r -p "IELTS Local stopped (status $STATUS). Press Return to close this window. " _
exit "$STATUS"
