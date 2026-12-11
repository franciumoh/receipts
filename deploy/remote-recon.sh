#!/usr/bin/env bash
# A read-only look at a server before installing Receipts: the system, free memory and disk, load,
# listening ports (addresses shown only as loopback, all or one address), running services, a few tools,
# and whether anything named receipts is already there. It changes nothing.
#
#   bash deploy/remote-recon.sh [port]      port: the one remote-install.sh would use, default 18080
set -uo pipefail

port=${1:-18080}
have() { command -v "$1" >/dev/null 2>&1; }
section() { printf '\n== %s ==\n' "$1"; }

section system
if [ -r /etc/os-release ]; then (. /etc/os-release && echo "${PRETTY_NAME:-unknown}"); fi
echo "kernel $(uname -r), $(uname -m), $(nproc 2>/dev/null || echo '?') CPU"
have systemctl && systemctl --version | head -n 1
uptime

section memory
free -m

section disk
df -h / /opt 2>/dev/null | awk '!seen[$0]++'

section "listening ports"
if have ss; then
  ss -Hltnup 2>/dev/null | awk '{
    addr = $5; port = addr; sub(/.*:/, "", port); host = substr(addr, 1, length(addr) - length(port) - 1)
    if (host ~ /^(127\.|\[::1\]|::1)/) where = "loopback"
    else if (host ~ /^(0\.0\.0\.0|\*|\[::\]|::)$/) where = "all addresses"
    else where = "one address"
    proc = $0; if (sub(/.*users:\(\("/, "", proc)) sub(/".*/, "", proc); else proc = "?"
    printf "%-4s %-6s %-14s %s\n", $1, port, where, proc
  }' | sort -u -k2,2n -k1,1
else
  echo "ss is missing"
fi

section "running services"
have systemctl && systemctl list-units --type=service --state=running --no-legend --no-pager 2>/dev/null | awk '{print "  " $1}'

section tools
for tool in docker python3 curl tar sha256sum runuser useradd uv cloudflared caddy nginx; do
  if have "$tool"; then echo "  $tool: $(command -v "$tool")"; else echo "  $tool: no"; fi
done

section receipts
[ -e /opt/receipts ] && echo "  /opt/receipts exists$([ -f /opt/receipts/.installed-by-receipts ] && echo ', installed by remote-install.sh')" || echo "  /opt/receipts: none"
getent passwd receipts >/dev/null && echo "  user receipts exists" || echo "  user receipts: none"
for unit in receipts.service receipts-tunnel.service; do
  where=$(systemctl show -p FragmentPath --value "$unit" 2>/dev/null)
  echo "  $unit: ${where:-none}"
done
[ -e /etc/receipts.env ] && echo "  /etc/receipts.env exists" || echo "  /etc/receipts.env: none"
if have ss; then
  [ -n "$(ss -Hltn "sport = :$port" 2>/dev/null)" ] && echo "  port $port: taken" || echo "  port $port: free"
fi
