"""Explicit per-job external profile; never fall back to campus credentials."""
import os
import time
import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

EXTERNAL_BASE = 'https://api.siliconflow.cn/v1'
EXTERNAL_MODEL = 'deepseek-ai/DeepSeek-V4.1-Flash'
EXTERNAL_VERSION = '20261017'
LEGACY_EXTERNAL_MODEL = 'deepseek-v4.1-flash-1017'


def external_model_config():
    if os.environ.get('PAPER_LINT_MODEL_PROVIDER') != 'external':
        return None
    if (os.environ.get('SILICONFLOW_ENABLED') != '1'
            or not os.environ.get('SILICONFLOW_API_KEY', '').strip()
            or os.environ.get('SILICONFLOW_BASE_URL', EXTERNAL_BASE).rstrip('/') != EXTERNAL_BASE
            or os.environ.get('SILICONFLOW_MODEL', EXTERNAL_MODEL) != EXTERNAL_MODEL
            or os.environ.get('PAPER_LINT_MODEL_ID') not in {EXTERNAL_MODEL, LEGACY_EXTERNAL_MODEL}
            or os.environ.get('PAPER_LINT_MODEL_VERSION') != EXTERNAL_VERSION):
        raise ValueError('校外模型配置不可用')
    return {'MAAS_API_KEY': os.environ['SILICONFLOW_API_KEY'].strip(), 'MAAS_BASE_URL': EXTERNAL_BASE,
            'MAAS_MODEL': EXTERNAL_MODEL, 'MAAS_MODEL_VERSION': EXTERNAL_VERSION,
            'MODEL_PROVIDER': 'siliconflow', 'PAPER_LINT_MODEL_PROVIDER': 'external'}


def wait_for_external_retry(error, remaining_time=None):
    """One request's provider-directed recovery, without a shared quota queue."""
    value = getattr(error, 'retry_after', None)
    if value is None:
        value = (getattr(error, 'headers', None) or {}).get('Retry-After', '1')
    try:
        delay = float(value)
    except (ValueError, TypeError):
        try:
            deadline = parsedate_to_datetime(str(value))
            delay = (deadline - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            delay = 1
    if not math.isfinite(delay) or delay > 60:
        raise error
    delay = max(0, delay)
    if remaining_time is not None and remaining_time() <= delay:
        raise TimeoutError('校外模型重试等待超时') from error
    time.sleep(delay)
