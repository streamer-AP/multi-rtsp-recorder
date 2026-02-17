#!/bin/bash
set -e

echo "Starting Multi RTSP Recorder..."

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

# Check if already running via systemd
if systemctl is-active --quiet rtsp-recorder 2>/dev/null; then
    echo "Service is already running via systemd."
    echo "Use 'systemctl status rtsp-recorder' to check status."
    exit 0
fi

# Start via systemd
if systemctl list-unit-files rtsp-recorder.service &>/dev/null; then
    sudo systemctl start rtsp-recorder
    echo "Service started via systemd."
    sleep 2
    systemctl status rtsp-recorder --no-pager
else
    # Fallback: run directly
    echo "Systemd service not found, starting directly..."
    cd "$PROJECT_DIR"
    nohup python3 main.py > /data/logs/rtsp-recorder-stdout.log 2>&1 &
    echo "Started with PID: $!"
fi
