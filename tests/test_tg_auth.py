"""Mini app requests: initData signed by Telegram for this bot, no older than a day."""
import pytest

from receipts.tg_auth import AuthError, check_init_data, sign_init_data

TOKEN = "123456789:TEST-token-for-local-checks"
USER = {"id": 4242, "first_name": "Sam", "language_code": "en"}


def fields(auth_date=1796970000):
    return {"query_id": "AAH", "user": USER, "auth_date": auth_date, "signature": "sig", "start_param": "example"}


def test_valid_signature():
    data = check_init_data(sign_init_data(fields(), TOKEN), TOKEN, now=1796970100)
    assert data["user"]["id"] == 4242 and data["start_param"] == "example"


def test_tampered_data_is_rejected():
    good = sign_init_data(fields(), TOKEN)
    with pytest.raises(AuthError):
        check_init_data(good.replace("4242", "4243"), TOKEN, now=1796970100)


def test_another_bots_signature_is_rejected():
    with pytest.raises(AuthError):
        check_init_data(sign_init_data(fields(), "987654321:OTHER"), TOKEN, now=1796970100)


def test_corrupted_hash_is_rejected():
    good = sign_init_data(fields(), TOKEN)
    with pytest.raises(AuthError):
        check_init_data(good[:-4] + "0000", TOKEN, now=1796970100)


def test_older_than_a_day_is_rejected():
    data = sign_init_data(fields(auth_date=1796970000), TOKEN)
    check_init_data(data, TOKEN, now=1796970000 + 86400)
    with pytest.raises(AuthError):
        check_init_data(data, TOKEN, now=1796970000 + 86401)


def test_empty_or_garbage():
    for bad in ("", "hash", "a=1&&&", "user=%7B&hash=00"):
        with pytest.raises(AuthError):
            check_init_data(bad, TOKEN, now=1796970100)
