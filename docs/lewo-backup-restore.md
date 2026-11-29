# Lewo backup and restore

The daily systemd timer runs PostgreSQL 18.7 `pg_dump` from the pinned database
container, encrypts with independent AES-256 key material, creates an independent
SHA-256 sidecar, uploads both off-host, and configures server-side expiry no later
than the central 90-day policy. Node Exporter textfile metrics report success,
failure, and missed (>25h) execution. Target RPO is 24 hours.

The quarterly drill downloads the newest ciphertext and checksum, verifies the
checksum before decryption, starts a uniquely named PostgreSQL 18.7 container and
volume, restores with ACLs, checks migration-backed tables, the single active
catalogue, identity referential integrity, profiles, operations, and cross-schema
role isolation, writes a timed JSON report, and removes only the validated
`lewo-restore-*` target. It never attaches the production volume. Target RTO is
four hours.

Before approval, test the scripts against the selected object store and verify
bucket lifecycle, object lock/versioning, key recovery, quarterly schedule, alert
delivery, and the exact table/role checks against the released migration ledger.
No restore drill is a production restore authorization.
