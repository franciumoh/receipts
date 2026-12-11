#!/usr/bin/env bash
# Removes what deploy/remote-install.sh put on this server, and nothing else: the two services, /etc/receipts.env,
# /opt/receipts (with the database) and the receipts user. Without --yes it only shows what would go.
# Their lines in the system journal stay: the journal belongs to the whole server.
#
#   bash deploy/remote-uninstall.sh          what would be removed
#   bash deploy/remote-uninstall.sh --yes    remove it
set -euo pipefail

ROOT=/opt/receipts
MARK=$ROOT/.installed-by-receipts
ENV_FILE=/etc/receipts.env
UNIT_DIR=/etc/systemd/system
SERVICE_USER=receipts
STAMP="# Installed by receipts deploy/remote-install.sh"

die() { echo "remote-uninstall: $*" >&2; exit 1; }
yes=0
case "${1:-}" in
  "") ;;
  --yes) yes=1 ;;
  -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
  *) die "unknown argument: $1 (see --help)" ;;
esac
[ "$(id -u)" -eq 0 ] || die "run it as root"
[ -f "$MARK" ] || die "no $MARK: Receipts wasn't installed here by remote-install.sh; nothing removed"

units=()
for unit in receipts-tunnel.service receipts.service; do
  if [ -f "$UNIT_DIR/$unit" ]; then
    if grep -qxF "$STAMP" "$UNIT_DIR/$unit"; then units+=("$unit"); else echo "keeping $UNIT_DIR/$unit: not ours"; fi
  fi
done
env_ours=0
if [ -f "$ENV_FILE" ]; then
  if grep -qxF "$STAMP" "$ENV_FILE"; then env_ours=1; else echo "keeping $ENV_FILE: not ours"; fi
fi
user_ours=0
if getent passwd "$SERVICE_USER" >/dev/null; then
  if [ "$(getent passwd "$SERVICE_USER" | cut -d: -f6)" = "$ROOT/home" ]; then user_ours=1; else echo "keeping user $SERVICE_USER: not ours"; fi
fi

echo "To remove:"
for unit in ${units[@]+"${units[@]}"}; do echo "  service $unit (stopped, disabled, unit file deleted)"; done
[ "$env_ours" -eq 0 ] || echo "  $ENV_FILE"
echo "  $ROOT: the code, uv, Python, cloudflared and the database $ROOT/data/receipts.db"
[ "$user_ours" -eq 0 ] || echo "  user and group $SERVICE_USER"
if [ "$yes" -eq 0 ]; then
  echo "Nothing removed. To keep the database, copy $ROOT/data/receipts.db first; then run again with --yes."
  exit 0
fi

for unit in ${units[@]+"${units[@]}"}; do
  systemctl disable --now --quiet "$unit" || true
  rm -f -- "${UNIT_DIR:?}/$unit"
done
systemctl daemon-reload
for unit in ${units[@]+"${units[@]}"}; do systemctl reset-failed "$unit" 2>/dev/null || true; done
[ "$env_ours" -eq 0 ] || rm -f -- "$ENV_FILE"
if [ "$user_ours" -eq 1 ]; then
  pkill -u "$SERVICE_USER" || true
  sleep 1
fi
rm -rf --one-file-system -- "${ROOT:?}"
if [ "$user_ours" -eq 1 ]; then
  userdel "$SERVICE_USER"
  if getent group "$SERVICE_USER" >/dev/null; then groupdel "$SERVICE_USER"; fi
fi
echo "remote-uninstall: done, Receipts is gone from this server"
