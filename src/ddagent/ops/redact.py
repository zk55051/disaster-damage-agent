"""Operational output must never publish credentials or signed query strings."""

import os
import re
from urllib.parse import urlsplit, urlunsplit

SECRET_NAME = re.compile(r"token|secret|password|credential|api.?key", re.I)
URL = re.compile(r"https?://[^\s<>\"']+", re.I)
QUERY = re.compile(r"([/?][^\s<>\"'?]*)\?[^\s<>\"']*")
BEARER = re.compile(r"\bBearer\s+[^\s,;\"']+", re.I)
# Authentication schemes can contain quoted strings, commas and escaped
# quotes. Drop the complete physical line after the header label; trying to
# infer its last comma/quote can expose Digest nonce/response parameters.
# A following traceback/diagnostic line remains available.
AUTHORIZATION = re.compile(r"([\"']?(?:proxy[-_])?authorization[\"']?\s*[:=]\s*)[^\r\n]*", re.I)
ASSIGNMENT = re.compile(
    r"((?:[\"']?)(?:[\w-]*(?:token|secret|password|credential|api[_-]?key|signature)[\w-]*|sig)"
    r"[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;}]+)", re.I)


def environment_secrets(extra_envs=()) -> tuple[str, ...]:
    return tuple(sorted({value for name, value in os.environ.items()
                         if value and (SECRET_NAME.search(name) or name in extra_envs)}, key=len, reverse=True))


def remove_url_credentials(text: str) -> str:
    def clean_url(match):
        try:
            url = urlsplit(match[0])
            host = url.netloc.rsplit("@", 1)[-1]
            return urlunsplit((url.scheme, host, url.path, "", ""))
        except ValueError:
            return "[redacted-url]"

    text = URL.sub(clean_url, text)
    return QUERY.sub(r"\1", text)


def redact(text: str, *, secrets=()) -> str:
    for value in sorted(set(secrets) | set(environment_secrets()), key=len, reverse=True):
        text = text.replace(value, "[redacted]")
    text = AUTHORIZATION.sub(r'\1"[redacted]"', text)
    text = BEARER.sub("Bearer [redacted]", text)
    text = remove_url_credentials(text)
    return ASSIGNMENT.sub(r'\1"[redacted]"', text)
