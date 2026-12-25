#!/usr/bin/env bash
# Export the time of the last completed mail backup for node_exporter.
# Usage: mail-backup-metric.sh CONTAINER OUTPUT_FILE
# Stalwart logs this event after the whole backup is stored in S3. Without a new
# event the old value stays, so its age grows and the alert fires.
set -Eeuo pipefail

container="$1"
output="$2"

# Anchored to the start of the line: remote clients can influence the rest.
last="$(docker logs --since 48h "$container" 2>&1 \
  | sed -nE 's/^([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z) INFO Data store backup completed \(store\.data-store-backed-up\) .*/\1/p' \
  | tail -n 1)"
test -n "$last" || exit 0

temporary="$(mktemp "$output.XXXXXX")"
trap 'rm -f "$temporary"' EXIT
printf 'mail_backup_last_success_unixtime %s\n' "$(date -d "$last" +%s)" >"$temporary"
chmod 0644 "$temporary"
mv "$temporary" "$output"
