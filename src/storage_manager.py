import os
import shutil
import time
from datetime import datetime, timedelta

from loguru import logger


class StorageManager:
    def __init__(self, config):
        self.output_dir = config.get("recording", {}).get("output_dir", "/data/recordings")
        self.status_dir = os.path.join(os.path.dirname(self.output_dir), "status")
        self.log_dir = os.path.dirname(
            config.get("logging", {}).get("file", "/data/logs/rtsp-recorder.log")
        )
        storage = config.get("storage", {})
        self.retention_days = storage.get("retention_days", 7)
        self.alert_threshold = storage.get("alert_threshold", 85)
        self.critical_threshold = storage.get("critical_threshold", 95)
        self.log = logger.bind(camera="storage")

    def create_directories(self, stream_names):
        dirs = [
            self.output_dir,
            self.status_dir,
            self.log_dir,
            "/tmp/rtsp-recorder",
        ]
        for name in stream_names:
            dirs.append(os.path.join(self.output_dir, name))

        for d in dirs:
            os.makedirs(d, exist_ok=True)

    def create_date_directory(self, stream_name):
        today = datetime.now().strftime("%Y%m%d")
        path = os.path.join(self.output_dir, stream_name, today)
        os.makedirs(path, exist_ok=True)
        return path

    def check_disk_space(self):
        usage = shutil.disk_usage(self.output_dir)
        percent = (usage.used / usage.total) * 100
        free_gb = usage.free / (1024 ** 3)
        total_gb = usage.total / (1024 ** 3)
        used_gb = usage.used / (1024 ** 3)
        return {
            "total_gb": round(total_gb, 2),
            "used_gb": round(used_gb, 2),
            "free_gb": round(free_gb, 2),
            "percent": round(percent, 1),
        }

    def cleanup_old_files(self, days=None):
        if days is None:
            days = self.retention_days

        cutoff = datetime.now() - timedelta(days=days)
        cutoff_str = cutoff.strftime("%Y%m%d")
        removed_count = 0
        removed_bytes = 0

        for camera_dir in os.listdir(self.output_dir):
            camera_path = os.path.join(self.output_dir, camera_dir)
            if not os.path.isdir(camera_path):
                continue

            for date_dir in os.listdir(camera_path):
                date_path = os.path.join(camera_path, date_dir)
                if not os.path.isdir(date_path):
                    continue

                if date_dir < cutoff_str:
                    try:
                        dir_size = sum(
                            os.path.getsize(os.path.join(date_path, f))
                            for f in os.listdir(date_path)
                            if os.path.isfile(os.path.join(date_path, f))
                        )
                        shutil.rmtree(date_path)
                        removed_count += 1
                        removed_bytes += dir_size
                        self.log.info(
                            f"Removed old directory: {date_path} "
                            f"({dir_size / (1024**3):.2f}GB)"
                        )
                    except OSError as e:
                        self.log.error(f"Failed to remove {date_path}: {e}")

        if removed_count > 0:
            self.log.info(
                f"Cleanup complete: removed {removed_count} directories, "
                f"freed {removed_bytes / (1024**3):.2f}GB"
            )
        return removed_count, removed_bytes

    def check_and_cleanup(self):
        disk = self.check_disk_space()
        percent = disk["percent"]

        if percent >= self.critical_threshold:
            self.log.critical(
                f"Disk usage CRITICAL: {percent}% "
                f"(free: {disk['free_gb']}GB)"
            )
            self.cleanup_old_files()
            return "critical"

        if percent >= self.alert_threshold:
            self.log.warning(
                f"Disk usage HIGH: {percent}% "
                f"(free: {disk['free_gb']}GB)"
            )
            self.cleanup_old_files()
            return "warning"

        return "ok"

    def get_storage_stats(self):
        disk = self.check_disk_space()
        stats = {"disk": disk, "cameras": {}}

        for camera_dir in sorted(os.listdir(self.output_dir)):
            camera_path = os.path.join(self.output_dir, camera_dir)
            if not os.path.isdir(camera_path):
                continue

            total_size = 0
            total_files = 0
            for root, dirs, files in os.walk(camera_path):
                for f in files:
                    if f.endswith(".mp4"):
                        total_files += 1
                        total_size += os.path.getsize(os.path.join(root, f))

            stats["cameras"][camera_dir] = {
                "files": total_files,
                "size_gb": round(total_size / (1024 ** 3), 2),
            }

        return stats
