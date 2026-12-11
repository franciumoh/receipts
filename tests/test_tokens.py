"""Step 1: finding token addresses in a message."""
from receipts.tokens import NOT_TIPS, SOL, USDC, USDT, b58decode, find_tokens, is_address, message_texts
from tests.fakes import MINT, UNTRADED, WALLET

JIMMY, NETS, WOJAK, BONK, WIF = MINT["JIMMY"], MINT["NETs"], MINT["WOJAK"], MINT["BONK"], MINT["WIF"]


def test_address_in_plain_text():
    assert find_tokens(f"getting in now {JIMMY} 🚀").tokens == [JIMMY]


def test_address_inside_links():
    links = [f"https://pump.fun/coin/{JIMMY}", f"https://dexscreener.com/solana/{JIMMY}", f"https://www.geckoterminal.com/solana/tokens/{JIMMY}",
             f"https://birdeye.so/token/{JIMMY}?chain=solana", f"https://jup.ag/swap/SOL-{JIMMY}", f"https://solscan.io/token/{JIMMY}"]
    for link in links:
        assert find_tokens(f"look {link} now").tokens == [JIMMY], link


def test_address_in_caption_and_hidden_link():
    class Ent:
        def __init__(self, type, url=None):
            self.type, self.url = type, url

    class Msg:
        text = None
        caption = "chart below"
        entities = None
        caption_entities = [Ent("text_link", f"https://pump.fun/coin/{NETS}"), Ent("bold")]

    assert find_tokens(*message_texts(Msg())).tokens == [NETS]


def test_three_of_five():
    found = find_tokens(f"{JIMMY} {NETS}\n{WOJAK}, {BONK} and {WIF}")
    assert found.tokens == [JIMMY, NETS, WOJAK, BONK, WIF]
    assert found.first == [JIMMY, NETS, WOJAK]


def test_repeats_count_once():
    assert find_tokens(f"{JIMMY} again {JIMMY}", f"https://pump.fun/coin/{JIMMY}").tokens == [JIMMY]


def test_other_network():
    found = find_tokens("ape 0x6982508145454Ce325dDbE47a25d4ec3d2311933 now")
    assert found.tokens == [] and found.other_network


def test_not_32_bytes():
    # a base58 run of the right length that doesn't decode to 32 bytes
    s = "1" * 32
    assert len(b58decode(s)) == 32 and is_address(s)
    assert not is_address("z" * 44)              # 33 bytes
    assert find_tokens("z" * 44).tokens == []
    assert find_tokens("x" * 50).tokens == []     # longer runs are not cut into candidates


def test_sol_usdc_usdt_are_not_tips():
    assert {SOL, USDC, USDT} == NOT_TIPS
    assert find_tokens(f"{SOL} {USDC} {USDT} {JIMMY}").tokens == [JIMMY]


def test_demo_addresses_are_valid():
    assert is_address(WALLET) and is_address(UNTRADED)
