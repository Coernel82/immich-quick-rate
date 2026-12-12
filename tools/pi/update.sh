#!/bin/bash
# Immich Quick Rate: installs the newest GitHub release by itself (run by a systemd timer, see README "Automatic updates").
# Only releases are installed (never a branch), the old version is kept in $APP/prev for a roll-back, and a failed
# health check after the restart puts the old version back.
set -u
REPO="${REPO:-Coernel82/immich-quick-rate}"
APP="${APP:-/home/nextcloud/immich-quick-rate}"
OWNER="${OWNER:-nextcloud}"
SERVICE="${SERVICE:-immich-quick-rate.service}"
URL="${HEALTH_URL:-http://127.0.0.1:2290/login}"
log() { echo "[update] $*"; }

tag=$(curl -fsS --max-time 30 "https://api.github.com/repos/$REPO/releases/latest" | python3 -c 'import sys,json; print(json.load(sys.stdin)["tag_name"])') || { log "GitHub not reachable, skipped"; exit 0; }
case "$tag" in v[0-9]*) ;; *) log "unexpected tag '$tag', skipped"; exit 0 ;; esac
[ -f "$APP/VERSION_INSTALLED" ] && [ "$(cat "$APP/VERSION_INSTALLED")" = "$tag" ] && { log "$tag is installed already"; exit 0; }

work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
curl -fsSL --max-time 120 "https://github.com/$REPO/archive/refs/tags/$tag.tar.gz" -o "$work/r.tar.gz" || { log "download failed"; exit 0; }
mkdir "$work/x" && tar -xzf "$work/r.tar.gz" -C "$work/x" --strip-components=1 || { log "unpacking failed"; exit 0; }
[ -d "$work/x/immich_quick_rate" ] && [ -f "$work/x/server.py" ] || { log "release has an unexpected layout"; exit 0; }
python3 -m compileall -q "$work/x/immich_quick_rate" >/dev/null || { log "release does not compile"; exit 0; }
find "$work/x/immich_quick_rate" -name __pycache__ -prune -exec rm -rf {} +

rm -rf "$APP/prev" && mkdir "$APP/prev"
cp -a "$APP/immich_quick_rate" "$APP/server.py" "$APP/prev/"
rm -rf "$APP/immich_quick_rate" && cp -a "$work/x/immich_quick_rate" "$APP/immich_quick_rate"
cp "$work/x/server.py" "$APP/server.py"
chown -R "$OWNER": "$APP/immich_quick_rate" "$APP/server.py" "$APP/prev"
systemctl restart "$SERVICE"
sleep 5
if [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$URL")" = "200" ]; then
  echo "$tag" > "$APP/VERSION_INSTALLED"
  log "$tag installed"
else
  log "health check failed, back to the old version"
  rm -rf "$APP/immich_quick_rate" && cp -a "$APP/prev/immich_quick_rate" "$APP/immich_quick_rate"
  cp "$APP/prev/server.py" "$APP/server.py"
  systemctl restart "$SERVICE"
  echo "$tag" > "$APP/VERSION_FAILED"
  exit 1
fi
