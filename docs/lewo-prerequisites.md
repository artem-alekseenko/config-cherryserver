# Lewo unresolved owner prerequisites

Application release gates are still closed. DNS and certificate presentation
are already in place: `A` records for `lewo.app`, `www.lewo.app`, and
`test.lewo.app` point at `88.216.211.2`. The `lewo.app` lineage covers
`lewo.app` and `www.lewo.app`; `test.lewo.app` is its own lineage. nginx
presents those certificates without proxying to an application. Formal
DNS/TLS acceptance evidence is still not recorded.

The owner must still:

1. keep the published DNS records above pointed at this VPS; do not fold
   `test.lewo.app` into the production certificate;
2. provide a pullable application digest plus passed scan and SBOM evidence;
   its migrations must create the `account_policy` schema, separate runtime and
   admin roles, and its application must consume the least-privilege runtime URL;
3. add `lewo.app` to Firebase Authentication Authorized domains for project
   `lewo-prod` (Email Link stays disabled; Google and email/password remain
   enabled). Freeze the upstream image-build contract into the immutable image
   only, never Ansible runtime or Vault:

   `VITE_FIREBASE_AUTH_DOMAIN=lewo-prod.firebaseapp.com`
   `VITE_FIREBASE_PROJECT_ID=lewo-prod`
   `VITE_FIREBASE_APP_ID=1:569797844105:web:09fdc6b7ca899c3b22ba58`
   `VITE_FIREBASE_API_KEY=<protected build environment value>`

   Do not write the API key into Git, inventory, release metadata, or Ansible
   output. Do not supply `storageBucket`, `messagingSenderId`, or
   `measurementId`; Storage, Messaging, and Analytics are outside v1.
4. select S3-compatible storage, three buckets/scopes, lifecycle/versioning, and immutable Alloy/Loki/Tempo/MC digests;
5. supply named secrets through Vault/GitHub Environment, never chat;
6. approve or replace the existing Telegram destination for Lewo alerts;
7. capture actual post-Collector metric names and fill all verified PromQL expressions;
8. browser-test Firebase CSP for email/password and Google popup/redirect; do not
   drop Google/Firebase CSP endpoints without that verification;
9. load-test the connection-rate hypothesis and all proxy bounds;
10. separately authorize check mode, review its output, then separately authorize apply;
11. run and retain DNS/TLS/firewall/health/header/forwarding/retention/alert/backup/restore/cost acceptance evidence.
