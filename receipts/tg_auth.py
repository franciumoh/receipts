"""Checking the mini app's initData, as Telegram describes it in "Validating data received via the Mini App":
the data-check-string is every received field except hash, sorted by name, as key=value joined by
line feeds; the key is HMAC-SHA-256 of the bot token keyed with "WebAppData"."""
import hashlib
import hmac
import json
from urllib.parse import parse_qsl, urlencode

from . import db

MAX_AGE = 86400


class AuthError(Exception):
    pass


def check_init_data(init_data: str, bot_token: str, max_age: int = MAX_AGE, now: float | None = None) -> dict:
    """The fields of a genuine, fresh initData, with user decoded. Raises AuthError otherwise."""
    if not init_data or not bot_token:
        raise AuthError("no data")
    try:
        fields = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError as e:
        raise AuthError("malformed") from e
    received = fields.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise AuthError("bad signature")
    try:
        auth_date = int(fields.get("auth_date", "0"))
    except ValueError as e:
        raise AuthError("bad auth_date") from e
    if (now if now is not None else db.now()) - auth_date > max_age:
        raise AuthError("expired")
    if "user" in fields:
        try:
            fields["user"] = json.loads(fields["user"])
        except ValueError as e:
            raise AuthError("bad user") from e
    return fields


def sign_init_data(fields: dict, bot_token: str) -> str:
    """Builds an initData string the way Telegram signs it. For tests and the local end-to-end check."""
    plain = {k: (json.dumps(v, separators=(",", ":")) if isinstance(v, dict) else str(v)) for k, v in fields.items()}
    check = "\n".join(f"{k}={v}" for k, v in sorted(plain.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    plain["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(plain)
