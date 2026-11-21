"""Console and optional UTF-8 file logging with UTC timestamps."""

import logging
import time
from pathlib import Path

from ddagent.timeutil import utc_now_iso


def setup_logging(level: str | int, log_dir: str | Path | None = None) -> None:
    """Configure stderr and an optional daily log without duplicate handlers."""
    root = logging.getLogger()
    root.setLevel(level)
    for handler in root.handlers[:]:
        if getattr(handler, "_ddagent_handler", False):
            root.removeHandler(handler)
            handler.close()
    formatter = logging.Formatter(
        "%(asctime)s.%(msecs)03dZ %(levelname)s %(name)s %(message)s", "%Y-%m-%dT%H:%M:%S"
    )
    formatter.converter = time.gmtime
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_dir is not None:
        directory = Path(log_dir)
        directory.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.FileHandler(directory / f"ddagent-{utc_now_iso()[:10]}.log", encoding="utf-8")
        )
    for handler in handlers:
        handler.setFormatter(formatter)
        handler._ddagent_handler = True
        root.addHandler(handler)
