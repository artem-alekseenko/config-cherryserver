# Lewo unresolved owner prerequisites

No production gate is passed. The owner must still:

1. approve timing, then create `A lewo.app → 88.216.211.2` and the corresponding
   `www.lewo.app` record needed only for SAN validation and canonical redirect;
2. provide a pullable application digest plus passed scan and SBOM evidence;
   its migrations must create the `account_policy` schema, separate runtime and
   admin roles, and its application must consume the least-privilege runtime URL;
3. add `lewo.app` to Firebase Authentication Authorized domains (Email Link stays
   disabled; Google and email/password remain enabled) and supply Web Config to the image build;
4. select S3-compatible storage, three buckets/scopes, lifecycle/versioning, and immutable Alloy/Loki/Tempo/MC digests;
5. supply named secrets through Vault/GitHub Environment, never chat;
6. approve or replace the existing Telegram destination for Lewo alerts;
7. capture actual post-Collector metric names and fill all verified PromQL expressions;
8. browser-test Firebase CSP for email/password and Google popup/redirect; do not
   drop Google/Firebase CSP endpoints without that verification;
9. load-test the connection-rate hypothesis and all proxy bounds;
10. separately authorize check mode, review its output, then separately authorize apply;
11. run and retain DNS/TLS/firewall/health/header/forwarding/retention/alert/backup/restore/cost acceptance evidence.
