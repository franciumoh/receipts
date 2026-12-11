"""The process entry point: what it writes to the log."""
import logging
import sys

from receipts.__main__ import Redacted
from tests.conftest import TOKEN


def test_log_lines_never_carry_the_bot_token():
    try:
        raise RuntimeError(f"POST https://api.telegram.org/bot{TOKEN}/getUpdates failed")
    except RuntimeError:
        record = logging.LogRecord("aiogram", logging.ERROR, __file__, 1, "request to %s", (f"/bot{TOKEN}/getMe",), sys.exc_info())
    line = Redacted(TOKEN).format(record)
    assert TOKEN not in line and line.count("<bot token>") == 2
    assert "request to /bot<bot token>/getMe" in line and "Traceback" in line


def test_without_a_token_lines_stay_as_they_are():
    record = logging.LogRecord("receipts", logging.INFO, __file__, 1, "market data: %s", ("keyless",), None)
    assert Redacted("").format(record).endswith("INFO receipts: market data: keyless")
