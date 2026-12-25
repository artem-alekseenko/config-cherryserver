#!/usr/bin/env bash
# Download the newest mail backup and restore it into a temporary local
# container. Needs Docker, the Ansible Vault password and the read-only B2 key,
# which is asked for and never stored. Production is not touched.
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")/.."

vars=ansible/inventory/production/group_vars/web/mail.yml
vault="${MAIL_CHECK_VAULT:-ansible/inventory/production/host_vars/cherryserver_01/mail-vault.yml}"
rclone=rclone/rclone:latest@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134
name=mail-restore-check
setting() { sed -n "s/^$1: *\"\{0,1\}\([^\"]*\)\"\{0,1\}$/\1/p"; }

image="$(setting mail_image <"$vars")"
cli_version="$(setting mail_cli_version <"$vars")"
endpoint="${MAIL_CHECK_ENDPOINT:-$(setting mail_backup_s3_endpoint <"$vars")}"
bucket="$(setting mail_backup_s3_bucket <"$vars")"

read -rp 'keyID (mail-backup-read): ' RCLONE_S3_ACCESS_KEY_ID
read -rsp 'applicationKey (mail-backup-read): ' RCLONE_S3_SECRET_ACCESS_KEY
echo
export RCLONE_S3_ACCESS_KEY_ID RCLONE_S3_SECRET_ACCESS_KEY

work="$(mktemp -d)"
cleanup() {
  docker rm --force "$name" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
mkdir "$work/etc" "$work/data" "$work/restore"

uv run --locked ansible-vault view "$vault" \
  | setting vault_mail_backup_encryption_key >"$work/restore/backup.key"
test -s "$work/restore/backup.key"
echo '{"@type":"RocksDb","path":"/var/lib/stalwart/"}' >"$work/etc/config.json"

s3() {
  docker run --rm --network host --user "$(id -u):$(id -g)" \
    -e RCLONE_S3_ACCESS_KEY_ID -e RCLONE_S3_SECRET_ACCESS_KEY \
    -e RCLONE_S3_PROVIDER=Other -e RCLONE_S3_ENDPOINT="$endpoint" \
    -e RCLONE_CONFIG=/dev/null -v "$work/restore:/restore" "$rclone" "$@"
}
stalwart() {
  docker run --user "$(id -u):$(id -g)" -v "$work/etc:/etc/stalwart:ro" \
    -v "$work/data:/var/lib/stalwart" -v "$work/restore:/restore:ro" "$@"
}

latest="$(s3 lsf --dirs-only ":s3:$bucket/stalwart/" | grep '^backup-' | sort | tail -n 1)"
test -n "$latest" || { echo 'No backups found.'; exit 1; }
echo "Newest backup: ${latest%/}"
s3 copy ":s3:$bucket/stalwart/$latest" "/restore/${latest%/}"
stalwart --rm "$image" --config /etc/stalwart/config.json \
  --restore-backup /restore --backup-key-file /restore/backup.key

curl -fsSL "https://github.com/stalwartlabs/cli/releases/download/v$cli_version/stalwart-cli-x86_64-unknown-linux-musl.tar.xz" \
  -o "$work/cli.tar.xz"
echo "$(setting mail_cli_sha256 <"$vars")  $work/cli.tar.xz" | sha256sum --check --quiet
tar -xf "$work/cli.tar.xz" -C "$work" --strip-components=1 --wildcards '*/stalwart-cli'

STALWART_PASSWORD="$(openssl rand -hex 32)"
STALWART_RECOVERY_ADMIN="admin:$STALWART_PASSWORD"
export STALWART_PASSWORD STALWART_RECOVERY_ADMIN STALWART_USER=admin NO_COLOR=1
stalwart --detach --name "$name" -p 127.0.0.1::8080 \
  -e STALWART_RECOVERY_MODE=1 -e STALWART_RECOVERY_ADMIN "$image" >/dev/null
STALWART_URL="http://$(docker port "$name" 8080/tcp | head -n 1)"
export STALWART_URL
curl -fsS --retry 30 --retry-delay 1 --retry-all-errors -o /dev/null "$STALWART_URL/healthz/live" 2>/dev/null
echo 'Restored mailboxes:'
"$work/stalwart-cli" query Account
echo 'Restored DKIM keys:'
"$work/stalwart-cli" query DkimSignature
echo 'OK: the backup can be decrypted and restored.'
