#!/bin/bash

echo "=== Multi RTSP Recorder Status ==="
echo ""

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

# Detect output directory from config if possible
if command -v python3 &>/dev/null && [ -f "$PROJECT_DIR/config.yaml" ]; then
    DATA_DIR=$(python3 -c "
import yaml
try:
    with open('$PROJECT_DIR/config.yaml') as f:
        c = yaml.safe_load(f)
    print(c.get('recording',{}).get('output_dir','/data/recordings'))
except: print('/data/recordings')
" 2>/dev/null)
    LOG_FILE=$(python3 -c "
import yaml
try:
    with open('$PROJECT_DIR/config.yaml') as f:
        c = yaml.safe_load(f)
    print(c.get('logging',{}).get('file','/data/logs/rtsp-recorder.log'))
except: print('/data/logs/rtsp-recorder.log')
" 2>/dev/null)
else
    DATA_DIR="/data/recordings"
    LOG_FILE="/data/logs/rtsp-recorder.log"
fi

STATUS_DIR="$(dirname "$DATA_DIR")/status"

# 1. Service status
echo "1. Service Status:"
if systemctl is-active --quiet rtsp-recorder 2>/dev/null; then
    systemctl status rtsp-recorder --no-pager | head -5
else
    PID=$(pgrep -f "python3.*main.py" 2>/dev/null | head -1)
    if [ -n "$PID" ]; then
        echo "   Running directly (PID: $PID)"
    else
        echo "   NOT RUNNING"
    fi
fi

# 2. Process count (dynamically detect expected count)
echo ""
echo "2. Process Count:"
FFMPEG_COUNT=$(pgrep -f "ffmpeg.*rtsp://" 2>/dev/null | wc -l)
if command -v python3 &>/dev/null && [ -f "$PROJECT_DIR/config.yaml" ]; then
    EXPECTED=$(python3 -c "
import yaml
try:
    with open('$PROJECT_DIR/config.yaml') as f:
        c = yaml.safe_load(f)
    print(len([s for s in c.get('streams',[]) if s.get('enabled',True)]))
except: print('?')
" 2>/dev/null)
else
    EXPECTED="?"
fi
echo "   FFmpeg processes: $FFMPEG_COUNT"
echo "   Expected: $EXPECTED"

# 3. Disk space
echo ""
echo "3. Disk Usage:"
if [ -d "$DATA_DIR" ]; then
    df -h "$DATA_DIR" | tail -1
else
    echo "   Recording directory not found: $DATA_DIR"
fi

# 4. Today's files (dynamically discover camera directories)
echo ""
echo "4. Today's Files:"
today=$(date +%Y%m%d)
total_files=0
if [ -d "$DATA_DIR" ]; then
    for cam_dir in "$DATA_DIR"/*/; do
        [ -d "$cam_dir" ] || continue
        cam_name=$(basename "$cam_dir")
        dir="$cam_dir$today"
        if [ -d "$dir" ]; then
            count=$(find "$dir" -name "*.mp4" 2>/dev/null | wc -l)
        else
            count=0
        fi
        total_files=$((total_files + count))
        printf "   %-20s %d files\n" "$cam_name" "$count"
    done
fi
echo "   Total: $total_files files"

# 5. Status files
echo ""
echo "5. Camera Status:"
if [ -d "$STATUS_DIR" ]; then
    for f in "$STATUS_DIR"/*.json; do
        if [ -f "$f" ]; then
            name=$(python3 -c "import json; d=json.load(open('$f')); print(d.get('camera_name','?'))" 2>/dev/null)
            status=$(python3 -c "import json; d=json.load(open('$f')); print(d.get('status','?'))" 2>/dev/null)
            hb=$(python3 -c "import json; d=json.load(open('$f')); print(d.get('last_heartbeat','?'))" 2>/dev/null)
            printf "   %-20s status=%-10s heartbeat=%s\n" "$name" "$status" "$hb"
        fi
    done
else
    echo "   No status files found"
fi

# 6. Recent errors
echo ""
echo "6. Recent Errors (last 10):"
if [ -f "$LOG_FILE" ]; then
    grep "ERROR\|CRITICAL" "$LOG_FILE" | tail -10
    ERROR_COUNT=$(grep -c "ERROR\|CRITICAL" "$LOG_FILE" 2>/dev/null || echo 0)
    echo "   Total errors in log: $ERROR_COUNT"
else
    echo "   No log file found"
fi

echo ""
echo "=== End Status ==="
