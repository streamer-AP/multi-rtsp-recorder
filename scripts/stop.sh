#!/bin/bash

echo "Stopping Multi RTSP Recorder..."

# Stop via systemd
if systemctl is-active --quiet rtsp-recorder 2>/dev/null; then
    sudo systemctl stop rtsp-recorder
    echo "Service stopped via systemd."
else
    # Fallback: find and kill the main process
    PID=$(pgrep -f "python3.*main.py" 2>/dev/null | head -1)
    if [ -n "$PID" ]; then
        echo "Sending SIGTERM to PID $PID..."
        kill "$PID"
        # Wait for graceful shutdown
        for i in $(seq 1 30); do
            if ! kill -0 "$PID" 2>/dev/null; then
                echo "Process stopped."
                break
            fi
            sleep 1
        done
        # Force kill if still running
        if kill -0 "$PID" 2>/dev/null; then
            echo "Force killing..."
            kill -9 "$PID"
        fi
    else
        echo "No running RTSP Recorder found."
    fi
fi

# Clean up any orphaned FFmpeg processes started by the recorder
ORPHANS=$(pgrep -f "ffmpeg.*rtsp://" 2>/dev/null || true)
if [ -n "$ORPHANS" ]; then
    echo "Cleaning up orphaned FFmpeg processes..."
    echo "$ORPHANS" | xargs kill 2>/dev/null || true
    sleep 3
    echo "$ORPHANS" | xargs kill -9 2>/dev/null || true
fi

echo "Done."
