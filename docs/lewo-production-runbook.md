# Lewo production runbook

Status: deployed since 2026-11-29. Committed inventory keeps
`lewo_deployment_enabled: true` and `lewo_release_approved: false`. With these
values `site.yml` and `lewo.yml` manage the Lewo certificates and monitoring,
do not publish the certbot standalone `lewo.app` site, and leave the running
application untouched. Successful pushes to Lewo `main` use the dedicated
production workflow. Manual releases and rollbacks use the approval flags below.

## Automatic release from Lewo main

[Lewo CI](https://github.com/artem-alekseenko/lewo/actions/workflows/ci.yml)
builds, scans, and publishes the candidate. Its **Deploy lewo.app** job starts
[the infrastructure workflow](../.github/workflows/lewo-production-release.yml)
and waits for the result. That workflow checks the current Lewo `main` tip,
downloads the evidence from the successful publication job, and verifies the
SBOM checksum. It serializes releases with Ansible apply, runs the existing
playbook with check mode before apply, and verifies the running digest and
public HTTP responses. It then records the deployed pin in this repository.

Both repositories use `LEWO_RELEASE_APP_CLIENT_ID` and
`LEWO_RELEASE_APP_PRIVATE_KEY` for the private GitHub App installed on `lewo`
and `config-cherryserver`. The Lewo job requests Actions write access only to
`config-cherryserver`. The infrastructure job requests read access only to
Lewo CI and its refs. SSH and Vault secrets are in this repository's production
environment.

To pause automatic releases, disable the **Deploy lewo.app** workflow in this
repository. Use the manual release procedure below for fallback.

## Manual release safety sequence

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
7. DNS for `lewo.app` and `www.lewo.app` is published. Issuance of the independent
   `cert-name=lewo.app` lineage is enabled. Until the application release is
   approved, nginx only presents that certificate: apex answers `503` and
   `www.lewo.app` redirects to `https://lewo.app`. `test.lewo.app` is a separate
   lineage and standalone site for the test environment; it is not a name on
   the production certificate.
8. Enable application TLS only after those certificate files exist. The role
   checks this before rendering a TLS server and publishes the proxy only after
   direct `/live` and `/ready` succeed.
9. Apply only after another explicit approval, with both deployment and release
   switches true. With committed defaults, ordinary `site.yml` does not publish
   the application. Explicitly overriding both flags also enables the guarded
   application path there; use `lewo-release.yml` for an intentional release.

Before the first application release, configure monitoring while deployment
remains disabled so its external Docker network exists. The application role
checks this dependency before writing its files. All runtime images, including
the MinIO backup client, require immutable digests. Ordinary configuration
updates are documented in [manual apply](manual-apply.md).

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

## Restore from backup

Restoring the production database from an encrypted backup is a separate owner
decision. Follow [lewo-production-restore.md](lewo-production-restore.md).
