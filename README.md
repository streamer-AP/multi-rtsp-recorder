# multi-rtsp-recorder

A production-grade, multi-stream RTSP video recorder built with Python and FFmpeg. Designed to run 50+ concurrent camera recordings on a single server with automatic failover, storage management, and real-time monitoring.

[中文文档](README_CN.md)

## Key Features

- **Multi-stream concurrent recording** — scale to 50+ cameras on a single machine
- **Multi-process architecture** — each stream runs in an isolated process; one crash never affects others
- **Copy mode (zero-CPU recording)** — passthrough mode skips re-encoding entirely
- **Exponential backoff reconnection** — automatic retry with configurable delays
- **Heartbeat health monitoring** — per-process heartbeat files with timeout-based restart
- **Independent watchdog** — external script checks service, processes, heartbeats, and disk
- **Automatic storage management** — retention policy with disk usage alerts and cleanup
- **Web status dashboard** — real-time dark-themed HTML dashboard + JSON API
- **Flexible deployment** — Systemd service or Docker container
- **Log password masking** — RTSP credentials are automatically redacted in all log output

## Quick Start

### Direct Install

```bash
# Clone the repository
git clone https://github.com/yourname/multi-rtsp-recorder.git
cd multi-rtsp-recorder

# Install dependencies
pip3 install -r requirements.txt

# Create your config from the example
cp config.yaml.example config.yaml

# Edit config.yaml — add your RTSP stream URLs
nano config.yaml

# Validate config
python3 main.py --test-config

# Run
python3 main.py
```

### Systemd Service

```bash
# Run the installer (creates directories, installs service)
./scripts/install.sh

# Edit your config
nano config.yaml

# Start
sudo systemctl start rtsp-recorder

# Check status
sudo systemctl status rtsp-recorder
```

### Docker

```bash
# Create config
cp config.yaml.example config.yaml
nano config.yaml

# Build and run
docker compose up -d

# Check logs
docker compose logs -f
```

## Configuration

All settings are in `config.yaml`. See [`config.yaml.example`](config.yaml.example) for a fully commented reference.

### Streams

```yaml
streams:
  - name: "lobby"
    url: "rtsp://admin:pass@192.168.1.100:554/stream1"
    enabled: true
    copy_mode: true   # optional per-stream override

  - name: "parking"
    url: "rtsp://admin:pass@192.168.1.101:554/stream1"
    enabled: true
```

### Copy Mode vs Transcode Mode

| | Copy Mode | Transcode Mode |
|---|---|---|
| **CPU usage** | Near zero | ~1.3 cores per stream |
| **Video codec** | Passthrough (same as source) | H.264 (libx264) |
| **File size** | Depends on source bitrate | Controlled via CRF |
| **Quality** | Identical to source | Configurable (CRF 0-51) |
| **Use case** | When source codec/quality is acceptable | When you need to normalize or compress |

Enable globally:
```yaml
recording:
  copy_mode: true
```

Or per-stream (overrides global):
```yaml
streams:
  - name: "camera_1"
    url: "rtsp://..."
    copy_mode: true   # this stream uses copy mode
```

### FFmpeg Tuning

```yaml
ffmpeg:
  rtsp_transport: "tcp"      # tcp is more reliable than udp
  rtsp_timeout: 10000000     # 10 second timeout (microseconds)
  buffer_size: "8192k"       # input buffer
  loglevel: "warning"        # ffmpeg verbosity
```

## Web Dashboard

Enable the built-in status dashboard:

```yaml
web_ui:
  enabled: true
  host: "0.0.0.0"
  port: 8080
  refresh_interval: 30
```

Access at `http://your-server:8080`. Provides:
- Camera status overview (running/failed/stopped counts)
- Disk usage with visual bar
- Per-camera details: status, heartbeat age, reconnect count, files today, PID
- Recent error log
- JSON API at `/api/status`

## Watchdog

An independent watchdog script provides external monitoring:

```bash
# Run manually
./scripts/watchdog.sh

# Install as systemd timer (runs every 5 minutes)
sudo cp systemd/rtsp-watchdog.service /etc/systemd/system/
sudo cp systemd/rtsp-watchdog.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rtsp-watchdog.timer
```

**Checks performed:**
- Service running status
- FFmpeg process count vs expected
- Heartbeat file freshness
- Disk usage thresholds

**Features:**
- Automatic restart with rate limiting (max 3/hour)
- Optional webhook alerts (Slack, Discord, etc.) via `WATCHDOG_WEBHOOK_URL` env var

## Directory Structure

```
/data/
├── recordings/
│   ├── camera_1/
│   │   └── 20260217/
│   │       ├── camera_1_20260217_000000.mp4
│   │       ├── camera_1_20260217_001000.mp4
│   │       └── ...
│   └── camera_2/...
├── status/
│   ├── camera_1.json
│   └── ...
└── logs/
    └── rtsp-recorder.log
```

Recordings are organized by `camera_name/YYYYMMDD/` with 10-minute segments (configurable). Old recordings are automatically cleaned based on `storage.retention_days`.

## Troubleshooting

### Camera not recording

```bash
# Check the camera's status file
cat /data/status/camera_1.json | python3 -m json.tool

# Check logs for that camera
grep camera_1 /data/logs/rtsp-recorder.log | tail -20

# Test RTSP connection manually
ffmpeg -rtsp_transport tcp -i "rtsp://user:pass@host:554/stream" -t 10 test.mp4
```

### High CPU usage

Switch to copy mode to eliminate encoding overhead:
```yaml
recording:
  copy_mode: true
```

Or use a faster preset:
```yaml
recording:
  preset: "ultrafast"
```

### Disk filling up

```yaml
storage:
  retention_days: 3        # reduce retention
recording:
  crf: 28                  # increase CRF for smaller files
  copy_mode: true          # or use copy mode (file size depends on source)
```

### Service keeps restarting

```bash
# Check journal for crash logs
journalctl -u rtsp-recorder --since "1 hour ago"

# Validate configuration
python3 main.py --test-config
```

## License

[MIT](LICENSE)
