#!/usr/bin/env bash
ROOT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "$ROOT_DIR"
bash setup-mac.sh
STATUS=$?
echo
read -r -p "Setup finished (status $STATUS). Press Return to close this window. " _
exit "$STATUS"
