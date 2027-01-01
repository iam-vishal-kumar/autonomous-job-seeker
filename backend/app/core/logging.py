import json
import logging
import re
import sys
from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_SECRET = re.compile(
    r"(?i)(authorization|api[_-]?key|app_key|password|secret|token|code_verifier)(\"?\s*[:=]\s*\"?)(bearer\s+)?[^\s\"&,}]+"
)
_KEY = re.compile(r"sk-ant-[A-Za-z0-9_-]+")


_URL_PASSWORD = re.compile(r"(\w+://[^\s:/@]*:)[^\s@/]+@")


def redact(text: str) -> str:
    text = _URL_PASSWORD.sub(r"\1[redacted]@", text)
    return _KEY.sub("[redacted]", _SECRET.sub(r"\1\2[redacted]", text))


class _Formatter(logging.Formatter):
    def __init__(self, as_json: bool):
        super().__init__("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s")
        self.as_json = as_json

    def format(self, record: logging.LogRecord) -> str:
        record.request_id = request_id_var.get()
        line = redact(super().format(record))
        if not self.as_json:
            return line
        entry = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "request_id": record.request_id,
            "message": redact(record.getMessage()),
        }
        if record.exc_info:
            entry["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: str, as_json: bool) -> None:
    # stderr, because stdout carries the protocol in MCP stdio servers.
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_Formatter(as_json))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # These log full request URLs, which can carry provider API keys.
    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
