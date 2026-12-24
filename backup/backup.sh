#!/bin/bash
# Nightly restic backup of /opt/app_data. Run by home-backup.service, which
# supplies RESTIC_REPOSITORY and RESTIC_PASSWORD_FILE from /etc/home-backup.env.
set -euo pipefail

: "${RESTIC_REPOSITORY:?not set}" "${RESTIC_PASSWORD_FILE:?not set}"

APP_DATA=/opt/app_data
MEDIA_DISK=/media/oculus_disk
# Stopped during the snapshot so their SQLite databases are consistent.
APPS="sonarr radarr prowlarr bazarr qbittorrent jellyfin grafana"

# Without this, an unmounted disk would mean backing up onto the root disk.
if [[ $RESTIC_REPOSITORY == "$MEDIA_DISK"/* ]] && ! mountpoint -q "$MEDIA_DISK"; then
  echo "$MEDIA_DISK is not mounted, refusing to back up" >&2
  exit 1
fi

# Fail before stopping anything if the repository can't be opened.
restic cat config > /dev/null

stopped=()
start_apps() {
  if ((${#stopped[@]})); then
    docker start "${stopped[@]}"
    stopped=()
  fi
}
trap start_apps EXIT

running=$(docker ps --format '{{.Names}}')
for app in $APPS; do
  if grep -qx "$app" <<< "$running"; then
    stopped+=("$app")
    docker stop "$app"
  fi
done

restic backup "$APP_DATA" --tag app_data \
  --exclude "$APP_DATA/jackett" \
  --exclude "$APP_DATA/webtop" \
  --exclude "$APP_DATA/jellyfin/library/cache" \
  --exclude "$APP_DATA/jellyfin/library/log"

start_apps

restic forget --tag app_data --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
restic check
