"""UTC daily JSON logs; final formatting also sanitizes exception tracebacks.

Uvicorn 0.44.0 logging.AccessFormatter uses the five access args below. No
headers are logged, and the request target is reduced to its path.
"""

import json
import logging
import re
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from ddagent.ops.redact import environment_secrets, redact
from ddagent.timeutil import utc_now_iso


class SafeFormatter(logging.Formatter):
    def __init__(self, secrets=()):
        super().__init__()
        self.secrets = tuple(secrets)

    def format(self, record):
        message = record.getMessage()
        if record.name == "uvicorn.access" and isinstance(record.args, tuple) and len(record.args) == 5:
            peer, method, target, version, status = record.args
            message = f'{peer} - "{method} {target.split("?", 1)[0]} HTTP/{version}" {status}'
        if record.exc_info:
            message += "\n" + self.formatException(record.exc_info)
        if record.stack_info:
            message += "\n" + record.stack_info
        message = re.sub(r"\bs-[0-9a-f]{16}\b", "[session]", message)
        return json.dumps({"at": utc_now_iso(), "level": record.levelname, "logger": record.name,
                           "message": redact(message, secrets=self.secrets)}, ensure_ascii=False)


def configure_logging(directory: Path, level: str, *, secret_envs=()) -> TimedRotatingFileHandler:
    """Install once per process configuration, also owning noisy SDK handlers."""
    directory.mkdir(parents=True, exist_ok=True)
    formatter = SafeFormatter(environment_secrets(secret_envs))
    file = TimedRotatingFileHandler(directory / "gateway.log", when="midnight", interval=1,
                                   backupCount=14, encoding="utf-8", utc=True, delay=True)
    file.setFormatter(formatter)
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root = logging.getLogger()
    for handler in root.handlers[:]:
        root.removeHandler(handler)
        if getattr(handler, "_ddagent_owned", False):
            handler.close()
    for handler in (file, console):
        handler._ddagent_owned = True
        root.addHandler(handler)
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "httpcore", "mcp"):
        logger = logging.getLogger(name)
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            if getattr(handler, "_ddagent_owned", False):
                handler.close()
        logger.propagate = True
        logger.setLevel(level.upper())
    # TimedRotatingFileHandler.utc controls its midnight calculation; formatter
    # timestamps come from utc_now_iso, independently of the host timezone.
    assert file.utc and file.when == "MIDNIGHT"
    return file
