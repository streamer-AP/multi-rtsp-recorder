#!/bin/bash
# =============================================================================
# multi-rtsp-recorder watchdog
# Independent health checker. Run via systemd timer or cron.
# Checks: service status, FFmpeg process count, heartbeat freshness, disk usage.
# Supports automatic restart (rate-limited) and optional webhook alerts.
# =============================================================================

set -euo pipefail

# --- Configuration -----------------------------------------------------------
SERVICE_NAME="rtsp-recorder"
HEARTBEAT_DIR="/tmp/rtsp-recorder"
HEARTBEAT_MAX_AGE=120          # seconds before heartbeat is considered stale
DISK_WARN_THRESHOLD=85         # percent
DISK_CRIT_THRESHOLD=95         # percent
MAX_RESTARTS_PER_HOUR=3
RESTART_STATE_FILE="/tmp/rtsp-watchdog-restarts"
WEBHOOK_URL="${WATCHDOG_WEBHOOK_URL:-}"  # set via env var to enable alerts

# Detect project directory (works when installed in /opt or alongside scripts/)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$SCRIPT_DIR/../config.yaml" ]; then
    PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
elif [ -f "/opt/multi-rtsp-recorder/config.yaml" ]; then
    PROJECT_DIR="/opt/multi-rtsp-recorder"
else
    PROJECT_DIR=""
fi

# Try to read output_dir from config
if [ -n "$PROJECT_DIR" ] && command -v python3 &>/dev/null; then
    DATA_DIR=$(python3 -c "
import yaml
try:
    with open('$PROJECT_DIR/config.yaml') as f:
        c = yaml.safe_load(f)
    print(c.get('recording',{}).get('output_dir','/data/recordings'))
except: print('/data/recordings')
" 2>/dev/null)
else
    DATA_DIR="/data/recordings"
fi

# --- Helper functions --------------------------------------------------------
ISSUES=()

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

alert() {
    local msg="$1"
    ISSUES+=("$msg")
    log "ALERT: $msg"

    if [ -n "$WEBHOOK_URL" ]; then
        local payload
        payload=$(printf '{"text":"[watchdog] %s"}' "$msg")
        curl -s -X POST -H "Content-Type: application/json" \
             -d "$payload" "$WEBHOOK_URL" >/dev/null 2>&1 || true
    fi
}

can_restart() {
    # Rate-limit restarts to MAX_RESTARTS_PER_HOUR
    local now
    now=$(date +%s)
    local cutoff=$((now - 3600))

    # Read previous timestamps, filter recent ones
    local recent=0
    if [ -f "$RESTART_STATE_FILE" ]; then
        while IFS= read -r ts; do
            if [ "$ts" -ge "$cutoff" ] 2>/dev/null; then
                recent=$((recent + 1))
            fi
        done < "$RESTART_STATE_FILE"
    fi

    if [ "$recent" -ge "$MAX_RESTARTS_PER_HOUR" ]; then
        return 1
    fi
    return 0
}

record_restart() {
    echo "$(date +%s)" >> "$RESTART_STATE_FILE"
    # Trim old entries
    local now
    now=$(date +%s)
    local cutoff=$((now - 3600))
    if [ -f "$RESTART_STATE_FILE" ]; then
        local tmp="${RESTART_STATE_FILE}.tmp"
        awk -v c="$cutoff" '$1 >= c' "$RESTART_STATE_FILE" > "$tmp" 2>/dev/null || true
        mv "$tmp" "$RESTART_STATE_FILE" 2>/dev/null || true
    fi
}

do_restart() {
    if can_restart; then
        log "Attempting service restart..."
        record_restart
        sudo systemctl restart "$SERVICE_NAME" 2>/dev/null && \
            log "Service restarted successfully" || \
            alert "Failed to restart $SERVICE_NAME"
    else
        alert "Restart rate limit reached ($MAX_RESTARTS_PER_HOUR/hour). Manual intervention required."
    fi
}

# --- Checks ------------------------------------------------------------------

check_service() {
    log "Checking service status..."
    if systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
        log "  Service is active."
    else
        alert "Service $SERVICE_NAME is NOT running!"
        do_restart
        return 1
    fi
    return 0
}

check_ffmpeg_processes() {
    log "Checking FFmpeg processes..."
    local count
    count=$(pgrep -f "ffmpeg.*rtsp://" 2>/dev/null | wc -l)

    local expected="?"
    if [ -n "$PROJECT_DIR" ] && command -v python3 &>/dev/null; then
        expected=$(python3 -c "
import yaml
try:
    with open('$PROJECT_DIR/config.yaml') as f:
        c = yaml.safe_load(f)
    print(len([s for s in c.get('streams',[]) if s.get('enabled',True)]))
except: print('0')
" 2>/dev/null)
    fi

    log "  FFmpeg processes: $count (expected: $expected)"

    if [ "$expected" != "?" ] && [ "$count" -eq 0 ] && [ "$expected" -gt 0 ]; then
        alert "No FFmpeg processes running (expected $expected)!"
        do_restart
        return 1
    elif [ "$expected" != "?" ] && [ "$count" -lt "$expected" ]; then
        alert "Only $count/$expected FFmpeg processes running."
    fi
    return 0
}

check_heartbeats() {
    log "Checking heartbeats..."
    if [ ! -d "$HEARTBEAT_DIR" ]; then
        log "  Heartbeat directory not found, skipping."
        return 0
    fi

    local now stale_count
    now=$(date +%s)
    stale_count=0

    for hb_file in "$HEARTBEAT_DIR"/*.heartbeat; do
        [ -f "$hb_file" ] || continue
        local cam_name
        cam_name=$(basename "$hb_file" .heartbeat)

        local file_mtime
        file_mtime=$(stat -c %Y "$hb_file" 2>/dev/null || echo 0)
        local age=$((now - file_mtime))

        if [ "$age" -gt "$HEARTBEAT_MAX_AGE" ]; then
            stale_count=$((stale_count + 1))
            log "  STALE: $cam_name (${age}s old)"
        fi
    done

    if [ "$stale_count" -gt 0 ]; then
        alert "$stale_count camera(s) have stale heartbeats (>${HEARTBEAT_MAX_AGE}s)."
    else
        log "  All heartbeats fresh."
    fi
    return 0
}

check_disk() {
    log "Checking disk usage..."
    if [ ! -d "$DATA_DIR" ]; then
        log "  Data directory $DATA_DIR not found, skipping."
        return 0
    fi

    local pct
    pct=$(df "$DATA_DIR" | awk 'NR==2 {gsub(/%/,"",$5); print $5}')

    log "  Disk usage: ${pct}%"

    if [ "$pct" -ge "$DISK_CRIT_THRESHOLD" ]; then
        alert "Disk usage CRITICAL: ${pct}% (threshold: ${DISK_CRIT_THRESHOLD}%)!"
        return 1
    elif [ "$pct" -ge "$DISK_WARN_THRESHOLD" ]; then
        alert "Disk usage WARNING: ${pct}% (threshold: ${DISK_WARN_THRESHOLD}%)."
    fi
    return 0
}

# --- Main --------------------------------------------------------------------

main() {
    log "===== Watchdog check started ====="

    check_service
    check_ffmpeg_processes
    check_heartbeats
    check_disk

    if [ ${#ISSUES[@]} -eq 0 ]; then
        log "All checks passed."
    else
        log "Issues found: ${#ISSUES[@]}"
        for issue in "${ISSUES[@]}"; do
            log "  - $issue"
        done
    fi

    log "===== Watchdog check complete ====="
}

main "$@"
