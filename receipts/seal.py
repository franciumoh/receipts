"""Step 6, the seal: a receipt's fingerprint goes into a Solana transaction through the Memo program.
Anyone can read it back and recompute the fingerprint, so the price and the time on a receipt
can't be edited afterwards without it showing."""
import base64
import logging

from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV0
from solders.pubkey import Pubkey
from solders.transaction import VersionedTransaction

from . import formulas as F
from .db import Store, now
from .solana_rpc import RpcError, SolanaRpc

log = logging.getLogger(__name__)

MEMO_PROGRAM = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
PREFIX = "receipts:v1:"
DEVNET_RPC = "https://api.devnet.solana.com"
BATCH = 5                  # seals looked at per run of the job
TRIES = 3                  # failures in a row before a seal is given up
FEE = 5000                 # lamports per seal: one signature, no priority fee
LOST_AFTER = 120           # s; the blockhash has expired by then, so a transaction not seen yet never landed
AIRDROP = 1_000_000_000    # lamports asked of the devnet faucet: 1 SOL


def memo_of(r: dict) -> str:
    """The memo for a receipt, recomputed from its own fields."""
    return PREFIX + F.fingerprint(r["no"], r["source_id"], r["token"], r["tipped_at"], r["price_then"], r["pool"])


def load_payer(secret: str) -> Keypair:
    """SOLANA_SEAL_SECRET as receipts.keygen writes it (base58), or as solana-keygen does (a JSON list of 64 numbers)."""
    secret = secret.strip()
    return Keypair.from_json(secret) if secret.startswith("[") else Keypair.from_base58_string(secret)


def transaction(payer: Keypair, memo: str, blockhash: str) -> bytes:
    ix = Instruction(Pubkey.from_string(MEMO_PROGRAM), memo.encode(), [AccountMeta(payer.pubkey(), True, False)])
    msg = MessageV0.try_compile(payer=payer.pubkey(), instructions=[ix], address_lookup_table_accounts=[],
                                recent_blockhash=Hash.from_string(blockhash))
    return bytes(VersionedTransaction(msg, [payer]))


def memo_in(tx: dict | None) -> str | None:
    """The memo of a transaction that went through, from getTransaction with jsonParsed encoding."""
    if not tx or tx["meta"]["err"] is not None:
        return None
    for ix in tx["transaction"]["message"]["instructions"]:
        if ix.get("program") == "spl-memo":
            return ix["parsed"]
    return None


class Sealer:
    """The queue in the seals table: a job every ten seconds sends what waits and confirms what was sent,
    one transaction per receipt."""

    def __init__(self, store: Store, rpc: SolanaRpc, payer: Keypair, cluster: str):
        self.store = store
        self.rpc = rpc
        self.payer = payer
        self.address = str(payer.pubkey())
        self.cluster = cluster
        self.warned_at = 0

    async def queue(self, receipt_id: str, fingerprint: str) -> None:
        await self.store.queue_seal(receipt_id, PREFIX + fingerprint, self.cluster)

    async def prepare(self) -> None:
        """At start: say which address pays, and on devnet ask the faucet for SOL when there is too little."""
        lamports = await self.balance()
        log.info("seals on Solana %s, paid by %s, balance %.6f SOL", self.cluster, self.address, lamports / 1e9)
        if lamports >= FEE * BATCH:
            return
        if self.cluster != "devnet":
            log.warning("send SOL to %s: seals wait until it has some (0.02 SOL pays for about four thousand)", self.address)
            return
        try:
            await self.rpc.call("requestAirdrop", [self.address, AIRDROP])
            log.info("asked the devnet faucet for %d SOL", AIRDROP // 10**9)
        except RpcError as e:
            log.warning("the devnet faucet said no (%s): send devnet SOL to %s by hand, at https://faucet.solana.com", e, self.address)

    async def balance(self) -> int:
        return (await self.rpc.call("getBalance", [self.address, {"commitment": "confirmed"}]))["value"]

    async def run(self) -> None:
        """One run of the job."""
        due = await self.store.seals_due(BATCH)
        if any(s["status"] == "pending" for s in due) and not await self._funded():
            due = [s for s in due if s["status"] == "sent"]
        for s in due:
            try:
                await (self._confirm(s) if s["status"] == "sent" else self._send(s))
            except RpcError as e:
                await self._failed(s, str(e))

    async def _funded(self) -> bool:
        """Without SOL for the fee every send would fail; the seals wait instead of using up their tries."""
        try:
            lamports = await self.balance()
        except RpcError as e:
            log.warning("seals wait: no balance for %s: %s", self.address, e)
            return False
        if lamports >= FEE * BATCH:
            return True
        if now() - self.warned_at >= 600:
            self.warned_at = now()
            log.warning("seals wait: %s has %d lamports, a seal costs %d", self.address, lamports, FEE)
        return False

    async def _send(self, s: dict) -> None:
        blockhash = (await self.rpc.call("getLatestBlockhash", [{"commitment": "finalized"}]))["value"]["blockhash"]
        raw = transaction(self.payer, s["memo"], blockhash)
        signature = await self.rpc.call("sendTransaction", [base64.b64encode(raw).decode(), {"encoding": "base64"}])
        await self.store.seal_sent(s["receipt_id"], signature, now())

    async def _confirm(self, s: dict) -> None:
        status = (await self.rpc.call("getSignatureStatuses", [[s["signature"]], {"searchTransactionHistory": True}]))["value"][0]
        if status is None:
            if now() - s["sent_at"] > LOST_AFTER:
                await self._failed(s, "the transaction never landed")
        elif status["err"] is not None:
            await self._failed(s, f"the transaction failed: {status['err']}")
        elif status["confirmationStatus"] == "finalized":
            await self.store.seal_done(s["receipt_id"], status["slot"], now())
            log.info("receipt %s sealed on %s in slot %d", s["receipt_id"], self.cluster, status["slot"])

    async def _failed(self, s: dict, reason: str) -> None:
        tries = s["attempts"] + 1
        await self.store.seal_failed(s["receipt_id"], tries, given_up=tries >= TRIES)
        if tries >= TRIES:
            log.warning("seal of receipt %s given up after %d tries: %s", s["receipt_id"], tries, reason)
        else:
            log.warning("seal of receipt %s failed, try %d of %d: %s", s["receipt_id"], tries, TRIES, reason)


async def check(rpc: SolanaRpc, r: dict, seal: dict) -> bool:
    """Reads the sealed transaction back and compares its memo with the fingerprint recomputed from the receipt now."""
    tx = await rpc.call("getTransaction", [seal["signature"], {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1,
                                                                "commitment": "finalized"}])
    return memo_in(tx) == memo_of(r)
