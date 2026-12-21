#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

root=/srv/apps/lewo
started="$(date +%s)"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
work="$(mktemp -d /tmp/lewo-restore.XXXXXX)"
container="lewo-restore-${stamp,,}"
volume="lewo-restore-${stamp,,}"
report="${root}/restore/reports/${stamp}.json"
cleanup() {
  rc="$?"
  trap - EXIT
  if [ "${rc}" -ne 0 ]; then
    metric_tmp="$(mktemp /var/lib/node_exporter/textfile_collector/lewo_restore.prom.XXXXXX)"
    printf 'lewo_restore_drill_last_failure 1\n' > "${metric_tmp}"
    chmod 0644 "${metric_tmp}"
    mv "${metric_tmp}" /var/lib/node_exporter/textfile_collector/lewo_restore.prom
  fi
  case "${container}" in lewo-restore-*) docker rm -f "${container}" >/dev/null 2>&1 || true ;; esac
  case "${volume}" in lewo-restore-*) docker volume rm "${volume}" >/dev/null 2>&1 || true ;; esac
  rm -f "${work}/backup.gpg" "${work}/backup.gpg.sha256" "${work}/object.json" "${work}/dump" "${work}/key"
  rmdir "${work}" 2>/dev/null || true
  exit "${rc}"
}
trap cleanup EXIT

test -r "${LEWO_BACKUP_ENCRYPTION_KEY_FILE:?restore key file is required}"
cp "${LEWO_BACKUP_ENCRYPTION_KEY_FILE}" "${work}/key"
docker run --rm --network host -v "${work}:/restore" "${LEWO_MINIO_CLIENT_IMAGE}" \
  sh -eu -c 'case "$1" in http://*|https://*) url="$1" ;; *) url="https://$1" ;; esac; mc alias set lewo "$url" "$2" "$3" >/dev/null; latest="$(mc find "lewo/$4" --name "*.dump.gpg" --json | jq -r .key | sed "s|^lewo/$4/||" | sort | tail -1)"; test -n "$latest"; mc stat --no-list --json "lewo/$4/$latest" > /restore/object.json; mc cp "lewo/$4/$latest" /restore/backup.gpg >/dev/null; mc cp "lewo/$4/${latest}.sha256" /restore/backup.gpg.sha256 >/dev/null' \
  sh "${LEWO_S3_ENDPOINT}" "${LEWO_BACKUP_S3_ACCESS_KEY}" "${LEWO_BACKUP_S3_SECRET_KEY}" "${LEWO_S3_BACKUP_BUCKET}"

# mc stat may also emit the sibling .sha256 object; the oldest record is the dump.
backup_taken_at="$(jq -rs '[.[] | .lastModified // .lastModifiedTime // empty] | min // empty' "${work}/object.json")"
test -n "${backup_taken_at}"
backup_epoch="$(date -u -d "${backup_taken_at}" +%s)"
backup_age_seconds="$(( $(date +%s) - backup_epoch ))"
test "${backup_age_seconds}" -le "$((LEWO_BACKUP_RPO_HOURS * 3600))"
test "$(cut -d' ' -f1 "${work}/backup.gpg.sha256")" = "$(sha256sum "${work}/backup.gpg" | cut -d' ' -f1)"
gpg --batch --yes --decrypt --passphrase-file "${work}/key" --output "${work}/dump" "${work}/backup.gpg"

docker volume create "${volume}" >/dev/null
docker run --detach --name "${container}" --network "${LEWO_DOCKER_NETWORK_NAME}" \
  -e POSTGRES_USER=lewo_migrate -e POSTGRES_DB=lewo -e POSTGRES_PASSWORD="${LEWO_POSTGRES_PASSWORD}" \
  -v "${volume}:/var/lib/postgresql" "${LEWO_POSTGRES_IMAGE}" >/dev/null
for _ in $(seq 1 60); do
  docker exec "${container}" pg_isready -U lewo_migrate -d lewo >/dev/null 2>&1 && break
  sleep 2
done
# A dump holds grants but no roles. Backups taken before feature 018 have no knowledge or
# learning schema and still pass.
docker exec -e PGPASSWORD="${LEWO_POSTGRES_PASSWORD}" "${container}" psql -U lewo_migrate -d lewo -v ON_ERROR_STOP=1 -c "CREATE ROLE lewo_account_policy_migration NOLOGIN; CREATE ROLE lewo_account_policy_runtime NOLOGIN; CREATE ROLE lewo_account_policy_admin NOLOGIN; CREATE ROLE lewo_identity_access NOLOGIN; CREATE ROLE lewo_language_profile NOLOGIN; CREATE ROLE lewo_onboarding NOLOGIN; CREATE ROLE lewo_catalogue_publisher NOLOGIN; CREATE ROLE lewo_knowledge NOLOGIN; CREATE ROLE lewo_knowledge_import NOLOGIN; CREATE ROLE lewo_learning NOLOGIN;" >/dev/null
docker exec -i "${container}" pg_restore --exit-on-error --no-owner -U lewo_migrate -d lewo < "${work}/dump"

checks="$(docker exec -e PGPASSWORD="${LEWO_POSTGRES_PASSWORD}" "${container}" psql -U lewo_migrate -d lewo -Atc "SELECT (SELECT count(*) FROM language_profile.language_catalogue_versions WHERE status='active')=1 AND NOT EXISTS (SELECT 1 FROM identity_access.external_identity_mappings m LEFT JOIN identity_access.product_users u ON u.product_user_id=m.product_user_id WHERE u.product_user_id IS NULL) AND to_regnamespace('account_policy') IS NOT NULL AND to_regclass('language_profile.language_sets') IS NOT NULL AND to_regclass('language_profile.profile_operations') IS NOT NULL AND has_schema_privilege('lewo_account_policy_runtime','account_policy','USAGE') AND NOT has_schema_privilege('lewo_account_policy_runtime','account_policy','CREATE') AND NOT pg_has_role('lewo_account_policy_runtime','lewo_account_policy_admin','MEMBER') AND has_table_privilege('lewo_identity_access','identity_access.product_users','SELECT') AND has_table_privilege('lewo_language_profile','language_profile.language_profiles','SELECT') AND has_table_privilege('lewo_onboarding','onboarding.onboarding_sessions','SELECT') AND NOT has_table_privilege('lewo_identity_access','language_profile.language_profiles','SELECT') AND NOT has_table_privilege('lewo_onboarding','identity_access.product_users','SELECT') AND CASE WHEN to_regnamespace('knowledge') IS NULL AND to_regnamespace('learning') IS NULL THEN true ELSE has_table_privilege('lewo_knowledge','knowledge.lookup_records','SELECT') AND has_table_privilege('lewo_knowledge_import','knowledge.source_versions','SELECT') AND has_table_privilege('lewo_learning','learning.learning_units','SELECT') AND NOT has_table_privilege('lewo_knowledge','learning.learning_units','SELECT') AND NOT has_table_privilege('lewo_learning','knowledge.lookup_records','SELECT') END")"
test "${checks}" = t

elapsed="$(( $(date +%s) - started ))"
test "${elapsed}" -le "$((LEWO_RESTORE_RTO_HOURS * 3600))"
jq -n --arg status success --arg timestamp "${stamp}" --arg backup_taken_at "${backup_taken_at}" \
  --argjson backup_age_seconds "${backup_age_seconds}" --argjson elapsed_seconds "${elapsed}" \
  '{schema_version:"lewo-restore-drill/1",status:$status,timestamp:$timestamp,backup_taken_at:$backup_taken_at,backup_age_seconds:$backup_age_seconds,isolated:true,checksum_verified_before_decrypt:true,migration_catalogue_identity_profile_operation_owner_checks:true,elapsed_seconds:$elapsed_seconds}' > "${report}"
metric_tmp="$(mktemp /var/lib/node_exporter/textfile_collector/lewo_restore.prom.XXXXXX)"
printf 'lewo_restore_drill_last_success_unixtime %s\nlewo_restore_drill_last_failure 0\n' "$(date +%s)" > "${metric_tmp}"
chmod 0644 "${metric_tmp}"
mv "${metric_tmp}" /var/lib/node_exporter/textfile_collector/lewo_restore.prom
