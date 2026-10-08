# Lewo production runbook

Status: preparation only; every production gate is closed. The committed value
`lewo_deployment_enabled: false` makes the Lewo role non-mutating.

## Safety sequence

1. Review the diff and all unresolved prerequisites in `lewo-prerequisites.md`.
2. Obtain separate approval for check mode. Do not combine this with apply approval.
3. Supply Vault/GitHub Environment values by the names in `lewo-secrets.md`; never
   put values in Git, chat, rendered Compose output, or build arguments.
4. Replace every image placeholder with a pullable `name@sha256:<64 lowercase hex>`,
   attach the scan and SBOM hashes, and observe the actual Collector metric names.
5. Verify that the image migrations create the `account_policy` schema and its
   separated runtime/admin roles. Ansible supplies the app only the runtime URL;
   access and beta policy are changed through audited `account_policy_admin`, not
   inventory, Compose variables, or release metadata.
6. Add `lewo.app` to Firebase Authorized domains for project `lewo-prod`. Google
   and email/password remain enabled; Email Link is disabled. Browser-test the CSP
   in report-only mode for password, Google popup, and redirect flows, including
   the auth frame `https://lewo-prod.firebaseapp.com`. Do not drop Firebase/Google
   CSP endpoints without that verification. VITE_FIREBASE_* belongs to the image
   build, not Ansible runtime.
7. After DNS is separately approved, enable only the HTTP ACME bootstrap. Issue
   the independent `cert-name=lewo.app` lineage with SANs `lewo.app` and
   `www.lewo.app` in a separately approved action.
8. Enable TLS only after those files exist. The role checks this before rendering
   a TLS server and publishes it only after direct `/live` and `/ready` succeed.
9. Apply only after another explicit approval, with both deployment and release
   switches true. Ordinary `site.yml` cannot promote an application digest.

The release order is PostgreSQL health → explicit migrations → LOGIN roles →
catalogue import → catalogue/experiment assertions → app. It records previous
release metadata, takes a pre-release backup for upgrades, pulls exact digests,
checks direct health, and only then publishes the TLS candidate. It never runs
`docker compose down -v` and never deletes the production volume.

Future authorized check command (do not run as part of preparation):

```sh
ansible-playbook ansible/playbooks/lewo-release.yml --check --diff \
  --limit cherryserver_01 \
  -e lewo_deployment_enabled=true -e lewo_release_approved=true
```

Future authorized apply command (requires a different approval):

```sh
ansible-playbook ansible/playbooks/lewo-release.yml \
  --limit cherryserver_01 \
  -e lewo_deployment_enabled=true -e lewo_release_approved=true
```

After apply, collect the acceptance evidence listed in the handoff; do not mark
DNS, TLS, firewall, header-size, forwarding, health, retention, alert, backup,
restore, or cost gates passed before that evidence exists.
