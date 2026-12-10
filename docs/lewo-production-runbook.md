# Lewo production runbook

Status: deployed since 2026-11-29. Committed inventory keeps
`lewo_deployment_enabled: true` and `lewo_release_approved: false`. With these
values `site.yml` and `lewo.yml` manage the Lewo certificates and monitoring,
do not publish the certbot standalone `lewo.app` site, and leave the running
application untouched. Deployments from Lewo `main` use the dedicated production
workflow. Manual releases and rollbacks use the approval flags below.

## Automatic release from Lewo main

In v2, **Prepare production candidate** builds and scans the image. Lewo CI
verifies the published candidate against the destination revision, dispatches the
infrastructure workflow at `ref: main`, and waits for its first attempt. In v1,
Lewo CI builds and scans the image before dispatch. The v1 request has string
inputs `revision` and `source_run` and can set `protocol_version: "1"`.

Both receiver protocols use the `production` environment and the same
`config-cherryserver-ansible-apply` concurrency group as Ansible apply.
[Lewo CI](https://github.com/artem-alekseenko/lewo/actions/workflows/ci.yml) ·
[Receiver workflow](../.github/workflows/lewo-production-release.yml)

V2 requires four string inputs. This example uses placeholder IDs.

```json
{"ref":"main","inputs":{"protocol_version":"2","revision":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","source_run":"12345","source_attempt":"3"}}
```

The receiver obtains the digest, build SHA and PR provenance from
`production-candidate-<source_attempt>`. It verifies the specified workflow
attempt and its upload, archive and SBOM checksums, scan age, Git tree and policy,
and the current production build inputs. It rechecks main and the candidate
before activation. The controller's schema and result parser and the shared
fixtures were taken from the pinned producer revision.
[Lewo contract at a6473a5453fe77439e2e929b9183011eed66911a](https://github.com/artem-alekseenko/lewo/tree/a6473a5453fe77439e2e929b9183011eed66911a/specs/013-prebuilt-production-release)

### Before enabling v2

1. Merge the compatible receiver and complete an end-to-end rehearsal with
   independent data. The receiver requests read-only Actions, Contents, Pull
   requests, and Variables permissions on `lewo`. The legacy reader requests
   only Actions and Contents. The sender requests Actions write on
   `config-cherryserver`. Both repositories use `LEWO_RELEASE_APP_CLIENT_ID` and
   `LEWO_RELEASE_APP_PRIVATE_KEY` for `artem-lewo-production-release`.
2. In the App settings confirm Repository permissions for Variables and Pull
   requests are at least **Read**, then accept any pending permission update
   for the installation that includes `lewo`. Check that its installation
   token can read the named variables and associated PR metadata. The REST API
   supports installation tokens for these operations.
   [Actions variables API](https://docs.github.com/en/rest/actions/variables) ·
   [GitHub App permissions](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps)
3. On Lewo set repository Actions variables `LEWO_PROD_FIREBASE_API_KEY`,
   `LEWO_PROD_FIREBASE_APP_ID`, `LEWO_PROD_BUILDX_VERSION`, and
   `LEWO_PROD_BUILDKIT_VERSION`. Record the Buildx and BuildKit outputs
   from the actual production candidate builder. Firebase project and auth
   domain are `lewo-prod` and `lewo-prod.firebaseapp.com`, and document origin
   context is empty. Check the authenticated host can inspect and pull
   `ghcr.io/artem-alekseenko/lewo` by digest. The playbook runs Docker as root on
   `cherryserver_01` and uses the existing `vault_lewo_registry_username` /
   `vault_lewo_registry_password` GHCR account, or the existing root Docker
   credential store if those variables are absent. The account needs package
   read access. The GitHub App's Actions access does not grant package access.
4. After integrating Lewo's feature branch into main and checking both sides,
   the owner switches Lewo `LEWO_PRODUCTION_RELEASE_PROTOCOL` from empty or
   `v1` to `v2`. Leave the first full release and protocol switch to the
   separately approved rollout. Reverting the variable to `v1` applies to
   future pushes. Use the manual release procedure for a v1 release of an
   existing revision. Disable the receiver workflow if all automatic releases
   need to pause.

### Normal release, recovery and retry

For a same-repository PR, run the candidate readiness workflow for its current
head. Lewo CI can send that candidate after merge while its 24-hour scan is
current and the resulting main tree, release policy and build inputs match.
A direct push without a candidate or a candidate whose policy fingerprint
differs from the merged revision produces `missing-candidate` before dispatch.

To prepare the exact current revision for a release or warm up its build cache,
run **Prepare production candidate** on `main` with both PR inputs empty.

```sh
gh workflow run production-candidate.yml --repo artem-alekseenko/lewo --ref main
```

For a cache warm-up, verify the **Publish the exact-main production build cache**
job in that run.
[Lewo cache warm-up guide](https://github.com/artem-alekseenko/lewo/blob/main/deploy/ansible/production-image-release.md#входы-сборки-и-артефакты)

For an approved rollout, wait for the candidate to succeed, then run Lewo CI
on `main` with the exact main SHA, candidate run ID and candidate attempt.

```sh
gh workflow run ci.yml --repo artem-alekseenko/lewo --ref main \
  -f revision="$revision" -f source_run="$candidate_run" -f source_attempt="$candidate_attempt"
```

Use the same Lewo CI command for an exact-main candidate when retrying a failed
promotion. For a PR candidate, rerun the sender's main-push promotion where it
can still resolve that PR and current attempt, or prepare an exact-main recovery
candidate and use the command above. A new promotion creates a new receiver run
ID. A GitHub rerun of the v2 receiver is rejected and leaves first-attempt
evidence available. Prepare a fresh candidate if the scan expired or the build
configuration changed.

### Routes, recovery and timing

The first v2 release, configuration drift, and cumulative changes outside the
reviewed web and HTTP application paths take the full playbook. The full path
retains check mode, the Compose migration and bootstrap dependency graph,
nginx and monitoring. The short path requires the running image, completed
one-shots, healthy PostgreSQL, a matching recorded topology, and unchanged
external inputs. It verifies the image, takes an encrypted backup, updates
`LEWO_APP_IMAGE`, and recreates only `app`. Both paths confirm direct and
public health and running image identity. An already running candidate still
needs verification. A matching host checkpoint lets a retry finish the
inventory write without a second switch.

For a failed run, start with the receiver summary and the immutable
`production-release-result-1/release-result.json`. Check the route reason,
the candidate attempt and scan window, then host release and backup reports
under `/srv/apps/lewo/release` and `/srv/apps/lewo/backup/reports`. Compare
`current.json`, `previous.json`, `confirmed-v2.json`, any `pending-v2.json`,
and the running container ID and image. A verified compatible rollback emits
`rollback` and the release still fails. For a potentially incompatible
migration, check the write-pause and follow the database recovery decision in
the [rollback runbook](lewo-rollback.md).

After a confirmed release the Lewo owner maintains
`LEWO_CONFIRMED_PRODUCTION` as JSON with `revision` and
`public_input_sha256` from the actual confirmed server release. After rollback
the owner revalidates and restores the pair for the running revision or clears
the variable if the pair or server state is uncertain. The receiver does not need
write access to Lewo.

The first-attempt result records actual UTC stage times and preserves the job's
success or failure. GitHub concurrency occurs before the runner, so the lock
timestamps are null. Lewo reports the server queue and the duration from the
main ref update to the later of public readiness and digest verification. If
repository activity is unavailable, Lewo labels its workflow creation time as
an approximation. Review every ordinary app-only result over 300 seconds,
including successful releases. The budget does not interrupt operations. After
rollout capture the first three ordinary production releases, including web and
backend, and retain their timing output and any budget overruns.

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
