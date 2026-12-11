#!/usr/bin/env bash
# Installs Receipts on a Debian 13 or Ubuntu 22.04/24.04 server, as root, next to whatever already runs there:
# a system user `receipts` without login, everything under /opt/receipts, the settings in /etc/receipts.env,
# and two sandboxed systemd services: the app on 127.0.0.1 and a Cloudflare quick tunnel to it.
# No packages, firewall, web server, kernel settings or other units are touched. Run it again to deploy
# new code; the database stays. deploy/remote-uninstall.sh removes all of it.
#
#   bash deploy/remote-install.sh --env FILE [--port 18080] [--dry-run]
#
#   --env FILE   settings as in .env.example; copied to /etc/receipts.env, mode 600. Needed the first time.
#   --port N     the app's port on 127.0.0.1, 1024-65535. Default 18080.
#   --dry-run    run the checks and print the plan, change nothing.
set -euo pipefail
umask 077

UV_VERSION=0.13.14
CLOUDFLARED_VERSION=2026.12.0
# SHA-256 of the release files as published on GitHub (astral-sh/uv, cloudflare/cloudflared), 11 December 2026.
UV_SHA256_X86_64=7102a7a85acbd33cd847451ead0b1e955ce28029e17ddb6bcc2bbc35f8fa2595
UV_SHA256_AARCH64=491d65a789c851fd4c05d7bcd053086bcfd0c949f4bacf80dff267da2d2b16bc
CLOUDFLARED_SHA256_AMD64=55a73f40dfac9bee4a3bde83d8e8ff9364ba35816c4921adca949dc4fb9ba3ef
CLOUDFLARED_SHA256_ARM64=113022beb797eb4bb1fa4a32f451aac7ea013dbfad1a55ee22b59c424bf2d373

ROOT=/opt/receipts
APP=$ROOT/app
BIN=$ROOT/bin
DATA=$ROOT/data
USER_HOME=$ROOT/home
MARK=$ROOT/.installed-by-receipts
ENV_FILE=/etc/receipts.env
UNIT_DIR=/etc/systemd/system
SERVICE_USER=receipts
STAMP="# Installed by receipts deploy/remote-install.sh"

die() { echo "remote-install: $*" >&2; exit 1; }

env_src="" port=18080 dry_run=0
while [ $# -gt 0 ]; do
  case "$1" in
    --env) [ $# -ge 2 ] || die "--env needs a file"; env_src=$2; shift 2 ;;
    --port) [ $# -ge 2 ] || die "--port needs a number"; port=$2; shift 2 ;;
    --dry-run) dry_run=1; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) die "unknown argument: $1 (see --help)" ;;
  esac
done

# ---------- checks: nothing is changed before all of them pass ----------

[ "$(id -u)" -eq 0 ] || die "run it as root"
[ -r /etc/os-release ] || die "no /etc/os-release"
os=$(. /etc/os-release && echo "${ID:-}:${VERSION_ID:-}")
os_name=$(. /etc/os-release && echo "${PRETTY_NAME:-unknown}")
case "$os" in
  debian:13|ubuntu:22.04|ubuntu:24.04) ;;
  *) die "made for Debian 13 and Ubuntu 22.04/24.04, this is $os_name" ;;
esac
for tool in curl sha256sum tar gzip cmp find systemctl journalctl ss useradd runuser getent install; do
  command -v "$tool" >/dev/null || die "$tool is missing; this script installs no packages"
done

case "$(uname -m)" in
  x86_64) uv_asset=uv-x86_64-unknown-linux-gnu.tar.gz; uv_sha=$UV_SHA256_X86_64
          cf_asset=cloudflared-linux-amd64; cf_sha=$CLOUDFLARED_SHA256_AMD64 ;;
  aarch64) uv_asset=uv-aarch64-unknown-linux-gnu.tar.gz; uv_sha=$UV_SHA256_AARCH64
           cf_asset=cloudflared-linux-arm64; cf_sha=$CLOUDFLARED_SHA256_ARM64 ;;
  *) die "unsupported CPU: $(uname -m)" ;;
esac

case "$port" in ''|*[!0-9]*) die "--port takes a number" ;; esac
[ "$port" -ge 1024 ] && [ "$port" -le 65535 ] || die "--port must be between 1024 and 65535"

SRC=$(cd "$(dirname "$0")/.." && pwd)
for f in pyproject.toml uv.lock receipts/__main__.py webapp/index.html; do
  [ -f "$SRC/$f" ] || die "$SRC doesn't look like the Receipts code: no $f"
done

ours=0
if [ -e "$ROOT" ] || [ -L "$ROOT" ]; then
  if [ -f "$MARK" ]; then
    ours=1
  elif [ -L "$ROOT" ] || [ ! -d "$ROOT" ] || [ -n "$(ls -A "$ROOT")" ]; then
    die "$ROOT exists and holds something else; not touching it"
  fi
fi

for f in "$UNIT_DIR/receipts.service" "$UNIT_DIR/receipts-tunnel.service" "$ENV_FILE"; do
  if [ -e "$f" ] && ! grep -qxF "$STAMP" "$f"; then die "$f exists and isn't ours; not touching it"; fi
done
for unit in receipts.service receipts-tunnel.service; do
  where=$(systemctl show -p FragmentPath --value "$unit" 2>/dev/null || true)
  if [ -n "$where" ] && [ "$where" != "$UNIT_DIR/$unit" ]; then die "another $unit exists at $where; not touching it"; fi
done

if getent passwd "$SERVICE_USER" >/dev/null; then
  [ "$(getent passwd "$SERVICE_USER" | cut -d: -f6)" = "$USER_HOME" ] || die "a user $SERVICE_USER exists and isn't ours"
  user_plan="exists, ours"
else
  ! getent group "$SERVICE_USER" >/dev/null || die "a group $SERVICE_USER exists without its user; not touching it"
  user_plan="create: system user, no login shell, home $USER_HOME"
fi

installed_port=""
[ "$ours" -eq 0 ] || installed_port=$(sed -n 's/^PORT=//p' "$MARK")
if [ -n "$(ss -Hltn "sport = :$port")" ]; then
  if ! { [ "$installed_port" = "$port" ] && systemctl is-active --quiet receipts.service; }; then
    die "port $port is taken; pick another with --port"
  fi
fi

env_keys=""
if [ -n "$env_src" ]; then
  [ -f "$env_src" ] || die "no file $env_src"
  grep -Eq '^BOT_TOKEN=.+' "$env_src" || die "$env_src has no BOT_TOKEN"
  ! grep -Eq '^[[:space:]]*export[[:space:]]' "$env_src" || die "$env_src uses 'export'; systemd wants plain KEY=value lines"
  ! grep -Eq '^[A-Z_][A-Z0-9_]*=.*[[:space:]]#' "$env_src" || die "$env_src has a comment after a value; put comments on their own lines"
  env_keys=$(grep -Eo '^[A-Z_][A-Z0-9_]*=' "$env_src" | tr -d '=' | tr '\n' ' ')
elif [ ! -f "$ENV_FILE" ]; then
  die "the first install needs --env FILE"
fi

uv_bin=$USER_HOME/.local/bin/uv
uv_now=""
if [ -x "$uv_bin" ]; then uv_now=$(runuser -u "$SERVICE_USER" -- "$uv_bin" --version 2>/dev/null || true); fi
case "$uv_now" in "uv $UV_VERSION"*) uv_plan="uv $UV_VERSION is there" ;;
  *) uv_plan="download uv $UV_VERSION from github.com/astral-sh/uv, check its SHA-256, put it in $USER_HOME/.local/bin" ;; esac
if [ -f "$BIN/cloudflared" ] && echo "$cf_sha  $BIN/cloudflared" | sha256sum -c --status -; then
  cf_plan="cloudflared $CLOUDFLARED_VERSION is there"
else
  cf_plan="download cloudflared $CLOUDFLARED_VERSION from github.com/cloudflare/cloudflared, check its SHA-256, put it in $BIN"
fi

cat <<EOF
Receipts install plan for $os_name, $(uname -m):
  user $SERVICE_USER: $user_plan
  $ROOT: $([ "$ours" -eq 1 ] && echo "ours, update the code and keep the data" || echo "create")
  $uv_plan
  $cf_plan
  copy the code from $SRC to $APP (no .git, .env, data)
  as $SERVICE_USER: Python 3.12 and the locked packages into $USER_HOME/venv (uv sync --frozen)
  settings: $([ -n "$env_src" ] && echo "$env_src -> $ENV_FILE, mode 600, keys: $env_keys" || echo "keep $ENV_FILE")
  receipts.service: the bot, the mini app and its API on 127.0.0.1:$port, at most 400 MB and 60% of a CPU
  receipts-tunnel.service: a Cloudflare quick tunnel to 127.0.0.1:$port, at most 150 MB and 60% of a CPU
  both enabled at boot; nothing else on this server is changed
EOF
[ "$dry_run" -eq 0 ] || { echo "dry run: nothing changed"; exit 0; }

# ---------- install ----------

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

fetch() {   # url, file, sha256
  curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --retry 3 -o "$2" "$1" || die "download failed: $1"
  echo "$3  $2" | sha256sum -c --status - || die "SHA-256 mismatch for $1; not installing it"
}

if ! getent passwd "$SERVICE_USER" >/dev/null; then
  nologin=$(command -v nologin || echo /usr/sbin/nologin)
  useradd --system --user-group --home-dir "$USER_HOME" --no-create-home --shell "$nologin" "$SERVICE_USER"
fi
install -d -m 755 -o root -g root "$ROOT" "$BIN"
if [ "$ours" -eq 0 ]; then
  printf '%s\nPORT=%s\n' "# Receipts lives here, installed by deploy/remote-install.sh; deploy/remote-uninstall.sh removes it." "$port" > "$MARK"
  chmod 644 "$MARK"
fi
install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$USER_HOME" "$DATA" "$USER_HOME/.local" "$USER_HOME/.local/bin"

case "$uv_plan" in download*)
  fetch "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$uv_asset" "$tmp/$uv_asset" "$uv_sha"
  mkdir "$tmp/uv"
  tar -xzf "$tmp/$uv_asset" -C "$tmp/uv"
  found=$(find "$tmp/uv" -type f -name uv -print -quit)
  [ -n "$found" ] || die "no uv binary in $uv_asset"
  install -m 755 -o "$SERVICE_USER" -g "$SERVICE_USER" "$found" "$uv_bin"
esac
case "$cf_plan" in download*)
  fetch "https://github.com/cloudflare/cloudflared/releases/download/$CLOUDFLARED_VERSION/$cf_asset" "$tmp/cloudflared" "$cf_sha"
  install -m 755 -o root -g root "$tmp/cloudflared" "$BIN/cloudflared"
esac

rm -rf -- "${APP:?}.new"
install -d -m 755 -o root -g root "$APP.new"
tar -C "$SRC" --exclude=./.git --exclude=./.venv --exclude=./data --exclude=./.env --exclude='*.env' \
    --exclude=__pycache__ --exclude=.pytest_cache -cf - . | tar -C "$APP.new" --no-same-owner -xf -
chown -R root:root "$APP.new"
chmod -R u=rwX,go=rX "$APP.new"
rm -rf -- "${APP:?}.old"
if [ -d "$APP" ]; then mv "$APP" "$APP.old"; fi
mv "$APP.new" "$APP"
rm -rf -- "${APP:?}.old"

echo "remote-install: installing Python and packages as $SERVICE_USER (a minute or two the first time)"
(cd "$APP" && runuser -u "$SERVICE_USER" -- env -i PATH=/usr/bin:/bin HOME="$USER_HOME" \
   UV_PROJECT_ENVIRONMENT="$USER_HOME/venv" UV_PYTHON_PREFERENCE=only-managed UV_NO_CONFIG=1 \
   nice -n 10 "$uv_bin" sync --frozen --no-dev --python 3.12) || die "uv sync failed"

if [ -n "$env_src" ]; then
  { echo "$STAMP"; grep -vxF "$STAMP" "$env_src"; } > "$tmp/receipts.env"
  install -m 600 -o root -g root "$tmp/receipts.env" "$ENV_FILE"
fi

HARDENING="NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
ProtectProc=invisible
RestrictSUIDSGID=yes
RestrictRealtime=yes
RestrictNamespaces=yes
LockPersonality=yes
SystemCallArchitectures=native
CapabilityBoundingSet=
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
UMask=0077"

cat > "$tmp/receipts.service" <<EOF
$STAMP
[Unit]
Description=Receipts: Telegram bot and mini app
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$SERVICE_USER
Group=$SERVICE_USER
WorkingDirectory=$ROOT
EnvironmentFile=$ENV_FILE
Environment=PYTHONPATH=$APP PYTHONDONTWRITEBYTECODE=1
ExecStart=$USER_HOME/venv/bin/python -m receipts --host 127.0.0.1 --port $port
Restart=on-failure
RestartSec=5
MemoryMax=400M
CPUQuota=60%
ReadWritePaths=$DATA
$HARDENING

[Install]
WantedBy=multi-user.target
EOF

cat > "$tmp/receipts-tunnel.service" <<EOF
$STAMP
[Unit]
Description=Receipts: Cloudflare quick tunnel to the mini app
After=network-online.target receipts.service
Wants=network-online.target

[Service]
Type=simple
User=$SERVICE_USER
Group=$SERVICE_USER
Environment=HOME=/tmp
ExecStart=$BIN/cloudflared tunnel --no-autoupdate --url http://127.0.0.1:$port
Restart=on-failure
RestartSec=10
MemoryMax=150M
CPUQuota=60%
InaccessiblePaths=-$DATA -$USER_HOME -$APP
$HARDENING

[Install]
WantedBy=multi-user.target
EOF

tunnel_changed=0
for unit in receipts.service receipts-tunnel.service; do
  if ! cmp -s "$tmp/$unit" "$UNIT_DIR/$unit"; then
    install -m 644 -o root -g root "$tmp/$unit" "$UNIT_DIR/$unit"
    [ "$unit" = receipts.service ] || tunnel_changed=1
  fi
done
printf '%s\nPORT=%s\nUV_VERSION=%s\nCLOUDFLARED_VERSION=%s\nINSTALLED_AT=%s\n' \
  "# Receipts lives here, installed by deploy/remote-install.sh; deploy/remote-uninstall.sh removes it." \
  "$port" "$UV_VERSION" "$CLOUDFLARED_VERSION" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$MARK"
chmod 644 "$MARK"

systemctl daemon-reload
systemctl enable --quiet receipts.service receipts-tunnel.service
systemctl restart receipts.service
if [ "$tunnel_changed" -eq 1 ] || ! systemctl is-active --quiet receipts-tunnel.service; then
  systemctl restart receipts-tunnel.service
fi

echo "remote-install: waiting for the app and the tunnel"
for _ in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
echo "  app on 127.0.0.1:$port: HTTP ${code:-none}"
url=""
for _ in $(seq 1 30); do
  inv=$(systemctl show -p InvocationID --value receipts-tunnel.service)
  url=$(journalctl --no-pager -o cat _SYSTEMD_INVOCATION_ID="$inv" 2>/dev/null | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -n 1 || true)
  [ -n "$url" ] && break
  sleep 1
done
echo "  tunnel: ${url:-no address yet, see bash deploy/remote-status.sh in a minute}"
echo "remote-install: done. Next: bash deploy/remote-status.sh shows the address and how to put it into PUBLIC_URL and BotFather."
