#!/usr/bin/env python3
import argparse
import os
import signal
import sys

from src.config_manager import ConfigManager
from src.logger import setup_logger
from src.stream_manager import StreamManager
from src.web_server import start_web_server, stop_web_server


def main():
    parser = argparse.ArgumentParser(description="RTSP Video Stream Recorder")
    parser.add_argument(
        "-c", "--config",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.yaml"),
        help="Path to config file (default: config.yaml)",
    )
    parser.add_argument(
        "--test-config",
        action="store_true",
        help="Validate config and exit",
    )
    args = parser.parse_args()

    # Load configuration
    config_mgr = ConfigManager(args.config)
    config = config_mgr.load_config()

    # Validate configuration
    valid, errors = config_mgr.validate_config()
    if not valid:
        print("Configuration errors:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        sys.exit(1)

    if args.test_config:
        streams = config_mgr.get_all_streams()
        print(f"Configuration valid. {len(streams)} streams enabled:")
        for s in streams:
            print(f"  - {s['name']}")
        sys.exit(0)

    # Setup logging
    log = setup_logger(config)
    log = log.bind(camera="main")
    log.info("RTSP Recorder starting")
    log.info(f"Config loaded from: {args.config}")

    enabled = config_mgr.get_all_streams()
    log.info(f"Enabled streams: {len(enabled)}")

    # Start web dashboard (if enabled)
    start_web_server(config)

    # Create stream manager
    manager = StreamManager(config)

    # Register signal handlers
    signal.signal(signal.SIGTERM, manager.handle_sigterm)
    signal.signal(signal.SIGINT, manager.handle_sigterm)

    # Start all streams
    manager.start_all_streams()

    # Run health check loop (blocks until shutdown)
    try:
        manager.health_check_loop()
    except KeyboardInterrupt:
        log.info("Keyboard interrupt received")
    finally:
        if not manager.shutdown_event.is_set():
            manager.stop_all_streams()
        stop_web_server()

    log.info("RTSP Recorder stopped")


if __name__ == "__main__":
    main()
