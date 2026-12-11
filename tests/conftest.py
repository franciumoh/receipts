import datetime as dt
import itertools

import httpx
import pytest
from aiogram.types import Update

import receipts.db
from receipts.app import build_ctx
from receipts.bot import make_bot, make_dispatcher
from receipts.config import Settings
from tests.fakes import FakeMarket, FakeTelegram
from tests.helpers import AS_OF

TOKEN = "123456789:TEST-token-for-local-checks"
USER = {"id": 4242, "is_bot": False, "first_name": "Sam", "language_code": "en"}


@pytest.fixture
def clock(monkeypatch):
    """The app's wall clock, set to the moment the captured answers were taken."""
    state = {"t": AS_OF}
    monkeypatch.setattr(receipts.db, "_clock", lambda: state["t"])
    return state


@pytest.fixture
async def ctx(tmp_path, clock, request):
    """The app's context on fakes. Parametrized indirectly with a key, it seals receipts on the fake devnet."""
    fake = FakeMarket()
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    settings = Settings(bot_token=TOKEN, public_url="https://receipts.example", db_path=str(tmp_path / "receipts.db"),
                        solana_seal_secret=request.param if hasattr(request, "param") else "")
    c = await build_ctx(settings, http=http)
    c.cg.limiter.per_minute = 100000
    c.rpc.limiter.per_minute = 100000
    c.devnet.limiter.per_minute = 100000
    c.fake = fake
    yield c
    await http.aclose()
    await c.store.close()


class Chat:
    """A private chat with the bot: send updates in, read what the bot sent back."""

    def __init__(self, ctx):
        self.session = FakeTelegram()
        self.bot = make_bot(TOKEN, session=self.session)
        self.dp = make_dispatcher(ctx)
        self.ids = itertools.count(1000)

    async def send(self, text=None, *, forward_origin=None, entities=None, caption=None, user=USER, date=AS_OF):
        msg = {"message_id": next(self.ids), "from": user, "chat": {"id": user["id"], "first_name": user["first_name"], "type": "private"},
               "date": date}
        if text is not None:
            msg["text"] = text
        if caption is not None:
            msg["caption"] = caption
        if entities:
            msg["entities"] = entities
        if forward_origin:
            msg["forward_origin"] = forward_origin
        before = len(self.session.calls)
        await self.feed({"update_id": next(self.ids), "message": msg})
        return [c.text for c in self.session.calls[before:] if hasattr(c, "text")]

    async def command(self, text, user=USER):
        n = len(text.split()[0])
        return await self.send(text, entities=[{"type": "bot_command", "offset": 0, "length": n}], user=user)

    async def feed(self, update: dict):
        await self.dp.feed_update(self.bot, Update.model_validate(update, context={"bot": self.bot}))


@pytest.fixture
def chat(ctx):
    return Chat(ctx)


def ts(iso: str) -> int:
    return int(dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())
