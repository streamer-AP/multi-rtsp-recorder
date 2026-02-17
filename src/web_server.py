import json
import os
import shutil
import threading
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler

from loguru import logger

_server = None
_thread = None


class StatusHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the status dashboard."""

    config = {}
    status_dir = ""
    output_dir = ""
    log_file = ""
    refresh_interval = 30

    def log_message(self, format, *args):
        # Suppress default access log to avoid noise
        pass

    def do_GET(self):
        if self.path == "/api/status":
            self._handle_api_status()
        elif self.path == "/" or self.path == "/index.html":
            self._handle_dashboard()
        else:
            self.send_error(404)

    def _get_status_data(self):
        """Read all camera status JSON files and build status dict."""
        cameras = []
        if os.path.isdir(self.status_dir):
            for fname in sorted(os.listdir(self.status_dir)):
                if not fname.endswith(".json"):
                    continue
                fpath = os.path.join(self.status_dir, fname)
                try:
                    with open(fpath) as f:
                        cameras.append(json.load(f))
                except (json.JSONDecodeError, OSError):
                    cameras.append({
                        "camera_name": fname.replace(".json", ""),
                        "status": "UNKNOWN",
                    })

        # Disk usage
        disk = {}
        try:
            usage = shutil.disk_usage(self.output_dir)
            disk = {
                "total_gb": round(usage.total / (1024**3), 2),
                "used_gb": round(usage.used / (1024**3), 2),
                "free_gb": round(usage.free / (1024**3), 2),
                "percent": round((usage.used / usage.total) * 100, 1),
            }
        except OSError:
            disk = {"total_gb": 0, "used_gb": 0, "free_gb": 0, "percent": 0}

        # Recent errors from log
        recent_errors = []
        try:
            if os.path.isfile(self.log_file):
                with open(self.log_file, "r") as f:
                    lines = f.readlines()
                for line in lines[-500:]:
                    if "ERROR" in line or "CRITICAL" in line:
                        recent_errors.append(line.strip())
                recent_errors = recent_errors[-20:]
        except OSError:
            pass

        running = sum(1 for c in cameras if c.get("status") == "RUNNING")
        failed = sum(1 for c in cameras if c.get("status") == "FAILED")

        return {
            "timestamp": datetime.now().isoformat(),
            "summary": {
                "total_cameras": len(cameras),
                "running": running,
                "failed": failed,
                "stopped": len(cameras) - running - failed,
            },
            "disk": disk,
            "cameras": cameras,
            "recent_errors": recent_errors,
        }

    def _handle_api_status(self):
        data = self._get_status_data()
        body = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle_dashboard(self):
        data = self._get_status_data()
        html = _render_html(data, self.refresh_interval)
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _render_html(data, refresh_interval):
    """Generate a dark-theme HTML dashboard page."""
    summary = data["summary"]
    disk = data["disk"]
    cameras = data["cameras"]
    errors = data["recent_errors"]

    camera_rows = ""
    for cam in cameras:
        status = cam.get("status", "UNKNOWN")
        if status == "RUNNING":
            badge = '<span class="badge running">RUNNING</span>'
        elif status == "FAILED":
            badge = '<span class="badge failed">FAILED</span>'
        elif status == "STARTING":
            badge = '<span class="badge starting">STARTING</span>'
        else:
            badge = f'<span class="badge stopped">{_esc(status)}</span>'

        hb = cam.get("last_heartbeat", "-")
        if hb and hb != "-":
            try:
                hb_dt = datetime.fromisoformat(hb)
                age = (datetime.now() - hb_dt).total_seconds()
                hb_display = f"{age:.0f}s ago"
            except ValueError:
                hb_display = _esc(hb)
        else:
            hb_display = "-"

        camera_rows += f"""<tr>
            <td>{_esc(cam.get('camera_name', '?'))}</td>
            <td>{badge}</td>
            <td>{hb_display}</td>
            <td>{cam.get('reconnect_count', 0)}</td>
            <td>{cam.get('total_files_today', 0)}</td>
            <td>{cam.get('pid', '-')}</td>
        </tr>\n"""

    error_items = ""
    for err in reversed(errors):
        error_items += f"<div class='error-line'>{_esc(err)}</div>\n"
    if not error_items:
        error_items = "<div class='error-line' style='color:#888'>No recent errors</div>"

    disk_pct = disk.get("percent", 0)
    if disk_pct >= 95:
        disk_color = "#e74c3c"
    elif disk_pct >= 85:
        disk_color = "#f39c12"
    else:
        disk_color = "#2ecc71"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="{refresh_interval}">
<title>Multi RTSP Recorder - Dashboard</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #1a1a2e; color: #e0e0e0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, monospace; padding: 20px; }}
  h1 {{ color: #00d4ff; margin-bottom: 5px; font-size: 1.5em; }}
  .subtitle {{ color: #888; margin-bottom: 20px; font-size: 0.85em; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 15px; margin-bottom: 25px; }}
  .card {{ background: #16213e; border-radius: 8px; padding: 15px; border: 1px solid #0f3460; }}
  .card .label {{ color: #888; font-size: 0.8em; text-transform: uppercase; }}
  .card .value {{ font-size: 1.8em; font-weight: bold; margin-top: 5px; }}
  .card .value.green {{ color: #2ecc71; }}
  .card .value.red {{ color: #e74c3c; }}
  .card .value.yellow {{ color: #f39c12; }}
  table {{ width: 100%; border-collapse: collapse; background: #16213e; border-radius: 8px; overflow: hidden; margin-bottom: 25px; }}
  th {{ background: #0f3460; color: #00d4ff; padding: 10px 12px; text-align: left; font-size: 0.85em; text-transform: uppercase; }}
  td {{ padding: 8px 12px; border-bottom: 1px solid #0f3460; font-size: 0.9em; }}
  tr:hover {{ background: #1a1a3e; }}
  .badge {{ padding: 3px 10px; border-radius: 12px; font-size: 0.75em; font-weight: bold; }}
  .badge.running {{ background: #2ecc7133; color: #2ecc71; }}
  .badge.failed {{ background: #e74c3c33; color: #e74c3c; }}
  .badge.stopped {{ background: #95a5a633; color: #95a5a6; }}
  .badge.starting {{ background: #f39c1233; color: #f39c12; }}
  .disk-bar {{ background: #0f3460; border-radius: 4px; height: 20px; margin-top: 8px; overflow: hidden; }}
  .disk-fill {{ height: 100%; border-radius: 4px; transition: width 0.3s; }}
  .errors {{ background: #16213e; border-radius: 8px; padding: 15px; border: 1px solid #0f3460; max-height: 300px; overflow-y: auto; }}
  .errors h2 {{ color: #e74c3c; font-size: 1em; margin-bottom: 10px; }}
  .error-line {{ font-size: 0.78em; padding: 3px 0; border-bottom: 1px solid #0f346033; font-family: monospace; word-break: break-all; }}
</style>
</head>
<body>
<h1>Multi RTSP Recorder</h1>
<div class="subtitle">Last updated: {_esc(data['timestamp'])} &mdash; Auto-refresh: {refresh_interval}s</div>

<div class="cards">
  <div class="card">
    <div class="label">Total Cameras</div>
    <div class="value">{summary['total_cameras']}</div>
  </div>
  <div class="card">
    <div class="label">Running</div>
    <div class="value green">{summary['running']}</div>
  </div>
  <div class="card">
    <div class="label">Failed</div>
    <div class="value {'red' if summary['failed'] > 0 else ''}">{summary['failed']}</div>
  </div>
  <div class="card">
    <div class="label">Disk Usage</div>
    <div class="value" style="font-size:1.2em; color:{disk_color}">{disk.get('used_gb', 0)} / {disk.get('total_gb', 0)} GB ({disk_pct}%)</div>
    <div class="disk-bar"><div class="disk-fill" style="width:{disk_pct}%; background:{disk_color}"></div></div>
  </div>
</div>

<table>
<thead>
<tr><th>Camera</th><th>Status</th><th>Heartbeat</th><th>Reconnects</th><th>Files Today</th><th>PID</th></tr>
</thead>
<tbody>
{camera_rows}
</tbody>
</table>

<div class="errors">
<h2>Recent Errors</h2>
{error_items}
</div>

</body>
</html>"""


def _esc(s):
    """Escape HTML special characters."""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def start_web_server(config):
    """Start the web status server as a daemon thread."""
    global _server, _thread

    web_config = config.get("web_ui", {})
    if not web_config.get("enabled", False):
        return

    host = web_config.get("host", "0.0.0.0")
    port = web_config.get("port", 8080)
    refresh = web_config.get("refresh_interval", 30)

    rec_config = config.get("recording", {})
    output_dir = rec_config.get("output_dir", "/data/recordings")
    status_dir = os.path.join(os.path.dirname(output_dir), "status")
    log_file = config.get("logging", {}).get("file", "/data/logs/rtsp-recorder.log")

    StatusHandler.config = config
    StatusHandler.status_dir = status_dir
    StatusHandler.output_dir = output_dir
    StatusHandler.log_file = log_file
    StatusHandler.refresh_interval = refresh

    try:
        _server = HTTPServer((host, port), StatusHandler)
        _thread = threading.Thread(target=_server.serve_forever, daemon=True)
        _thread.start()
        log = logger.bind(camera="web")
        log.info(f"Web dashboard started on http://{host}:{port}")
    except OSError as e:
        log = logger.bind(camera="web")
        log.error(f"Failed to start web server: {e}")


def stop_web_server():
    """Shut down the web server."""
    global _server
    if _server:
        _server.shutdown()
        _server = None
