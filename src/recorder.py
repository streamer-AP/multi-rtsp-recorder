import json
import os
import signal
import subprocess
import time
from datetime import datetime
from multiprocessing import Process

from loguru import logger


class RecorderProcess(Process):
    def __init__(self, stream_config, recording_config, reconnect_config,
                 monitoring_config, shutdown_event, ffmpeg_config=None):
        super().__init__(daemon=True)
        self.stream_name = stream_config["name"]
        self.stream_url = stream_config["url"]
        self.stream_config = stream_config
        self.recording_config = recording_config
        self.reconnect_config = reconnect_config
        self.monitoring_config = monitoring_config
        self.ffmpeg_config = ffmpeg_config or {}
        self.shutdown_event = shutdown_event

        self.output_dir = recording_config.get("output_dir", "/data/recordings")
        self.status_dir = os.path.join(os.path.dirname(self.output_dir), "status")
        self.heartbeat_dir = "/tmp/rtsp-recorder"
        self.heartbeat_file = os.path.join(self.heartbeat_dir, f"{self.stream_name}.heartbeat")
        self.status_file = os.path.join(self.status_dir, f"{self.stream_name}.json")

        self.ffmpeg_process = None
        self.reconnect_count = 0
        self.total_files_today = 0
        self.today_date = None
        self.current_file = None
        self.last_file = None
        self.last_file_size = 0
        self.start_time = None

    def run(self):
        self.log = logger.bind(camera=self.stream_name)
        self.start_time = datetime.now().isoformat()
        self.log.info(f"Recorder process started (PID: {os.getpid()})")

        signal.signal(signal.SIGTERM, self._handle_sigterm)
        signal.signal(signal.SIGINT, signal.SIG_IGN)

        try:
            self._main_loop()
        except Exception as e:
            self.log.error(f"Recorder process crashed: {e}")
        finally:
            self._cleanup()

    def _main_loop(self):
        consecutive_failures = 0
        max_attempts = self.reconnect_config.get("max_attempts", 5)
        initial_delay = self.reconnect_config.get("initial_delay", 5)
        max_delay = self.reconnect_config.get("max_delay", 60)

        while not self.shutdown_event.is_set():
            self._ensure_date_directory()
            self._update_status("STARTING")
            self._update_heartbeat()

            success = self._start_recording()
            if not success:
                consecutive_failures += 1
                if consecutive_failures > max_attempts:
                    self.log.error(
                        f"Failed to connect after {max_attempts} attempts, "
                        f"marking as FAILED"
                    )
                    self._update_status("FAILED")
                    # Wait before retrying the whole cycle
                    self._wait(max_delay)
                    consecutive_failures = 0
                    continue

                delay = min(initial_delay * (2 ** (consecutive_failures - 1)), max_delay)
                self.log.warning(
                    f"Connection failed, retrying in {delay}s "
                    f"(attempt {consecutive_failures}/{max_attempts})"
                )
                self._wait(delay)
                continue

            # FFmpeg started successfully
            consecutive_failures = 0
            self.reconnect_count += 1 if self.reconnect_count > 0 else 0
            self._update_status("RUNNING")
            self.log.info("Recording started")

            exit_code = self._monitor_ffmpeg()

            if self.shutdown_event.is_set():
                self.log.info("Shutdown requested, stopping recording")
                break

            if exit_code != 0:
                self.log.warning(
                    f"FFmpeg exited with code {exit_code}, "
                    f"will attempt reconnection"
                )
                self.reconnect_count += 1
                consecutive_failures += 1

                if consecutive_failures > max_attempts:
                    self.log.error(
                        f"Reconnection failed {max_attempts} times, "
                        f"marking as FAILED"
                    )
                    self._update_status("FAILED")
                    self._wait(max_delay)
                    consecutive_failures = 0
                    continue

                delay = min(initial_delay * (2 ** (consecutive_failures - 1)), max_delay)
                self.log.warning(
                    f"Reconnecting in {delay}s "
                    f"(attempt {consecutive_failures}/{max_attempts})"
                )
                self._wait(delay)
            else:
                # FFmpeg exited cleanly (code 0), just restart
                consecutive_failures = 0
                self.log.info("FFmpeg exited normally, restarting")
                self._wait(1)

    def _start_recording(self):
        self._ensure_date_directory()
        today = datetime.now().strftime("%Y%m%d")
        output_pattern = os.path.join(
            self.output_dir, self.stream_name, today,
            f"{self.stream_name}_%Y%m%d_%H%M%S.mp4"
        )

        rec = self.recording_config
        ff = self.ffmpeg_config

        # Per-stream copy_mode overrides global setting
        copy_mode = self.stream_config.get(
            "copy_mode", rec.get("copy_mode", False)
        )

        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", ff.get("loglevel", "warning"),
            # RTSP input options
            "-rtsp_transport", ff.get("rtsp_transport", "tcp"),
            "-timeout", str(ff.get("rtsp_timeout", 10000000)),
            "-buffer_size", ff.get("buffer_size", "8192k"),
            "-i", self.stream_url,
        ]

        if copy_mode:
            cmd.extend(["-c:v", "copy", "-c:a", "copy"])
        else:
            cmd.extend([
                "-c:v", "libx264",
                "-preset", rec.get("preset", "medium"),
                "-crf", str(rec.get("crf", 23)),
                "-threads", str(rec.get("threads_per_stream", 1)),
                "-profile:v", rec.get("video_profile", "high"),
                "-level", rec.get("video_level", "4.1"),
                "-c:a", rec.get("audio_codec", "aac"),
            ])

        cmd.extend([
            # Segment output
            "-f", "segment",
            "-segment_time", str(rec.get("segment_duration", 600)),
            "-segment_format", "mp4",
            "-segment_atclocktime", "1",
            "-strftime", "1",
            "-reset_timestamps", "1",
            output_pattern,
        ])

        self.log.debug(f"Starting FFmpeg")
        try:
            self.ffmpeg_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                preexec_fn=os.setsid,
            )
            # Wait briefly to check if FFmpeg starts successfully
            try:
                self.ffmpeg_process.wait(timeout=3)
                # If it exits within 3 seconds, it failed
                stderr = self.ffmpeg_process.stderr.read().decode("utf-8", errors="replace")
                self.log.error(f"FFmpeg failed to start: {stderr[:500]}")
                self.ffmpeg_process = None
                return False
            except subprocess.TimeoutExpired:
                # Still running after 3 seconds - good
                return True
        except FileNotFoundError:
            self.log.error("FFmpeg not found. Please install FFmpeg.")
            return False
        except Exception as e:
            self.log.error(f"Failed to start FFmpeg: {e}")
            return False

    def _monitor_ffmpeg(self):
        heartbeat_interval = self.monitoring_config.get("heartbeat_interval", 5)
        status_interval = self.monitoring_config.get("status_update_interval", 10)
        last_heartbeat = time.time()
        last_status = time.time()

        while not self.shutdown_event.is_set():
            if self.ffmpeg_process is None:
                return -1

            ret = self.ffmpeg_process.poll()
            if ret is not None:
                return ret

            now = time.time()

            if now - last_heartbeat >= heartbeat_interval:
                self._update_heartbeat()
                last_heartbeat = now

            if now - last_status >= status_interval:
                self._check_new_files()
                self._update_status("RUNNING")
                last_status = now

            # Check date rollover
            today = datetime.now().strftime("%Y%m%d")
            if today != self.today_date:
                self._ensure_date_directory()

            time.sleep(1)

        # Shutdown requested
        return 0

    def _ensure_date_directory(self):
        today = datetime.now().strftime("%Y%m%d")
        if today != self.today_date:
            self.today_date = today
            self.total_files_today = 0
            path = os.path.join(self.output_dir, self.stream_name, today)
            os.makedirs(path, exist_ok=True)

    def _check_new_files(self):
        if self.today_date is None:
            return
        date_dir = os.path.join(self.output_dir, self.stream_name, self.today_date)
        if not os.path.exists(date_dir):
            return

        mp4_files = sorted([
            f for f in os.listdir(date_dir) if f.endswith(".mp4")
        ])
        new_count = len(mp4_files)

        if new_count > self.total_files_today:
            self.total_files_today = new_count
            if mp4_files:
                latest = os.path.join(date_dir, mp4_files[-1])
                if len(mp4_files) >= 2:
                    prev = os.path.join(date_dir, mp4_files[-2])
                    prev_size = os.path.getsize(prev)
                    self.last_file = prev
                    self.last_file_size = prev_size
                    self.log.info(
                        f"File split: {mp4_files[-2]} "
                        f"({prev_size / (1024**3):.2f}GB)"
                    )
                self.current_file = latest

    def _update_heartbeat(self):
        try:
            os.makedirs(self.heartbeat_dir, exist_ok=True)
            with open(self.heartbeat_file, "w") as f:
                f.write(datetime.now().isoformat())
        except OSError:
            pass

    def _update_status(self, status):
        data = {
            "camera_name": self.stream_name,
            "status": status,
            "current_file": self.current_file,
            "last_file": self.last_file,
            "last_file_size": self.last_file_size,
            "start_time": self.start_time,
            "last_heartbeat": datetime.now().isoformat(),
            "reconnect_count": self.reconnect_count,
            "total_files_today": self.total_files_today,
            "pid": os.getpid(),
        }
        try:
            os.makedirs(self.status_dir, exist_ok=True)
            tmp_file = self.status_file + ".tmp"
            with open(tmp_file, "w") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp_file, self.status_file)
        except OSError as e:
            self.log.warning(f"Failed to update status file: {e}")

    def _wait(self, seconds):
        end = time.time() + seconds
        while time.time() < end and not self.shutdown_event.is_set():
            time.sleep(0.5)

    def _handle_sigterm(self, signum, frame):
        self.log.info("Received SIGTERM")
        self.shutdown_event.set()

    def _stop_ffmpeg(self):
        if self.ffmpeg_process is None:
            return
        try:
            self.ffmpeg_process.terminate()
            try:
                self.ffmpeg_process.wait(timeout=15)
                self.log.info("FFmpeg stopped gracefully")
            except subprocess.TimeoutExpired:
                self.log.warning("FFmpeg did not stop gracefully, killing")
                os.killpg(os.getpgid(self.ffmpeg_process.pid), signal.SIGKILL)
                self.ffmpeg_process.wait(timeout=5)
        except ProcessLookupError:
            pass
        except Exception as e:
            self.log.warning(f"Error stopping FFmpeg: {e}")
        finally:
            self.ffmpeg_process = None

    def _cleanup(self):
        self.log.info("Cleaning up recorder process")
        self._stop_ffmpeg()
        self._update_status("STOPPED")

        try:
            if os.path.exists(self.heartbeat_file):
                os.remove(self.heartbeat_file)
        except OSError:
            pass

        self.log.info("Recorder process exited")
