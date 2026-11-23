"""Final output sanitization, daily UTC rotation and idempotent setup."""

import json
import logging
import sys
import time

import pytest

from ddagent.gateway.logging import SafeFormatter, configure_logging


@pytest.mark.parametrize("message,hidden", [
    ("Authorization: Basic synthetic-basic-password", "synthetic-basic-password"),
    ("{'Authorization': 'Digest synthetic-digest-secret'}", "synthetic-digest-secret"),
    ('{"Proxy-Authorization": "Basic synthetic-proxy-secret"}', "synthetic-proxy-secret"),
    ("Bearer synthetic-bearer-secret", "synthetic-bearer-secret"),
    ("https://user:synthetic-password@example.invalid/evidence?sig=synthetic-signature", "synthetic-password"),
    ("/evidence/example?token=synthetic-unknown-token&X-Amz-Signature=synthetic-signature", "synthetic-unknown-token"),
])
def test_formatter_redacts_credentials(message, hidden):
    record = logging.LogRecord("mcp.client", logging.ERROR, __file__, 1, message, (), None)
    text = SafeFormatter().format(record)
    assert hidden not in text and "synthetic-signature" not in text
    assert json.loads(text)["level"] == "ERROR"


def test_traceback_keeps_diagnostic_and_removes_secret(monkeypatch):
    monkeypatch.setenv("SYNTHETIC_API_KEY", "synthetic-key-without-prefix")
    try:
        raise OSError("disk failed; Authorization: Basic synthetic-basic https://invalid/?sig=synthetic-signature")
    except OSError:
        record = logging.LogRecord("uvicorn.error", logging.ERROR, __file__, 1,
            "request failed synthetic-key-without-prefix", (), sys.exc_info())
    text = SafeFormatter().format(record)
    assert "Traceback" in text and "OSError" in text and "disk failed" in text
    assert all(secret not in text for secret in ("synthetic-key-without-prefix", "synthetic-basic", "synthetic-signature"))


@pytest.mark.parametrize("header", ["Authorization", "Proxy-Authorization"])
@pytest.mark.parametrize("encoding", ["raw", "dict", "json"])
def test_digest_header_removes_all_comma_parameters(header, encoding):
    message = (header + ': Digest username="synthetic-user", realm="synthetic-realm", '
               'nonce="synthetic-nonce", response="synthetic-response", opaque="synthetic-opaque"'
               '\nOSError: keep diagnostic on next line')
    if encoding != "raw":
        value, diagnostic = message.split("\n")
        value = value.split(": ", 1)[1]
        message = (repr({header: value}) if encoding == "dict" else json.dumps({header: value})) + "\n" + diagnostic
    record = logging.LogRecord("uvicorn.error", logging.ERROR, __file__, 1, message, (), None)
    text = SafeFormatter().format(record)
    assert all(value not in text for value in ("synthetic-user", "synthetic-realm", "synthetic-nonce",
                                               "synthetic-response", "synthetic-opaque"))
    assert "OSError: keep diagnostic on next line" in text


def test_setup_rotation_and_access_log(tmp_path):
    root = logging.getLogger()
    names = ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "httpcore", "mcp")
    saved = [(logger, logger.handlers[:], logger.level, logger.propagate)
             for logger in [root, *(logging.getLogger(n) for n in names)]]
    try:
        first = configure_logging(tmp_path, "INFO")
        handler = configure_logging(tmp_path, "INFO")
        assert first not in root.handlers and len(root.handlers) == 2
        assert handler.utc and handler.when == "MIDNIGHT" and handler.backupCount == 14
        logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/%s" %d', "127.0.0.1", "GET",
            "/evidence/session?sig=synthetic-signature", "1.1", 200)
        handler.flush()
        assert "synthetic-signature" not in (tmp_path / "gateway.log").read_text()
        handler.rolloverAt = int(time.time()) - 1
        logging.getLogger("ddagent").warning("after rollover")
        handler.flush()
        assert list(tmp_path.glob("gateway.log.*"))
        assert "after rollover" in (tmp_path / "gateway.log").read_text()
    finally:
        for item in root.handlers[:]:
            if getattr(item, "_ddagent_owned", False):
                item.close()
        for logger, handlers, level, propagate in saved:
            logger.handlers, logger.level, logger.propagate = handlers, level, propagate
