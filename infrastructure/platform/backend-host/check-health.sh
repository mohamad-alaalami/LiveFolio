#!/bin/bash
# Called every minute by livefolio-backend-health.timer.
# Restarts the backend service after three failed GET /health checks in a row.
# It does nothing while the service is stopped, still starting (first 3 minutes),
# or waiting for its first image.
set -u

# shellcheck source=/dev/null
source /etc/livefolio/host.conf

STATE=/run/livefolio-backend-health.failures
SERVICE=livefolio-backend.service

systemctl is-active --quiet "$SERVICE" || { rm -f "$STATE"; exit 0; }

started=$(systemctl show "$SERVICE" --property=ActiveEnterTimestamp --value)
if [ -n "$started" ] && [ $(( $(date +%s) - $(date -d "$started" +%s) )) -lt 180 ]; then
  exit 0
fi

if curl --fail --silent --show-error --max-time 5 "http://127.0.0.1:$CONTAINER_PORT/health" | grep -q '"status":"ok"'; then
  rm -f "$STATE"
  exit 0
fi

failures=$(( $(cat "$STATE" 2>/dev/null || echo 0) + 1 ))
echo "$failures" >"$STATE"
echo "livefolio-backend-health: /health failed ($failures of 3)" >&2
if [ "$failures" -ge 3 ]; then
  rm -f "$STATE"
  echo "livefolio-backend-health: restarting $SERVICE" >&2
  systemctl restart "$SERVICE"
fi
