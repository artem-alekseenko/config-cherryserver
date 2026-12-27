# Lewo secret-name manifest

Values belong only in Ansible Vault or the GitHub `production` Environment.
This manifest intentionally contains names only.
Database passwords must be at least 16 URL-safe characters because reviewed
runtime database URLs interpolate them; the four HMAC values and backup key
must be mutually independent. Object-store access/secret keys must also use the
documented environment-safe alphabet and each scope must have a distinct access
key.

- `vault_lewo_postgres_migration_password`
- `vault_lewo_account_policy_password` (application runtime only, never the admin role)
- `vault_lewo_identity_access_password`
- `vault_lewo_language_profile_password`
- `vault_lewo_onboarding_password`
- `vault_lewo_catalogue_publisher_password`
- `vault_lewo_knowledge_password` (application, dictionary lookup)
- `vault_lewo_knowledge_import_password` (`knowledge-import` one-shot only)
- `vault_lewo_learning_password` (application, saved words)
- `vault_lewo_preview_password` (password of the closed preview page; the host gets only its SHA-256)
- `vault_lewo_hmac_deleted_identity` (32–64 bytes)
- `vault_lewo_hmac_operation_digest` (32–64 bytes, independent)
- `vault_lewo_hmac_event_digest` (32–64 bytes, independent)
- `vault_lewo_hmac_timing_anchor` (32–64 bytes, independent)
- `vault_lewo_registry_username` / `vault_lewo_registry_password` when private
- `vault_lewo_backup_s3_access_key` / `vault_lewo_backup_s3_secret_key`
- `vault_lewo_loki_s3_access_key` / `vault_lewo_loki_s3_secret_key`
- `vault_lewo_tempo_s3_access_key` / `vault_lewo_tempo_s3_secret_key`
- `vault_lewo_backup_encryption_key` (independent of database and S3 keys)
- existing Grafana/basic-auth secrets
- existing or separately approved alert-destination credentials

Secret tasks use `no_log: true`; files are `0600` or minimally readable `0640`.
Firebase Web Config is client-visible configuration and must be frozen into the
immutable application image by its build pipeline, never rewritten by Ansible.
`VITE_FIREBASE_*` belongs to that image-build environment, not Ansible runtime
or Vault. No Firebase service-account JSON is mounted into the application.
