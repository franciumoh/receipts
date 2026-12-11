"""Settings, read once from environment variables (see .env.example)."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    bot_token: str = ""
    public_url: str = ""
    coingecko_api_key: str = ""
    coingecko_plan: str = "demo"
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"
    solana_cluster: str = "devnet"
    solana_seal_secret: str = ""
    db_path: str = "data/receipts.db"

    @classmethod
    def from_env(cls, env=None) -> "Settings":
        env = os.environ if env is None else env

        def get(name: str, default: str) -> str:
            value = (env.get(name) or "").strip()
            return value or default

        plan = get("COINGECKO_PLAN", "demo")
        if plan not in ("demo", "pro"):
            raise ValueError(f"COINGECKO_PLAN must be demo or pro, not {plan!r}")
        cluster = get("SOLANA_CLUSTER", "devnet")
        if cluster not in ("devnet", "mainnet-beta"):
            raise ValueError(f"SOLANA_CLUSTER must be devnet or mainnet-beta, not {cluster!r}")
        return cls(
            bot_token=get("BOT_TOKEN", ""),
            public_url=get("PUBLIC_URL", "").rstrip("/"),
            coingecko_api_key=get("COINGECKO_API_KEY", ""),
            coingecko_plan=plan,
            solana_rpc_url=get("SOLANA_RPC_URL", cls.solana_rpc_url),
            solana_cluster=cluster,
            solana_seal_secret=get("SOLANA_SEAL_SECRET", ""),
        )

    @property
    def data_plan(self) -> str:
        """pro, demo, or keyless: without a key the onchain data comes from the public GeckoTerminal API."""
        return self.coingecko_plan if self.coingecko_api_key else "keyless"
