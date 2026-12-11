#!/usr/bin/env bash
# How Receipts runs on this server: both services, the tunnel's current address and whether PUBLIC_URL
# matches it, and the last log lines with every value from /etc/receipts.env masked. Changes nothing.
#
#   bash deploy/remote-status.sh [lines]     lines of each log, default 20
set -euo pipefail

ROOT=/opt/receipts
MARK=$ROOT/.installed-by-receipts
ENV_FILE=/etc/receipts.env
lines=${1:-20}

die() { echo "remote-status: $*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run it as root: the journal and $ENV_FILE need it"
[ -f "$MARK" ] || die "Receipts isn't installed here (no $MARK)"
case "$lines" in ''|*[!0-9]*) die "lines takes a number" ;; esac
port=$(sed -n 's/^PORT=//p' "$MARK")

# Every value of 12 characters or more from the settings, except PUBLIC_URL, becomes <hidden>.
mask() {
  awk -v envfile="$ENV_FILE" '
    BEGIN {
      while ((getline line < envfile) > 0) {
        if (line !~ /^[A-Z_][A-Z0-9_]*=/ || line ~ /^PUBLIC_URL=/) continue
        v = substr(line, index(line, "=") + 1)
        if (v ~ /^".*"$/ || v ~ /^\047.*\047$/) v = substr(v, 2, length(v) - 2)
        if (length(v) >= 12) secret[++n] = v
      }
    }
    {
      for (i = 1; i <= n; i++)
        while ((p = index($0, secret[i])) > 0)
          $0 = substr($0, 1, p - 1) "<hidden>" substr($0, p + length(secret[i]))
      print
    }'
}

for unit in receipts receipts-tunnel; do
  state=$(systemctl is-active "$unit.service" || true)
  boot=$(systemctl is-enabled "$unit.service" 2>/dev/null || true)
  since=$(systemctl show -p ActiveEnterTimestamp --value "$unit.service")
  mem=$(systemctl show -p MemoryCurrent --value "$unit.service")
  case "$mem" in ''|*[!0-9]*|????????????????*) mem="?" ;; *) mem="$((mem / 1048576)) MB" ;; esac
  restarts=$(systemctl show -p NRestarts --value "$unit.service")
  printf '%-16s %s, %s at boot, since %s, memory %s, restarts %s\n' "$unit" "$state" "$boot" "${since:-?}" "$mem" "${restarts:-?}"
done

code=$(curl -s -o /dev/null --max-time 5 -w '%{http_code}' "http://127.0.0.1:$port/" || true)
echo "app on 127.0.0.1:$port: HTTP $code"

inv=$(systemctl show -p InvocationID --value receipts-tunnel.service)
url=""
if [ -n "$inv" ]; then
  url=$(journalctl --no-pager -o cat _SYSTEMD_INVOCATION_ID="$inv" 2>/dev/null \
        | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -n 1 || true)
fi
public=$(sed -n 's/^PUBLIC_URL=//p' "$ENV_FILE" | tail -n 1 | tr -d "\"'")
if [ -z "$url" ]; then
  echo "tunnel address: none yet (the tunnel is down or still starting)"
else
  code=$(curl -s -o /dev/null --max-time 10 -w '%{http_code}' "$url/" || true)
  echo "tunnel address: $url (HTTP $code; a new tunnel can take a minute to answer)"
fi
echo "PUBLIC_URL: ${public:-empty}"
if [ -n "$url" ] && [ "$url" != "$public" ]; then
  cat <<EOF
The tunnel's address isn't PUBLIC_URL yet. To switch:
  grep -q '^PUBLIC_URL=' $ENV_FILE && sed -i 's|^PUBLIC_URL=.*|PUBLIC_URL=$url|' $ENV_FILE || echo 'PUBLIC_URL=$url' >> $ENV_FILE
  systemctl restart receipts
and in BotFather set the bot's Main Mini App to $url
EOF
fi

for unit in receipts receipts-tunnel; do
  echo
  echo "--- last $lines lines of $unit ---"
  journalctl -u "$unit.service" -n "$lines" --no-pager -o short-iso 2>/dev/null | mask
done
