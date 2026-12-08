#!/bin/bash
# Install/refresh the tailscout-bot systemd service.
# Needed after a VM replacement: /etc is wiped, this workspace copy survives.
# The bot resolves its token from the Secure Vault connection at startup
# (surrogate via authd socket), so no token ever lives in this unit or on disk.
# Safe to re-run: stops any manual (non-systemd) bot process first so only
# one poller ever holds @sibondet_bot, then starts the supervised service.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cp "$DIR/tailscout-bot.service" /etc/systemd/system/tailscout-bot.service
cp "$DIR/tailscout-patrol.service" /etc/systemd/system/tailscout-patrol.service
cp "$DIR/tailscout-patrol.timer" /etc/systemd/system/tailscout-patrol.timer
systemctl daemon-reload
systemctl enable tailscout-bot.service
systemctl enable --now tailscout-patrol.timer
# Stop a manually-started bot (same command line, not under systemd) to avoid
# a second poller fighting for updates (Telegram 409).
pkill -f '^python3 -u tailscout_bot.py$' || true
sleep 1
systemctl restart tailscout-bot.service
sleep 3
systemctl --no-pager --full status tailscout-bot.service | head -15
