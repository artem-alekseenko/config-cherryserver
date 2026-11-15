# Lewo nginx proxy bounds

These bounds describe the application proxy in `nginx-tls.conf.j2`. That proxy
is not published while `lewo_tls_enabled` is false. The live `lewo.app` and
`test.lewo.app` sites only present their certificates.

When the application proxy is published, nginx reaches the app through loopback
port `18080`. Docker translates that path to the fixed bridge gateway `172.20.0.1`,
which is also the exact `LEWO_TRUSTED_PROXY_PEER`. Acceptance must observe and
confirm this socket peer; mismatch is fail-closed, not an allowlist expansion.

`https://lewo.app` is the only application origin. The dedicated HTTPS server
for `www.lewo.app` never has a proxy location and returns `308` to
`https://lewo.app$request_uri`, preserving the complete path and query string.
Both names share only the independent `cert-name=lewo.app` certificate lineage.

| Bound | Prepared value | Rationale / required evidence |
|---|---:|---|
| public connections | 256 | finite headroom above 25 sessions; load-test before approval |
| per-client connections | 32 | permits one approved session cohort, bounds one source |
| new connections | 10/s, burst 20 | hypothesis for interactive ramp; separately load-test |
| upstream connections | 64 | finite fan-out to one replica |
| request body | exactly 64 KiB | 65,537-byte acceptance request must return 413 |
| header block | 4 × 32 KiB | accepts a 16-KiB bearer but remains finite |
| keepalive | 30s | finite idle occupancy |
| header/body | 10s / 10s | finite and above the 2s product SLO |
| proxy connect/read/send | 5s / 15s / 15s | finite and above the SLO |
| response buffers | 8 × 32 KiB | preserves a 256-KiB ScreenDocument without truncation |

Inbound `Forwarded`, `X-Forwarded-For`, and `X-Real-IP` authority is replaced.
Nginx creates one RFC 7239 element with one unquoted IPv4 `for=` or one quoted,
bracketed IPv6 `for=`, plus fixed `proto=https` and `host="lewo.app"`.

The Firebase CSP allowlist names Identity Toolkit, Secure Token, Google APIs,
the `lewo-prod` auth iframe `https://lewo-prod.firebaseapp.com`, and Accounts.
Those endpoints remain because Google and email/password stay enabled; Email
Link is disabled in Lewo v1 and is not a reason to drop them without a separate
browser verification.
`COOP: same-origin-allow-popups` preserves OAuth popups while
`frame-ancestors 'none'` and `X-Frame-Options: DENY` block clickjacking.
Browser validation of password and Google popup/redirect is mandatory before
enforcement.
