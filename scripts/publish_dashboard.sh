#!/bin/bash
# Publish the regenerated dashboard to GitHub Pages (main branch root).
# Runs as ExecStartPost of tailscout-patrol.service; failures never fail patrol.
set -u
cd /home/hatch/workspace/longtail-agent || exit 0
git add dashboard/index.html 2>/dev/null
if git diff --cached --quiet; then
  echo "publish_dashboard: no dashboard change"
  exit 0
fi
git -c user.name=badidoyo -c user.email=badidoyoclipper@gmail.com \
  commit -q -m "dashboard: patrol refresh $(date -u +%Y-%m-%dT%H:%MZ)" || exit 0
git push -q && echo "publish_dashboard: pushed" || echo "publish_dashboard: push failed (will retry next patrol)"
