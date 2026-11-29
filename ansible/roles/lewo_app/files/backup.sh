#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

root=/srv/apps/lewo
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
work="$(mktemp -d /tmp/lewo-backup.XXXXXX)"
finish() {
  rc="$?"
  trap - EXIT
  if [ "${rc}" -ne 0 ]; then
    metric_tmp="$(mktemp /var/lib/node_exporter/textfile_collector/lewo_backup.prom.XXXXXX)"
    printf 'lewo_backup_last_failure 1\n' > "${metric_tmp}"
    chmod 0644 "${metric_tmp}"
    mv "${metric_tmp}" /var/lib/node_exporter/textfile_collector/lewo_backup.prom
  fi
  rm -f "${work}/dump" "${work}/dump.gpg" "${work}/dump.gpg.sha256" "${work}/key"
  rmdir "${work}" 2>/dev/null || true
  exit "${rc}"
}
trap finish EXIT

test -r "${LEWO_BACKUP_ENCRYPTION_KEY_FILE:?backup key file is required}"
cp "${LEWO_BACKUP_ENCRYPTION_KEY_FILE}" "${work}/key"
docker compose --env-file "${root}/secrets/runtime.env" --file "${root}/compose.yml" \
  exec -T postgres pg_dump --format=custom --no-owner --username=lewo_migrate lewo > "${work}/dump"
gpg --batch --yes --symmetric --cipher-algo AES256 --passphrase-file "${work}/key" \
  --output "${work}/dump.gpg" "${work}/dump"
sha256sum "${work}/dump.gpg" | sed 's# .*/#  #' > "${work}/dump.gpg.sha256"

docker run --rm --network host -v "${work}:/backup:ro" "${LEWO_MINIO_CLIENT_IMAGE}" \
  sh -eu -c 'case "$1" in http://*|https://*) url="$1" ;; *) url="https://$1" ;; esac; mc alias set lewo "$url" "$2" "$3" >/dev/null; mc cp /backup/dump.gpg "lewo/$4/'"${stamp}"'.dump.gpg" >/dev/null; mc cp /backup/dump.gpg.sha256 "lewo/$4/'"${stamp}"'.dump.gpg.sha256" >/dev/null; printf "{\"Rules\":[{\"ID\":\"lewo-expire\",\"Status\":\"Enabled\",\"Filter\":{\"Prefix\":\"\"},\"Expiration\":{\"Days\":%s}},{\"ID\":\"lewo-expire-markers\",\"Status\":\"Enabled\",\"Filter\":{\"Prefix\":\"\"},\"Expiration\":{\"ExpiredObjectDeleteMarker\":true}}]}" "$5" | mc ilm import "lewo/$4" >/dev/null' \
  sh "${LEWO_S3_ENDPOINT}" "${LEWO_BACKUP_S3_ACCESS_KEY}" "${LEWO_BACKUP_S3_SECRET_KEY}" \
  "${LEWO_S3_BACKUP_BUCKET}" "${LEWO_BACKUP_RETENTION_DAYS}"

jq -n --arg status success --arg timestamp "${stamp}" --arg checksum "$(cut -d' ' -f1 "${work}/dump.gpg.sha256")" \
  '{schema_version:"lewo-backup/1",status:$status,timestamp:$timestamp,encrypted:true,checksum_algorithm:"sha256",checksum:$checksum}' \
  > "${root}/backup/reports/latest.json"
metric_tmp="$(mktemp /var/lib/node_exporter/textfile_collector/lewo_backup.prom.XXXXXX)"
printf 'lewo_backup_last_success_unixtime %s\nlewo_backup_last_failure 0\n' "$(date +%s)" > "${metric_tmp}"
chmod 0644 "${metric_tmp}"
mv "${metric_tmp}" /var/lib/node_exporter/textfile_collector/lewo_backup.prom
