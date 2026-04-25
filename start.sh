#!/bin/bash
set -e

cd "$(dirname "$0")"

if ! python3 -c "import flask, yt_dlp" 2>/dev/null; then
  echo "Installing dependencies..."
  pip3 install flask yt-dlp --break-system-packages -q
fi

# Kill any process already using port 8080
lsof -ti :8080 | xargs kill -9 2>/dev/null || true

echo "Starting YouTube Downloader at http://127.0.0.1:8080"
open "http://127.0.0.1:8080" 2>/dev/null &
python3 app.py
