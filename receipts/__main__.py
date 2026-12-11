"""python -m receipts [--host 127.0.0.1] [--port 8080]. Settings come from the environment (.env.example)."""
import argparse
import logging

import uvicorn

from .app import create_app
from .config import Settings

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class Redacted(logging.Formatter):
    """Log lines with the bot token cut out, error messages and tracebacks included."""

    def __init__(self, secret: str):
        super().__init__(FORMAT)
        self.secret = secret

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        return line.replace(self.secret, "<bot token>") if self.secret else line


def main() -> None:
    ap = argparse.ArgumentParser(prog="receipts")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()
    settings = Settings.from_env()
    handler = logging.StreamHandler()
    handler.setFormatter(Redacted(settings.bot_token))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # No access log: requests come from people's phones, and Receipts keeps nothing about them it doesn't need.
    # log_config=None: uvicorn's own lines go through the same handler.
    uvicorn.run(create_app(settings), host=args.host, port=args.port, access_log=False, log_config=None)


if __name__ == "__main__":
    main()
