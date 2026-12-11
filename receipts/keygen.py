"""Makes the key that pays for seals: python -m receipts.keygen [.env]
The secret goes into the env file as SOLANA_SEAL_SECRET, and the file is left readable by its owner only.
Only the address is printed: that's where the SOL for the fees goes."""
import os
import sys
from pathlib import Path

from solders.keypair import Keypair

NAME = "SOLANA_SEAL_SECRET"


def main(argv: list[str]) -> int:
    path = Path(argv[0] if argv else ".env")
    lines = path.read_text().splitlines() if path.exists() else []
    if any(line.startswith(NAME + "=") and line.split("=", 1)[1].split("#", 1)[0].strip() for line in lines):
        print(f"{path} already has a {NAME}. Remove that line first if you really want a new key.", file=sys.stderr)
        return 1
    key = Keypair()
    lines = [line for line in lines if not line.startswith(NAME + "=")] + [f"{NAME}={key}"]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(path, 0o600)
    print(f"Seal payer: {key.pubkey()}")
    print("Send it a little SOL: 0.02 SOL pays for about four thousand seals. Test SOL for devnet: https://faucet.solana.com")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
