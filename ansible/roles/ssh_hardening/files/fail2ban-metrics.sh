#!/usr/bin/env bash
# Export Fail2ban counters of every jail for node_exporter.
# Usage: fail2ban-metrics.sh OUTPUT_FILE
# fail2ban_up is 0 when the server does not answer or no jail can be read.
# Addresses are not exported: each one would create a new Prometheus series.
set -Eeuo pipefail

output="$1"

client() {
  LC_ALL=C timeout 10 fail2ban-client "$@" 2>/dev/null
}

up=0
samples=""
jails="$(client status | sed -nE 's/.*Jail list:[[:space:]]*//p' | tr ',' ' ')" || jails=""
for jail in $jails; do
  status="$(client status "$jail")" || continue
  values="$(awk -F ':[[:space:]]*' -v jail="$jail" '
    /Currently failed:/ { name = "fail2ban_failing_addresses" }
    /Total failed:/     { name = "fail2ban_failures_total" }
    /Currently banned:/ { name = "fail2ban_banned_addresses" }
    /Total banned:/     { name = "fail2ban_bans_total" }
    name != "" && $2 ~ /^[0-9]+$/ { printf "%s{jail=\"%s\"} %s\n", name, jail, $2; count++ }
    { name = "" }
    END { exit count != 4 }
  ' <<<"$status")" || continue
  samples+="$values"$'\n'
  up=1
done

temporary="$(mktemp "$output.XXXXXX")"
trap 'rm -f "$temporary"' EXIT
{
  printf '# TYPE fail2ban_up gauge\nfail2ban_up %s\n' "$up"
  # Samples of one metric must stay together when there are several jails.
  for metric in failing_addresses:gauge failures_total:counter banned_addresses:gauge bans_total:counter; do
    name="fail2ban_${metric%%:*}"
    if [[ "$samples" == *"$name{"* ]]; then
      printf '# TYPE %s %s\n' "$name" "${metric##*:}"
      grep -F "$name{" <<<"$samples"
    fi
  done
} >"$temporary"
chmod 0644 "$temporary"
mv "$temporary" "$output"
