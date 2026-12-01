"""Recover transaction boundaries without replaying their body or paid HTTP calls."""
import logging
import sqlite3
import time

NATIVE_BUSY_TIMEOUT = 0.25
RECOVERY_TIMEOUT = 120.0
_log = logging.getLogger(__name__)


def retry_busy(operation, *, stage, timeout=RECOVERY_TIMEOUT):
    """Retry only SQLite BUSY/LOCKED; a busy COMMIT keeps its transaction alive."""
    deadline = time.monotonic() + timeout
    warned = False
    while True:
        try:
            return operation()
        except sqlite3.OperationalError as error:
            code = getattr(error, 'sqlite_errorcode', None)
            busy = (code & 0xff in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                    if isinstance(code, int) else str(error).lower() in (
                        'database is locked', 'database table is locked', 'database schema is locked'))
            if not busy:
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise sqlite3.OperationalError(
                    f'SQLite lock recovery timed out ({stage}, {timeout:g}s)') from error
            if not warned:
                _log.warning('Recovering transient SQLite lock: %s', stage)
                warned = True
            time.sleep(min(0.05, remaining))
