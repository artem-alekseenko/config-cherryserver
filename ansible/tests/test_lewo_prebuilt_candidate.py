"""Exercise the producer/receiver contract and the guarded release decisions."""

from dataclasses import asdict, replace
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/lewo_release"))
import evidence
import release
from candidate_manifest import CandidateManifest, public_input_fingerprint
from report_production_release import server_timing


FIXTURES = Path(__file__).parent / "fixtures/lewo-v2"
MANIFEST = CandidateManifest.from_json((FIXTURES / "manifest.json").read_bytes())
SBOM = (FIXTURES / "application-image.cdx.json").read_bytes()
NOW_TEXT = "2026-12-05T08:00:00Z"
NOW = datetime.fromisoformat(NOW_TEXT)
REVISION = "a" * 40
BINDING = {
    "revision": REVISION, "source_run": MANIFEST.run_id, "source_attempt": MANIFEST.run_attempt,
    "run_id": 89012, "run_attempt": 1,
}
DIGEST = "sha256:" + "8" * 64  # from the producer's independent manifest fixture
IMAGE = "ghcr.io/artem-alekseenko/lewo@" + DIGEST


def json_file(name):
    return json.loads((FIXTURES / name).read_bytes())


def fixture_fingerprint(override=None):
    data = json_file("public-inputs.json")
    return public_input_fingerprint(
        data["build_args"] | (override or {}), buildx_version=data["buildx_version"],
        buildkit_version=data["buildkit_version"],
    )


class ManifestTests(unittest.TestCase):
    def test_producer_fixture_and_rejections(self):
        expected = fixture_fingerprint()
        MANIFEST.verify(now=NOW, public_input_sha256=expected, sbom=SBOM)
        rejects = json_file("rejections.json")
        for key, value in rejects["malformed_hashes"].items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                CandidateManifest.from_json(json.dumps(asdict(MANIFEST) | {key: value}))
        for clock, checksum, data in (
            (datetime.fromisoformat(rejects["expired_at"]), expected, SBOM),
            (datetime(2026, 12, 3, tzinfo=timezone.utc), expected, SBOM),
            (NOW, fixture_fingerprint(rejects["changed_build_args"]), SBOM),
            (NOW, expected, SBOM + b" "),
        ):
            with self.subTest(clock=clock, checksum=checksum), self.assertRaises(ValueError):
                MANIFEST.verify(now=clock, public_input_sha256=checksum, sbom=data)
        with self.assertRaises(ValueError):
            replace(MANIFEST, expires_at="2026-12-05T10:00:00Z")

    def test_independent_actions_variables(self):
        public = json_file("public-inputs.json")
        values = {
            "LEWO_PROD_FIREBASE_API_KEY": public["build_args"]["VITE_FIREBASE_API_KEY"],
            "LEWO_PROD_FIREBASE_APP_ID": public["build_args"]["VITE_FIREBASE_APP_ID"],
            "LEWO_PROD_BUILDX_VERSION": public["buildx_version"],
            "LEWO_PROD_BUILDKIT_VERSION": public["buildkit_version"],
        }

        def variable(endpoint):
            name = endpoint.rsplit("/", 1)[1]
            return {"name": name, "value": values[name]}

        with patch.object(evidence, "_github_api", side_effect=variable):
            self.assertEqual(evidence.configured_fingerprint(), MANIFEST.public_input_sha256)
            values["LEWO_PROD_BUILDX_VERSION"] = "v0.31"
            self.assertNotEqual(evidence.configured_fingerprint(), MANIFEST.public_input_sha256)

    def test_run_binding_and_rerun(self):
        repo = {"full_name": MANIFEST.repository, "id": 123}
        run = {
            "id": MANIFEST.run_id, "run_attempt": MANIFEST.run_attempt, "status": "completed", "conclusion": "success",
            "event": "workflow_dispatch", "head_branch": "main", "repository": repo, "head_repository": repo,
            "head_sha": MANIFEST.workflow_sha, "path": ".github/workflows/production-candidate.yml@main",
        }
        for tamper in ({}, {"head_repository": {"full_name": "elsewhere/lewo"}}, {"run_attempt": 3},
                       {"path": ".github/workflows/ci.yml"}, {"event": "pull_request"}, {"conclusion": "failure"}):
            with self.subTest(tamper=tamper), patch.object(evidence, "_github_api", return_value=run | tamper):
                args = ("actions/runs/123", MANIFEST.run_id, MANIFEST.run_attempt)
                if tamper:
                    with self.assertRaises(ValueError):
                        evidence._successful_run(*args)
                else:
                    self.assertEqual(evidence._successful_run(*args), run)

    def test_jobs_and_upload_must_belong_to_attempt(self):
        run = {"id": MANIFEST.run_id, "run_attempt": MANIFEST.run_attempt, "head_sha": MANIFEST.workflow_sha}
        upload = {"name": "Upload promotable candidate evidence", "status": "completed", "conclusion": "success"}
        jobs = [
            {"name": name, "status": "completed", "conclusion": "success", "run_id": run["id"],
             "head_sha": run["head_sha"], "steps": [upload]}
            for name in evidence.REQUIRED_JOBS
        ]
        with patch.object(evidence, "_items", return_value=jobs) as api:
            endpoint = "actions/runs/123/attempts/2"
            self.assertIs(evidence._verify_jobs(endpoint, run), upload)
            api.assert_called_once_with(endpoint + "/jobs", "jobs")
            upload["conclusion"] = "skipped"
            with self.assertRaises(ValueError):
                evidence._verify_jobs(endpoint, run)

    def test_archive_checksum_upload_window_and_repository(self):
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("manifest.json", (FIXTURES / "manifest.json").read_bytes())
            archive.writestr("application-image.cdx.json", SBOM)
        data = buffer.getvalue()
        run = {"id": MANIFEST.run_id, "run_attempt": MANIFEST.run_attempt, "head_sha": MANIFEST.workflow_sha,
               "repository": {"id": 123}, "head_repository": {"id": 123}}
        upload = {"started_at": "2026-12-05T07:59:59Z", "completed_at": NOW_TEXT}
        binding = {"id": run["id"], "head_sha": run["head_sha"], "head_branch": "main",
                   "repository_id": 123, "head_repository_id": 123}
        artifact = {"id": 200, "name": "production-candidate-2", "expired": False, "size_in_bytes": len(data),
                    "workflow_run": binding, "created_at": NOW_TEXT, "digest": f"sha256:{sha256(data).hexdigest()}"}
        for tamper in ({}, {"name": "production-candidate-1"}, {"created_at": "2026-12-05T07:59:00Z"},
                       {"digest": DIGEST}, {"workflow_run": binding | {"head_repository_id": 999}}):
            with self.subTest(tamper=tamper), patch.object(evidence, "_items", return_value=[artifact | tamper]), \
                    patch.object(evidence, "_github_bytes", return_value=data):
                args = ("actions/runs/123", run, upload)
                if tamper:
                    with self.assertRaises(ValueError):
                        evidence._evidence(*args)
                else:
                    self.assertEqual(evidence._evidence(*args), (MANIFEST, SBOM))

    def test_git_tree_parents_and_exact_main(self):
        manifest = replace(MANIFEST, base_sha=MANIFEST.workflow_sha)
        parents = [manifest.base_sha.encode(), manifest.head_sha.encode()]
        with patch.object(evidence, "_read_commit", return_value=(manifest.build_tree, [])) as current, \
                patch.object(evidence, "_fetch_commit", return_value=(manifest.build_tree, parents)) as fetch, \
                patch.object(evidence, "git"), patch.object(evidence, "policy_fingerprint", return_value=manifest.policy_sha256) as policy:
            evidence._verify_git(Path("."), manifest, REVISION, manifest.pr_number, manifest.head_sha)
            fetch.return_value = (manifest.build_tree, parents[::-1])
            with self.assertRaises(ValueError):
                evidence._verify_git(Path("."), manifest, REVISION, manifest.pr_number, manifest.head_sha)
            exact = replace(manifest, pr_number=None, head_sha=None, base_sha=None, build_sha=REVISION)
            evidence._verify_git(Path("."), exact, REVISION, None, None)
            policy.return_value = "0" * 64
            with self.assertRaises(ValueError):
                evidence._verify_git(Path("."), exact, REVISION, None, None)
            current.return_value = ("0" * 40, [])
            with self.assertRaises(ValueError):
                evidence._verify_git(Path("."), exact, REVISION, None, None)

    def test_policy_fingerprint_ignores_lewo_tests_and_fixtures_only(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)

            def commit(path, text):
                file = repo / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text)
                subprocess.run(["git", "-C", str(repo), "add", path], check=True)
                subprocess.run(["git", "-C", str(repo), "-c", "user.name=fixture", "-c",
                                "user.email=fixture@example.invalid", "-c", "commit.gpgSign=false",
                                "commit", "--quiet", "-m", path], check=True)
                return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

            base = commit("deploy/scripts/release.py", "policy\n")
            for path in ("deploy/scripts/test_release.py", "deploy/scripts/fixtures/sample.json",
                         "deploy/scripts/image_archive_test_fixtures.py"):
                with self.subTest(path=path):
                    self.assertEqual(evidence.policy_fingerprint(repo, commit(path, path)),
                                     evidence.policy_fingerprint(repo, base))
            for path in ("deploy/scripts/release.py", "deploy/scripts/lib/helper.py",
                         ".github/workflows/production-candidate.yml"):
                with self.subTest(path=path):
                    before = evidence.policy_fingerprint(repo, "HEAD")
                    self.assertNotEqual(evidence.policy_fingerprint(repo, commit(path, path + " changed")), before)

    def test_registry_and_pulled_image_identity(self):
        spec = spec_from_file_location("lewo_host_state", ROOT / "ansible/roles/lewo_app/files/release-state.py")
        host = module_from_spec(spec)
        spec.loader.exec_module(host)
        descriptor = {"digest": DIGEST, "platform": {"os": "linux", "architecture": "amd64"}}
        manifest = {"Descriptor": descriptor, "OCIManifest": {"config": {"digest": MANIFEST.local_config_id}}}
        with patch.object(host, "docker", return_value=json.dumps(manifest)) as docker:
            host.registry(IMAGE, MANIFEST.local_config_id)
            docker.return_value = json.dumps(manifest | {"Descriptor": descriptor | {"digest": "sha256:" + "0" * 64}})
            with self.assertRaises(ValueError):
                host.registry(IMAGE, MANIFEST.local_config_id)
        config = {"User": "65532:65532", "Labels": {"org.opencontainers.image.revision": MANIFEST.build_sha}}
        loaded = {"RepoDigests": [IMAGE], "Id": MANIFEST.local_config_id, "Os": "linux",
                  "Architecture": "amd64", "Config": config}
        with patch.object(host, "docker") as docker:
            for image_id in (MANIFEST.local_config_id, DIGEST):
                with self.subTest(image_id=image_id):
                    docker.return_value = json.dumps([loaded | {"Id": image_id}])
                    host.image(IMAGE, MANIFEST.local_config_id, MANIFEST.build_sha)
            for tamper in ({"Architecture": "arm64"}, {"Config": config | {"User": "65532"}},
                           {"Config": config | {"Labels": {"org.opencontainers.image.revision": REVISION}}},
                           {"Id": "sha256:" + "0" * 64}, {"RepoDigests": []}):
                with self.subTest(tamper=tamper), self.assertRaises(ValueError):
                    docker.return_value = json.dumps([loaded | tamper])
                    host.image(IMAGE, MANIFEST.local_config_id, MANIFEST.build_sha)

        running = {"Config": {"Image": IMAGE}, "State": {"Running": True}}
        with patch.object(host, "docker") as docker:
            for image_id in (MANIFEST.local_config_id, DIGEST):
                with self.subTest(container_image_id=image_id):
                    docker.return_value = json.dumps([running | {"Image": image_id}])
                    host.running("lewo-production", IMAGE, MANIFEST.local_config_id)
            docker.return_value = json.dumps([running | {"Image": "sha256:" + "0" * 64}])
            with self.assertRaises(ValueError):
                host.running("lewo-production", IMAGE, MANIFEST.local_config_id)


class ReleaseTests(unittest.TestCase):
    def test_dispatch_and_workflow_wiring(self):
        for invalid in ("", "1", "v2"):
            with self.subTest(protocol=invalid), self.assertRaises(ValueError):
                release.dispatch(invalid, REVISION, "123", "3")
        with self.assertRaises(ValueError):
            release.dispatch("2", REVISION, "123", "")
        self.assertEqual(release.dispatch("2", REVISION, "123", "3"), (REVISION, 123, 3))
        workflow = yaml.load((ROOT / ".github/workflows/lewo-production-release.yml").read_text(), Loader=yaml.BaseLoader)
        inputs = workflow["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(set(inputs), {"protocol_version", "revision", "source_run", "source_attempt"})
        self.assertTrue(all(item["type"] == "string" for item in inputs.values()))
        self.assertTrue(all(item["required"] == "true" for item in inputs.values()))
        self.assertEqual(workflow["concurrency"]["group"], "config-cherryserver-ansible-apply")
        job = workflow["jobs"]["release"]
        self.assertEqual(job["environment"], "production")
        self.assertIn("refs/heads/main", job["if"])
        steps = {step.get("name"): step for step in job["steps"]}
        self.assertNotIn("Verify and pin the legacy production candidate", steps)
        self.assertEqual(steps["Upload the immutable release result"]["with"]["name"], "production-release-result-1")
        self.assertIn("github.run_attempt == 1", steps["Upload the immutable release result"]["if"])
        for step in steps.values():
            if "run" in step:
                subprocess.run(["bash", "-n"], input=step["run"], text=True, check=True)

    def test_superseded_distinct_from_failure(self):
        with patch.object(evidence, "main_tip", return_value="b" * 40):
            with self.assertRaises(evidence.Superseded):
                evidence.require_tip(REVISION)

    def test_activation_gate_rejects_superseded_and_failed_candidates(self):
        newer = "b" * 40
        accepted_run = {"head_sha": MANIFEST.workflow_sha}
        with patch.object(evidence, "main_tip", return_value=newer), \
                patch.object(evidence, "_successful_run", return_value=accepted_run) as run, \
                patch.object(evidence, "configured_fingerprint", return_value=MANIFEST.public_input_sha256) as inputs, \
                patch.object(evidence, "datetime") as clock:
            clock.now.return_value = NOW
            with self.assertRaises(evidence.Superseded):
                evidence.require_current_candidate(REVISION, MANIFEST)
            run.assert_not_called()
            evidence.require_current_candidate(newer, MANIFEST)
            inputs.return_value = "0" * 64
            with self.assertRaises(ValueError):
                evidence.require_current_candidate(newer, MANIFEST)

    def test_result_with_the_producer_parser(self):
        with TemporaryDirectory() as directory:
            events = Path(directory)
            release.write(events / "candidate.json", {"manifest": asdict(MANIFEST)})
            release.write(events / "decision.json", {"route": "app-only"})
            release.write(events / "outcome.json", {"outcome": "deployed"})
            for name in release.HEALTH:
                (events / name).write_text(NOW_TEXT)
            run = {"id": BINDING["run_id"], "run_attempt": 1, "created_at": NOW_TEXT}
            first, _ = release.result(events, BINDING)
            self.assertEqual(server_timing(run, first, BINDING, DIGEST)["server_ready_at"], NOW_TEXT)
            for tamper in ({"run_attempt": 2}, {"ready_ok_at": None}, {"digest": "sha256:" + "0" * 64}):
                with self.subTest(tamper=tamper), self.assertRaises(ValueError):
                    server_timing(run, first | tamper, BINDING, DIGEST)
            release.write(events / "outcome.json", {"outcome": "unchanged"})
            second_binding = BINDING | {"run_id": 89013}
            second, _ = release.result(events, second_binding)
            self.assertEqual(server_timing(run | {"id": 89013}, second, second_binding, DIGEST)["outcome"], "unchanged")

    def test_route_uses_live_base_and_recovers_lost_inventory(self):
        old = {
            "image": "ghcr.io/artem-alekseenko/lewo@sha256:" + "9" * 64, "local_config_id": "sha256:" + "1" * 64,
            "build_sha": "b" * 40, "revision": "b" * 40, "route": "full", "host_topology": "H",
            "config_version": "C", "public_input_sha256": MANIFEST.public_input_sha256, "previous_image": None,
        }
        new = old | {"image": IMAGE, "local_config_id": MANIFEST.local_config_id, "revision": REVISION,
                     "build_sha": MANIFEST.build_sha, "route": "app-only", "previous_image": old["image"]}
        live = {"metadata": old, "confirmed": old, "pending": None, "pin": old["image"], "running": old["image"],
                "config_id": old["local_config_id"], "topology": "H", "dependencies_ok": True}
        with patch.object(release, "compatible_delta", return_value=True) as compare:
            self.assertEqual(release.choose_route(Path("."), live, new)[::2], ("app-only", False))
            compare.assert_called_once_with(Path("."), old["revision"], REVISION)
            containerd = live | {"config_id": old["image"].partition("@")[2]}
            self.assertEqual(release.choose_route(Path("."), containerd, new)[::2], ("app-only", False))
        updated = live | {"pin": IMAGE, "running": IMAGE, "config_id": new["local_config_id"], "pending": new}
        self.assertEqual(release.choose_route(Path("."), updated, new)[::2], ("app-only", True))
        self.assertEqual(release.choose_route(Path("."), updated | {"config_id": DIGEST}, new)[::2], ("app-only", True))
        self.assertEqual(release.choose_route(Path("."), updated | {"topology": "different"}, new)[::2], ("full", False))
        self.assertEqual(release.choose_route(Path("."), updated | {"dependencies_ok": False}, new)[::2], ("full", False))
        self.assertEqual(release.choose_route(Path("."), live | {"confirmed": None}, new)[::2], ("full", False))

    def test_inventory_parser_accepts_records_from_before_v2(self):
        original = (ROOT / release.INVENTORY).read_text()
        current = release.release_record(original)
        pins = f"lewo_app_image: {IMAGE}\nlewo_image_scan_status: passed\nlewo_sbom_sha256: {MANIFEST.sbom_sha256}"
        ci_header = f"# LEWO revision: {REVISION}\n# CI run: {release.RUN_PREFIX}{BINDING['source_run']}\n"
        note = (f"# LEWO v2: attempt=2 build={MANIFEST.build_sha} "
                f"previous=none public_input_sha256={MANIFEST.public_input_sha256}\n")
        for header in (f"# Scanned lewo-prod build of Lewo commit {REVISION}.\n", ci_header, ci_header + note):
            with self.subTest(header=header):
                record = header + pins
                self.assertEqual(release.release_record(original.replace(current, record, 1)), record)
        with self.assertRaises(ValueError):
            release.release_record(original + "\n" + current)

    def test_inventory_retries_a_real_push_conflict_without_losing_other_changes(self):
        original = (ROOT / release.INVENTORY).read_text()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            origin = root / "origin"
            local = root / "receiver"
            origin.mkdir()
            local.mkdir()
            actual_git = release.git
            actual_git(origin, "init", "--bare", "--initial-branch=main")
            actual_git(local, "init", "--initial-branch=main")
            actual_git(local, "config", "user.name", "Fixture")
            actual_git(local, "config", "user.email", "fixture@example.invalid")
            actual_git(local, "remote", "add", "origin", str(origin))
            inventory = local / release.INVENTORY
            inventory.parent.mkdir(parents=True)
            inventory.write_text(original)
            actual_git(local, "add", release.INVENTORY)
            actual_git(local, "commit", "-m", "Initial fixture")
            actual_git(local, "push", "origin", "main")
            starting_version = release.config_version(local)
            record = {
                "image": IMAGE, "revision": REVISION, "build_sha": MANIFEST.build_sha,
                "local_config_id": MANIFEST.local_config_id, "public_input_sha256": MANIFEST.public_input_sha256,
                "source_run": MANIFEST.run_id, "source_attempt": MANIFEST.run_attempt,
                "config_version": starting_version, "route": "app-only", "previous_image": None,
            }
            live = {"running": IMAGE, "pin": IMAGE, "config_id": MANIFEST.local_config_id, "metadata": {"image": IMAGE},
                    "topology": "H", "dependencies_ok": True, "confirmed": record | {"host_topology": "H"}}
            receiver = release.Release.__new__(release.Release)
            receiver.events = root
            receiver.manifest = MANIFEST
            pushes = []

            def conflict(repo, *args):
                if args[0] == "push":
                    pushes.append(args)
                    if len(pushes) == 1:
                        (local / "README.md").write_text("Concurrent edit\n")
                        actual_git(local, "add", "README.md")
                        actual_git(local, "commit", "-m", "Unrelated concurrent change")
                        actual_git(local, "push", "origin", "main")
                return actual_git(repo, *args)

            with patch.object(release, "ROOT", local), patch.object(release, "git", side_effect=conflict), \
                    patch.object(release, "main_tip", return_value=REVISION), patch.object(receiver, "state", return_value=live) as state:
                receiver.inventory(record, release.release_record(original))
                state.assert_called_once()
                receiver.inventory(record, release.release_record(original))
            self.assertEqual(len(pushes), 2)
            self.assertEqual(actual_git(origin, "show", "main:README.md"), b"Concurrent edit\n")
            self.assertIn(IMAGE.encode(), actual_git(origin, "show", f"main:{release.INVENTORY}"))
            self.assertEqual(release.config_version(origin, "main"), starting_version)


if __name__ == "__main__":
    unittest.main()
