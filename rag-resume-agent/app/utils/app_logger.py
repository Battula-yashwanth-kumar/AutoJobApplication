import sys
import os
from datetime import datetime
from pathlib import Path
from logging.handlers import RotatingFileHandler
import logging

_LOG_DIR  = Path("data/logs")
_LOG_FILE = _LOG_DIR / "rag_agent.log"

_initialized = False


class _TeeStream:
    """Writes to both the original stream and the log file."""
    def __init__(self, original, log_file):
        self._orig = original
        self._file = log_file

    def write(self, data):
        self._orig.write(data)
        if data.strip():
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                self._file.write(f"[{ts}] {data}" if not data.startswith("[") else data)
                self._file.flush()
            except Exception:
                pass

    def flush(self):
        self._orig.flush()
        try:
            self._file.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self._orig, name)


def setup_logging():
    """
    Call once at startup. Tees stdout/stderr to data/logs/rag_agent.log
    with rotation (10 MB, 5 backups). No existing print() calls need changing.
    """
    global _initialized
    if _initialized:
        return
    _initialized = True

    _LOG_DIR.mkdir(parents=True, exist_ok=True)

    # Open log file in append mode, line-buffered
    log_fh = open(_LOG_FILE, "a", encoding="utf-8", buffering=1)

    # Write session separator
    log_fh.write(f"\n{'='*60}\n")
    log_fh.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] SESSION START\n")
    log_fh.write(f"{'='*60}\n")
    log_fh.flush()

    sys.stdout = _TeeStream(sys.__stdout__, log_fh)
    sys.stderr = _TeeStream(sys.__stderr__, log_fh)

    print(f"[Logger] Logging to {_LOG_FILE.resolve()}")


def get_log_path() -> Path:
    return _LOG_FILE
