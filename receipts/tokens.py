"""Step 1 of the pipeline: find Solana token addresses in a message.

Candidates are base58 runs of 32 to 44 characters in the text, the caption and the
addresses of links. A candidate counts when it decodes to exactly 32 bytes. Links to
pump.fun, DEX Screener, GeckoTerminal, Birdeye, Jupiter or Solscan need no special
handling: the address sits in them as the same string.
"""
import re
from dataclasses import dataclass, field

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_B58_INDEX = {c: i for i, c in enumerate(B58)}
_CANDIDATE = re.compile(r"(?<![1-9A-HJ-NP-Za-km-z])[1-9A-HJ-NP-Za-km-z]{32,44}(?![1-9A-HJ-NP-Za-km-z])")
_EVM = re.compile(r"(?<![0-9A-Za-z])0x[0-9a-fA-F]{40}(?![0-9A-Za-z])")

SOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
NOT_TIPS = frozenset({SOL, USDC, USDT})
MAX_TOKENS = 3


def b58decode(s: str) -> bytes:
    n = 0
    for ch in s:
        n = n * 58 + _B58_INDEX[ch]
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\x00" * (len(s) - len(s.lstrip("1"))) + body


def is_address(s: str) -> bool:
    """A Solana account address: base58 that decodes to exactly 32 bytes."""
    if not s or any(c not in _B58_INDEX for c in s) or not 32 <= len(s) <= 44:
        return False
    return len(b58decode(s)) == 32


@dataclass
class Found:
    tokens: list[str] = field(default_factory=list)   # every distinct candidate, in order of appearance
    other_network: bool = False                       # an 0x address was in the message

    @property
    def first(self) -> list[str]:
        return self.tokens[:MAX_TOKENS]


def find_tokens(*texts: str | None) -> Found:
    """Searches the given strings (text, caption, link addresses) in order."""
    found = Found()
    for text in texts:
        if not text:
            continue
        if _EVM.search(text):
            found.other_network = True
        for m in _CANDIDATE.finditer(text):
            addr = m.group(0)
            if addr in NOT_TIPS or addr in found.tokens or not is_address(addr):
                continue
            found.tokens.append(addr)
    return found


def message_texts(message) -> list[str]:
    """Text, caption and link addresses of an aiogram Message, in that order."""
    out = [message.text, message.caption]
    for ent in (message.entities or []) + (message.caption_entities or []):
        if ent.type == "text_link" and ent.url:
            out.append(ent.url)
    return [t for t in out if t]
