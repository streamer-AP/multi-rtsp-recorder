import json
import os
import signal
import time
from datetime import datetime
from multiprocessing import Event

from loguru import logger

from .recorder import RecorderProcess
from .storage_manager import StorageManager


class StreamManager:
    def __init__(self, config):
        self.config = config
        self.streams = config.get("streams", [])
        self.recording_config = config.get("recording", {})
        self.reconnect_config = config.get("reconnect", {})
        self.monitoring_config = config.get("monitoring", {})
        self.ffmpeg_config = config.get("ffmpeg", {})
        self.shutdown_event = Event()
        self.processes = {}
        self.storage = StorageManager(config)
        self.log = logger.bind(camera="manager")

    def start_all_streams(self):
        enabled = [s for s in self.streams if s.get("enabled", True)]
        self.log.info(f"Starting {len(enabled)} streams")

        stream_names = [s["name"] for s in enabled]
        self.storage.create_directories(stream_names)

        for i, stream in enumerate(enabled):
            self._start_stream(stream)
            if i < len(enabled) - 1:
                time.sleep(1)

        self.log.info(f"All {len(self.processes)} streams started")

    def _start_stream(self, stream_config):
        name = stream_config["name"]
        if name in self.processes and self.processes[name].is_alive():
            self.log.warning(f"Stream {name} is already running")
            return

        proc = RecorderProcess(
            stream_config=stream_config,
            recording_config=self.recording_config,
            reconnect_config=self.reconnect_config,
            monitoring_config=self.monitoring_config,
            shutdown_event=self.shutdown_event,
            ffmpeg_config=self.ffmpeg_config,
        )
        try:
            proc.start()
        except BlockingIOError:
            self.log.error(f"Failed to fork process for {name}, retrying in 3s")
            time.sleep(3)
            proc.start()
        self.processes[name] = proc
        self.log.info(f"Started stream {name} (PID: {proc.pid})")

    def stop_all_streams(self):
        self.log.info("Stopping all streams...")
        self.shutdown_event.set()

        # Send SIGTERM to all child processes
        for name, proc in self.processes.items():
            if proc.is_alive():
                try:
                    proc.terminate()
                    self.log.info(f"Sent SIGTERM to {name} (PID: {proc.pid})")
                except Exception as e:
                    self.log.warning(f"Error terminating {name}: {e}")

        # Wait for all processes to exit
        deadline = time.time() + 30
        for name, proc in self.processes.items():
            remaining = max(0, deadline - time.time())
            proc.join(timeout=remaining)
            if proc.is_alive():
                self.log.warning(f"Force killing {name} (PID: {proc.pid})")
                try:
                    proc.kill()
                    proc.join(timeout=5)
                except Exception:
                    pass

        self._cleanup_temp_files()
        self.log.info("All streams stopped")

    def restart_stream(self, name):
        self.log.info(f"Restarting stream {name}")

        if name in self.processes:
            proc = self.processes[name]
            if proc.is_alive():
                try:
                    proc.terminate()
                    proc.join(timeout=15)
                    if proc.is_alive():
                        proc.kill()
                        proc.join(timeout=5)
                except Exception:
                    pass

        stream_config = None
        for s in self.streams:
            if s["name"] == name:
                stream_config = s
                break

        if stream_config is None:
            self.log.error(f"Stream config not found for {name}")
            return

        # Need a fresh shutdown event for the restarted process
        proc = RecorderProcess(
            stream_config=stream_config,
            recording_config=self.recording_config,
            reconnect_config=self.reconnect_config,
            monitoring_config=self.monitoring_config,
            shutdown_event=self.shutdown_event,
            ffmpeg_config=self.ffmpeg_config,
        )
        proc.start()
        self.processes[name] = proc
        self.log.info(f"Restarted stream {name} (PID: {proc.pid})")

    def health_check_loop(self):
        heartbeat_timeout = self.monitoring_config.get("heartbeat_timeout", 30)
        heartbeat_dir = "/tmp/rtsp-recorder"
        check_interval = self.monitoring_config.get("health_check_interval", 10)
        storage_check_interval = self.monitoring_config.get("storage_check_interval", 300)
        last_storage_check = time.time()

        self.log.info("Health check loop started")

        while not self.shutdown_event.is_set():
            now = time.time()

            # Check each process
            for name, proc in list(self.processes.items()):
                if not proc.is_alive():
                    self.log.warning(
                        f"Process {name} (PID: {proc.pid}) is dead, restarting"
                    )
                    self.restart_stream(name)
                    continue

                # Check heartbeat
                hb_file = os.path.join(heartbeat_dir, f"{name}.heartbeat")
                if os.path.exists(hb_file):
                    try:
                        with open(hb_file, "r") as f:
                            hb_time_str = f.read().strip()
                        hb_time = datetime.fromisoformat(hb_time_str)
                        age = (datetime.now() - hb_time).total_seconds()
                        if age > heartbeat_timeout:
                            self.log.warning(
                                f"Heartbeat timeout for {name} "
                                f"(last: {age:.0f}s ago), restarting"
                            )
                            self.restart_stream(name)
                    except (ValueError, OSError) as e:
                        self.log.warning(f"Error reading heartbeat for {name}: {e}")

            # Periodic storage check
            if now - last_storage_check >= storage_check_interval:
                status = self.storage.check_and_cleanup()
                if status == "critical":
                    self.log.critical(
                        "Disk usage critical! Stopping all recordings."
                    )
                    self.stop_all_streams()
                    return
                disk = self.storage.check_disk_space()
                self.log.info(
                    f"Disk: {disk['used_gb']}GB/{disk['total_gb']}GB "
                    f"({disk['percent']}%), free: {disk['free_gb']}GB"
                )
                last_storage_check = now

            # Wait for next check
            for _ in range(check_interval * 2):
                if self.shutdown_event.is_set():
                    break
                time.sleep(0.5)

    def handle_sigterm(self, signum, frame):
        sig_name = signal.Signals(signum).name
        self.log.info(f"Received {sig_name}, initiating shutdown")
        self.stop_all_streams()

    def _cleanup_temp_files(self):
        heartbeat_dir = "/tmp/rtsp-recorder"
        if os.path.exists(heartbeat_dir):
            for f in os.listdir(heartbeat_dir):
                try:
                    os.remove(os.path.join(heartbeat_dir, f))
                except OSError:
                    pass

    def get_status(self):
        status = {}
        status_dir = os.path.join(
            os.path.dirname(self.recording_config.get("output_dir", "/data/recordings")),
            "status",
        )
        for name in self.processes:
            sf = os.path.join(status_dir, f"{name}.json")
            if os.path.exists(sf):
                try:
                    with open(sf) as f:
                        status[name] = json.load(f)
                except (json.JSONDecodeError, OSError):
                    status[name] = {"status": "UNKNOWN"}
            else:
                status[name] = {"status": "NO_STATUS_FILE"}
        return status
