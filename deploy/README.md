# Deploying Receipts

Receipts runs as one process (bot, mini app, API and background jobs) on 127.0.0.1, and a Cloudflare quick tunnel makes the mini app reachable over HTTPS. The server's own address appears nowhere: Telegram and the mini app see only the tunnel's `https://….trycloudflare.com` address. No domain, Cloudflare account or open port is needed.

The scripts are written for Debian 13 and Ubuntu 22.04/24.04, run as root, and share the server with whatever already runs there: they install no packages and change no firewall, web server, kernel setting or other service.

## What goes where

| | |
|---|---|
| user `receipts` | a system user without login; both services run as it |
| `/opt/receipts/app` | the code, owned by root, read-only for the services |
| `/opt/receipts/home` | the user's home: uv (from its GitHub release, SHA-256 checked), Python 3.12 and the locked packages in `venv` |
| `/opt/receipts/bin/cloudflared` | cloudflared from its GitHub release, SHA-256 checked |
| `/opt/receipts/data` | the SQLite database, the only place the app can write to |
| `/etc/receipts.env` | the settings, root only (mode 600) |
| `receipts.service` | the app on `127.0.0.1:18080`; at most 600 MB of memory and 60% of a CPU |
| `receipts-tunnel.service` | the quick tunnel to it; at most 150 MB and 60% of a CPU, and no access to the code, the home or the data |

Both services run sandboxed: no new privileges, no capabilities, the whole file system read-only (`ProtectSystem=strict`), `/home` and `/root` hidden, a private `/tmp` and `/dev`.

## Before you start

- Only one copy of the bot may read its updates: stop any other run of the same bot (a local `make run`, say) before starting it on the server.
- The settings: copy `.env.example` to `receipts.env` and fill in `BOT_TOKEN`, `COINGECKO_API_KEY` and `COINGECKO_PLAN`. Leave `PUBLIC_URL` empty: the tunnel's address is known only once it runs.
- The archive, from the repository: `git archive --format=tar.gz --prefix=receipts/ -o receipts.tar.gz HEAD`. It holds committed files only, so no `.env`, `data/` or local databases.
- Copy both to the server, for example `rsync -av --partial receipts.tar.gz receipts.env root@SERVER:/root/`, and compare `sha256sum receipts.tar.gz` on both sides.
- Optionally look around first: `bash deploy/remote-recon.sh` (after unpacking) prints the system, free memory and disk, listening ports and running services, and changes nothing.

## Install

```
tar -xzf receipts.tar.gz && cd receipts
bash deploy/remote-install.sh --env ../receipts.env
bash deploy/remote-status.sh
```

`remote-install.sh` prints its plan before it changes anything and stops if port 18080 is taken, if `/opt/receipts` holds something that isn't its own, or if a `receipts` user, unit or settings file exists that it didn't make. `--dry-run` prints the plan only; `--port N` picks another local port. Then delete `../receipts.env`: the settings now live in `/etc/receipts.env`.

`remote-status.sh` shows both services, the tunnel's address, whether `PUBLIC_URL` matches it, and the last log lines with every secret from the settings masked.

## When the tunnel's address changes

A quick tunnel gets a new address every time it starts: after a reboot, or a restart of `receipts-tunnel`. Redeploying the code doesn't restart it. Each time:

1. `bash deploy/remote-status.sh` shows the new address and the exact commands: put it into `PUBLIC_URL` in `/etc/receipts.env`, then `systemctl restart receipts`.
2. In BotFather, set the bot's Main Mini App to the new address. Until then the `Open receipt` buttons lead to the old one.

## Quick tunnel limits

From Cloudflare's documentation, December 2026: the address changes with every start; there is no uptime guarantee, quick tunnels are for testing and development; up to 200 requests at a time, more get a 429; no Server-Sent Events (Receipts doesn't use them); anyone with the address can open it. The mini app's API answers only requests signed by Telegram. For a lasting address, use a named Cloudflare Tunnel on your own domain.

## Update, logs, removal

- New code: build and copy a new archive, unpack it, run `remote-install.sh` again (without `--env` it keeps the settings). The database stays; the bot restarts, the tunnel keeps its address.
- Logs: `journalctl -u receipts -f`, `journalctl -u receipts-tunnel -f`.
- The database is `/opt/receipts/data/receipts.db`; copy it with the service stopped (`systemctl stop receipts`).
- `bash deploy/remote-uninstall.sh` shows what it would remove; with `--yes` it removes the two services, `/etc/receipts.env`, `/opt/receipts` with the database, and the user, and nothing else. Their lines in the system journal stay.
- Seals on Solana: put `SOLANA_SEAL_SECRET` into `/etc/receipts.env` (make one locally with `python -m receipts.keygen`), fund its address, restart the service.
