#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

require_root
require_dir "$APP_DIR"
require_file "$APP_DIR/deploy/bin/hermes-confirm-stop"

SYSTEMD_DIR="$APP_DIR/deploy/systemd"
require_dir "$SYSTEMD_DIR"

SERVICES=(
  btc-auto.service
  hermes-log-monitor.service
  hermes-orchestrator.service
  hermes.service
  live-trading.service
  polimarket-agent.service
)

info "installing Hermes confirmation helper"
install -o root -g root -m 0755 "$APP_DIR/deploy/bin/hermes-confirm-stop" /usr/local/sbin/hermes-confirm-stop

if [ -f "$SYSTEMD_DIR/polimarket-bet.conf" ]; then
  info "installing tmpfiles config"
  install -o root -g root -m 0644 "$SYSTEMD_DIR/polimarket-bet.conf" /etc/tmpfiles.d/polimarket-bet.conf
  systemd-tmpfiles --create /etc/tmpfiles.d/polimarket-bet.conf
fi

info "installing sudoers policy for Hermes bot control"
SUDOERS_TMP="$(mktemp)"
cat >"$SUDOERS_TMP" <<EOF
Cmnd_Alias POLIMARKET_SYSTEMCTL = \\
    /bin/systemctl start btc-auto.service, \\
    /bin/systemctl stop btc-auto.service, \\
    /bin/systemctl restart btc-auto.service, \\
    /bin/systemctl start live-trading.service, \\
    /bin/systemctl stop live-trading.service, \\
    /bin/systemctl restart live-trading.service, \\
    /bin/systemctl start polimarket-agent.service, \\
    /bin/systemctl stop polimarket-agent.service, \\
    /bin/systemctl restart polimarket-agent.service, \\
    /bin/systemctl start hermes-orchestrator.service, \\
    /bin/systemctl stop hermes-orchestrator.service, \\
    /bin/systemctl restart hermes-orchestrator.service

Cmnd_Alias POLIMARKET_STATUS = \\
    /bin/systemctl status btc-auto.service, \\
    /bin/systemctl status live-trading.service, \\
    /bin/systemctl status polimarket-agent.service, \\
    /bin/systemctl status hermes-orchestrator.service

Cmnd_Alias POLIMARKET_JOURNAL = \\
    /bin/journalctl -u btc-auto.service *, \\
    /bin/journalctl -u live-trading.service *, \\
    /bin/journalctl -u polimarket-agent.service *, \\
    /bin/journalctl -u hermes-orchestrator.service *

Cmnd_Alias POLIMARKET_CONFIRM = \\
    /usr/local/sbin/hermes-confirm-stop *

hermes ALL=(root) NOPASSWD: POLIMARKET_SYSTEMCTL, POLIMARKET_STATUS, POLIMARKET_JOURNAL, POLIMARKET_CONFIRM
polimarket ALL=(root) NOPASSWD: /bin/systemctl restart live-trading.service, /bin/systemctl restart btc-auto.service, /bin/systemctl restart polimarket-agent.service
EOF
visudo -cf "$SUDOERS_TMP"
install -o root -g root -m 0440 "$SUDOERS_TMP" /etc/sudoers.d/hermes-botctl
rm -f "$SUDOERS_TMP"

info "installing systemd units"
for service in "${SERVICES[@]}"; do
  require_file "$SYSTEMD_DIR/$service"
  install -o root -g root -m 0644 "$SYSTEMD_DIR/$service" "/etc/systemd/system/$service"
done

systemctl daemon-reload
systemd-analyze verify "${SERVICES[@]/#//etc/systemd/system/}" || warn "systemd verify reported warnings"

info "enabling services"
systemctl enable hermes.service hermes-log-monitor.service polimarket-agent.service live-trading.service
systemctl enable btc-auto.service hermes-orchestrator.service || warn "optional services enabled with warnings"

info "service install complete"
