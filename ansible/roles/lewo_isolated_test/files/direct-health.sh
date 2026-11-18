#!/usr/bin/env bash
# Direct loopback health. Redirects are not followed.
set -euo pipefail

check() {
  local code
  code=$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' --max-redirs 0 --connect-timeout 2 --max-time 5 \
    "http://127.0.0.1:18080$1") || return 1
  [[ "$code" == "200" ]]
}

for attempt in {1..30}; do
  if check /live && check /ready; then
    echo "direct health ok"
    exit 0
  fi
  if (( attempt < 30 )); then
    sleep 2
  fi
done
echo "direct health failed after 30 attempts" >&2
exit 1
