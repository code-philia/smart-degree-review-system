"""Retry one unfinished model operation without replaying its completed siblings."""
import errno
from http.client import IncompleteRead
import socket
import sqlite3
import time
from urllib.error import HTTPError, URLError

from paper_compiler.timeout_recovery import ProviderReadTimeout


def is_transient_failure(error):
    if isinstance(error, sqlite3.OperationalError):
        return getattr(error, 'request_not_sent', False) and (
            'locked' in str(error).lower() or 'busy' in str(error).lower())
    if isinstance(error, ProviderReadTimeout):
        # The transport already retries read timeouts; typo discovery can then split.
        return False
    if isinstance(error, RuntimeError) and isinstance(error.__cause__, HTTPError):
        error = error.__cause__
    if isinstance(error, HTTPError):
        return error.code in {408, 429, 500, 502, 503, 504}
    if isinstance(error, URLError):
        error = error.reason
        if isinstance(error, TimeoutError):
            return True
    if isinstance(error, socket.gaierror):
        return error.errno == socket.EAI_AGAIN
    return isinstance(error, (ConnectionError, IncompleteRead)) or (
        isinstance(error, OSError) and error.errno in {
            errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT})


def retry_transient_operation(operation):
    carried = {'input_tokens': 0, 'output_tokens': 0}
    for attempt in range(3):
        try:
            data, usage = operation()
        except Exception as error:
            known = getattr(error, 'known_model_usage', {})
            for key in carried:
                carried[key] += known.get(key, 0)
            if attempt == 2 or not is_transient_failure(error):
                if any(carried.values()):
                    error.known_model_usage = carried
                raise
            time.sleep(2 ** attempt)
        else:
            if any(carried.values()):
                usage = {**usage, **{key: usage.get(key, 0) + value for key, value in carried.items()}}
            return data, usage
