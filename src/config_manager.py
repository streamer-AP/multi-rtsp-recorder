import os
import sys

import yaml


DEFAULTS = {
    "recording": {
        "output_dir": "/data/recordings",
        "codec": "h264",
        "preset": "medium",
        "crf": 23,
        "segment_duration": 600,
        "threads_per_stream": 1,
        "copy_mode": False,
        "video_profile": "high",
        "video_level": "4.1",
        "audio_codec": "aac",
    },
    "ffmpeg": {
        "rtsp_transport": "tcp",
        "rtsp_timeout": 10000000,
        "buffer_size": "8192k",
        "loglevel": "warning",
    },
    "reconnect": {
        "max_attempts": 5,
        "initial_delay": 5,
        "max_delay": 60,
    },
    "storage": {
        "retention_days": 7,
        "alert_threshold": 85,
        "critical_threshold": 95,
    },
    "monitoring": {
        "heartbeat_interval": 5,
        "heartbeat_timeout": 30,
        "status_update_interval": 10,
        "health_check_interval": 10,
        "storage_check_interval": 300,
    },
    "logging": {
        "level": "INFO",
        "file": "/data/logs/rtsp-recorder.log",
        "max_size": "10 MB",
        "retention": "7 days",
        "console": True,
    },
    "web_ui": {
        "enabled": False,
        "host": "0.0.0.0",
        "port": 8080,
        "refresh_interval": 30,
    },
}


class ConfigManager:
    def __init__(self, config_path):
        self.config_path = config_path
        self.config = {}

    def load_config(self):
        if not os.path.exists(self.config_path):
            print(f"Config file not found: {self.config_path}", file=sys.stderr)
            sys.exit(1)

        with open(self.config_path, "r") as f:
            self.config = yaml.safe_load(f)

        self._apply_defaults()
        return self.config

    def _apply_defaults(self):
        for section, defaults in DEFAULTS.items():
            if section not in self.config:
                self.config[section] = {}
            for key, value in defaults.items():
                if key not in self.config[section]:
                    self.config[section][key] = value

    def validate_config(self):
        errors = []

        if "streams" not in self.config or not self.config["streams"]:
            errors.append("No streams defined in config")

        for i, stream in enumerate(self.config.get("streams", [])):
            if "name" not in stream:
                errors.append(f"Stream #{i+1} missing 'name'")
            if "url" not in stream:
                errors.append(f"Stream #{i+1} missing 'url'")
            elif not stream["url"].startswith("rtsp://"):
                errors.append(f"Stream '{stream.get('name', i)}' URL must start with rtsp://")

        rec = self.config.get("recording", {})
        copy_mode = rec.get("copy_mode", False)
        if not copy_mode:
            if rec.get("crf", 23) < 0 or rec.get("crf", 23) > 51:
                errors.append("CRF must be between 0 and 51")
            if rec.get("preset", "medium") not in (
                "ultrafast", "superfast", "veryfast", "faster", "fast",
                "medium", "slow", "slower", "veryslow",
            ):
                errors.append(f"Invalid preset: {rec.get('preset')}")
        if rec.get("segment_duration", 600) < 10:
            errors.append("Segment duration must be at least 10 seconds")

        output_dir = rec.get("output_dir", "/data/recordings")
        parent = os.path.dirname(output_dir)
        if not os.path.exists(parent):
            errors.append(f"Parent directory does not exist: {parent}")

        if errors:
            return False, errors
        return True, []

    def get_stream_config(self, name):
        for stream in self.config.get("streams", []):
            if stream["name"] == name:
                return stream
        return None

    def get_all_streams(self):
        return [
            s for s in self.config.get("streams", [])
            if s.get("enabled", True)
        ]

    def get(self, section, key=None, default=None):
        if key is None:
            return self.config.get(section, default)
        return self.config.get(section, {}).get(key, default)
