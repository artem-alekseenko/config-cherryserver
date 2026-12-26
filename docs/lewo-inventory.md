# Lewo inventory variable reference

`lewo_deployment_enabled` and `lewo_release_approved` are independent fail-closed
release switches and both default to false. `lewo_tls_enabled` is a third switch
which publishes the application proxy only after the `lewo.app` certificate
files exist. Leaving the release switches false does not remove the standalone
certificate sites.

| Variable group | Contract |
|---|---|
| identity | canonical origin `https://lewo.app`, redirect-only `www.lewo.app`, separate test name `test.lewo.app`, Firebase Authorized domain `lewo.app`, Google and email/password enabled, Email Link disabled, Firebase project `lewo-prod` |
| certificates | `last.international` also covers `www` and Grafana; `lewo.app` covers `lewo.app` and `www.lewo.app`; `test.lewo.app` is a separate lineage. Standalone nginx presents the Lewo certificates: apex and `test.lewo.app` answer `503`, `www.lewo.app` redirects to `https://lewo.app` |
| release | one replica; immutable app image; guided-only; experiment `draft` |
| catalogue | version `2`, digest `247776e6fa7d11466b9657c7a2db66b0b9c57e394233ae6f12400b4dfbb92757`, exactly 5 variants including `ru` and `sr-Latn` |
| database | PostgreSQL 19.0, separate least-privilege `account_policy`, identity, profile and onboarding runtime URLs, publisher and migration credentials, max pool 25 |
| topology | `/srv/apps/lewo`, loopback `18080`, network `172.20.0.0/24`, gateway/trusted peer `172.20.0.1` |
| lifecycle | logs 60d, traces 14d, analytics 90d, audit 365d, active deletion 30d, backups ≤90d, non-rebinding 180d, prior contract 180d, ScreenDocument cache 24h, operation 7d |
| recovery | daily backup, RPO ≤24h, quarterly isolated drill, RTO ≤4h |
| release evidence | `lewo_image_scan_status=passed`, a 64-hex SBOM SHA-256, reviewed migration compatibility |

Ansible does not own or transport account-access mode, beta cutoff, entitlement,
or consent policy. Those values live in the migrated `account_policy` schema and
are changed only through the audited `account_policy_admin` interface. The
application container receives only the separate `lewo_account_policy_login`
runtime connection and never receives admin-role credentials.

The S3 endpoint, region, and three distinct bucket names are non-secret inventory.
Use separate scoped credentials where the object store supports them; if one
credential cannot be restricted independently for backup, Loki, and Tempo, the
owner must provide three credential pairs before approval and split the runtime
environment accordingly.

The four `monitoring_lewo_verified_expressions` are full PromQL expressions,
not guessed metric names. Populate them from actual Collector output and ensure
the synchronization rule means five consecutive failures and the fallback rule
means >5% with at least 20 attempts in 24 hours.
