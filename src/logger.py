import re
import sys

from loguru import logger


def mask_password(message):
    """Mask passwords in RTSP URLs within log messages."""
    return re.sub(
        r'(rtsp://[^:]+:)[^@]+(@)',
        r'\1****\2',
        str(message),
    )


class PasswordFilter:
    def __call__(self, record):
        record["message"] = mask_password(record["message"])
        return True


def setup_logger(config):
    """Configure loguru logger based on config."""
    log_config = config.get("logging", {})
    level = log_config.get("level", "INFO")
    log_file = log_config.get("file", "/data/logs/rtsp-recorder.log")
    max_size = log_config.get("max_size", "10 MB")
    retention = log_config.get("retention", "7 days")
    console = log_config.get("console", True)

    logger.remove()

    log_format = (
        "{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | "
        "{extra[camera]:>10} | {message}"
    )

    password_filter = PasswordFilter()

    if console:
        logger.add(
            sys.stderr,
            format=log_format,
            level=level,
            filter=password_filter,
        )

    logger.add(
        log_file,
        format=log_format,
        level=level,
        rotation=max_size,
        retention=retention,
        compression="gz",
        filter=password_filter,
        enqueue=True,
    )

    logger.configure(extra={"camera": "main"})
    return logger
