"""Run the guarded config-cherryserver release and export the Lewo v2 result."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import BadZipFile

from candidate_manifest import CandidateManifest, _positive_id
from evidence import (
    OID, REPOSITORY, Superseded, _oid, git, main_tip, require_current_candidate, require_tip, verify_candidate,
)

ROOT = Path(__file__).resolve().parents[2]
INVENTORY = "ansible/inventory/production/group_vars/web/lewo.yml"
RUN_PREFIX = f"https://github.com/{REPOSITORY}/actions/runs/"
DIGEST_HEX = r"[0-9a-f]{64}"
# Old inventory records can be restored during a manual rollback.
INVENTORY_RELEASE = re.compile(
    rf"^(?:# Scanned lewo-prod build of Lewo commit {OID}\.\n"
    rf"|# LEWO revision: {OID}\n# CI run: {re.escape(RUN_PREFIX)}[1-9][0-9]*\n)"
    rf"(?:# LEWO v2: attempt=[1-9][0-9]* build={OID} previous=(?:none|sha256:{DIGEST_HEX}) "
    rf"public_input_sha256={DIGEST_HEX}\n)?"
    rf"lewo_app_image: ghcr\.io/{re.escape(REPOSITORY)}@sha256:{DIGEST_HEX}\nlewo_image_scan_status: passed\n"
    rf"lewo_sbom_sha256: {DIGEST_HEX}$",
    re.MULTILINE,
)
SUCCESS = {"deployed", "unchanged", "superseded"}
TIMES = (
    "runner_started_at", "lock_requested_at", "lock_acquired_at",
    "preflight_started_at", "preflight_completed_at", "backup_started_at", "backup_completed_at",
    "pull_started_at", "pull_completed_at", "switched_at", "root_ok_at", "live_ok_at",
    "ready_ok_at", "digest_verified_at",
)
HEALTH = ("root_ok_at", "live_ok_at", "ready_ok_at", "digest_verified_at")
APP_PATHS = (
    "web/src/", "web/public/",
    "backend/crates/api_runtime/src/http/",
)
TOPOLOGY_PATHS = (
    "ansible.cfg", "requirements.yml", "ansible/inventory/production",
    "ansible/playbooks/lewo-release.yml", "ansible/playbooks/lewo-app-only.yml", "ansible/playbooks/lewo-release-state.yml",
    "ansible/playbooks/tasks/monitoring.yml", "ansible/roles/lewo_app", "ansible/roles/lewo_site",
    "ansible/roles/nginx", "ansible/roles/docker", "ansible/roles/certbot", "ansible/roles/monitoring",
)
ERRORS = (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, BadZipFile)


def release_record(contents):
    matches = list(INVENTORY_RELEASE.finditer(contents))
    if len(matches) != 1:
        raise ValueError("Expected one existing Lewo release record in inventory")
    return matches[0].group()


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def positive_input(text, name):
    if not re.fullmatch(r"[1-9][0-9]{0,15}", text):
        raise ValueError(f"Invalid {name}")
    number = int(text)
    _positive_id(number, name)
    return number


def dispatch(version, revision, source_run, source_attempt):
    if version != "2":
        raise ValueError("Release protocol must be 2")
    _oid(revision, "dispatch revision")
    return revision, positive_input(source_run, "source_run"), positive_input(source_attempt, "source_attempt")


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text())


def mark(events, field):
    (events / field).write_text(utc_now() + "\n")


def result(events, binding):
    timing = {key: (events / key).read_text().strip() if (events / key).is_file() else None for key in TIMES}
    decision = read(events / "decision.json") if (events / "decision.json").is_file() else {}
    finished = read(events / "outcome.json") if (events / "outcome.json").is_file() else {}
    outcome = finished.get("outcome", "rollback" if (events / "rollback").exists() else "failed")
    route = decision.get("route")
    digest = read(events / "candidate.json")["manifest"]["registry_manifest_digest"] if (events / "candidate.json").is_file() else None
    payload = {"schema_version": 1, **binding, "outcome": outcome, "route": route, "digest": digest, **timing}
    if outcome == "deployed" and (route is None or digest is None or any(not payload[field] for field in HEALTH)):
        payload["outcome"] = "failed"
    return payload, finished.get("reason", decision.get("reason", "Release stopped before a route was selected"))


def config_version(repo, ref="HEAD"):
    digest = hashlib.sha256()
    files = git(repo, "ls-tree", "-rz", "--full-tree", ref, "--", *TOPOLOGY_PATHS)
    for entry in files.split(b"\0"):
        if not entry:
            continue
        path = entry.split(b"\t", 1)[1].decode()
        if path.endswith("/.gitkeep") or "/lewo-test" in path:
            continue
        if path == INVENTORY:
            file = git(repo, "show", f"{ref}:{path}").decode()
            entry = file.replace(release_record(file), "", 1).encode()
        digest.update(len(entry).to_bytes(8, "big") + entry)
    return digest.hexdigest()


def same_candidate(record, candidate):
    return record and all(record.get(key) == candidate[key] for key in ("image", "local_config_id", "build_sha", "revision"))


def running_matches(state, record):
    image = record.get("image")
    config = record.get("local_config_id")
    return (isinstance(image, str) and bool(config) and state["running"] == image
            and state["config_id"] in (config, image.partition("@")[2]))


def consistent(state, record, version):
    return bool(record and state["dependencies_ok"] and state["topology"]
                and state["topology"] == record.get("host_topology")
                and record.get("config_version") == version and running_matches(state, record)
                and state["pin"] == state["running"])


def compatible_delta(repo, old, new):
    if not isinstance(old, str) or not re.fullmatch(OID, old):
        return False
    try:
        git(repo, "merge-base", "--is-ancestor", old, new)
        names = git(repo, "diff", "--no-renames", "--name-only", "-z", old, new, "--").split(b"\0")
        paths = [name.decode() for name in names if name]
    except (subprocess.SubprocessError, UnicodeError):
        return False
    return all(path.startswith(APP_PATHS) or path == "web/index.html" for path in paths)


def choose_route(repo, state, candidate):
    confirmed, pending = state["confirmed"], state["pending"]
    version = candidate["config_version"]
    if same_candidate(pending, candidate) and consistent(state, pending, version):
        if pending["route"] == "full" or pending["previous_image"] == (state["metadata"] or {}).get("image"):
            return pending["route"], "Finish the interrupted confirmation of the running candidate", True
    if not consistent(state, confirmed, version) or (state["metadata"] or {}).get("image") != state["running"]:
        return "full", "Confirmed base, infrastructure fingerprint or dependency state differs", False
    if running_matches(state, candidate):
        return confirmed["route"], "The verified digest already runs on the current topology", True
    if confirmed.get("public_input_sha256") != candidate["public_input_sha256"]:
        return "full", "External build inputs changed", False
    if not compatible_delta(repo, confirmed.get("revision", ""), candidate["revision"]):
        return "full", "Changes since the deployed revision include unverified or one-shot inputs", False
    return "app-only", "Cumulative changes are limited to reviewed web and HTTP application paths", False


class Release:
    def __init__(self, events):
        self.events = events
        self.context = read(events / "candidate.json")
        self.manifest = CandidateManifest(**self.context["manifest"])
        self.candidate = {
            "image": f"ghcr.io/{self.manifest.repository}@{self.manifest.registry_manifest_digest}",
            "revision": self.context["revision"],
            "public_input_sha256": self.manifest.public_input_sha256,
            "build_sha": self.manifest.build_sha,
            "local_config_id": self.manifest.local_config_id,
            "source_run": self.manifest.run_id,
            "source_attempt": self.manifest.run_attempt,
            "config_version": config_version(ROOT),
        }

    def ansible(self, playbook, *, check=False, **options):
        values = {
            "lewo_app_image": self.candidate["image"],
            "lewo_image_scan_status": "passed",
            "lewo_sbom_sha256": self.manifest.sbom_sha256,
        }
        if not check:
            values["lewo_v2"] = self.candidate | {"events": str(self.events)} | options
        path = self.events / "ansible-vars.json"
        write(path, values)
        cmd = ["ansible-playbook", f"ansible/playbooks/{playbook}.yml", "--limit", "cherryserver_01",
               "-e", "lewo_release_approved=true", "-e", f"@{path}"]
        if check:
            cmd.append("--check")
        subprocess.run(cmd, cwd=ROOT, check=True)
        if (self.events / "superseded").is_file():
            raise Superseded("Lewo main advanced at the activation gate")

    def state(self, **options):
        self.ansible("lewo-release-state", **options)
        return read(self.events / "runtime.json")

    def inventory(self, record, original):
        replacement = "\n".join([
            f"# LEWO revision: {record['revision']}",
            f"# CI run: {RUN_PREFIX}{record['source_run']}",
            f"# LEWO v2: attempt={record['source_attempt']} build={record['build_sha']} "
            f"previous={(record['previous_image'] or 'none').split('@')[-1]} public_input_sha256={record['public_input_sha256']}",
            f"lewo_app_image: {record['image']}",
            "lewo_image_scan_status: passed",
            f"lewo_sbom_sha256: {self.manifest.sbom_sha256}",
        ])
        for attempt in range(3):
            git(ROOT, "fetch", "--no-tags", "origin", "refs/heads/main")
            head = git(ROOT, "rev-parse", "FETCH_HEAD").decode().strip()
            contents = git(ROOT, "show", f"{head}:{INVENTORY}").decode()
            current = release_record(contents)
            if current == replacement:
                return
            if current != original:
                raise ValueError("Production inventory changed to a different release")
            if attempt:
                tip = main_tip()
                print(f"Reconciling the running release. Current Lewo main is {tip}.", flush=True)
                live = self.state()
                if not consistent(live, live["confirmed"], record["config_version"]) or any(
                    live["confirmed"].get(key) != value for key, value in record.items()
                ) or (live["metadata"] or {}).get("image") != record["image"]:
                    raise ValueError("Host release changed before the inventory update")
            updated = contents.replace(current, replacement, 1)
            index = self.events / "git-index"
            env = os.environ | {
                "GIT_INDEX_FILE": str(index),
                "GIT_AUTHOR_NAME": "github-actions[bot]", "GIT_COMMITTER_NAME": "github-actions[bot]",
                "GIT_AUTHOR_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
                "GIT_COMMITTER_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
            }
            def index_git(*args, data=None):
                return subprocess.check_output(["git", *args], cwd=ROOT, env=env, input=data, timeout=30).decode().strip()
            index_git("read-tree", head)
            blob = index_git("hash-object", "-w", "--stdin", data=updated.encode())
            index_git("update-index", "--cacheinfo", f"100644,{blob},{INVENTORY}")
            tree = index_git("write-tree")
            commit = index_git("commit-tree", tree, "-p", head,
                               "-m", f"deploy(lewo): record production revision {record['revision'][:12]}")
            try:
                git(ROOT, "push", "origin", f"{commit}:refs/heads/main")
                return
            except subprocess.CalledProcessError:
                print("Inventory push failed. Re-reading Git and confirmed server state.", flush=True)
        raise ValueError("Confirmed host release could not be recorded in inventory")

    def run(self):
        require_current_candidate(self.candidate["revision"], self.manifest)
        original = release_record((ROOT / INVENTORY).read_text())
        state = self.state()
        route, reason, reuse = choose_route(self.events / "lewo.git", state, self.candidate)
        write(self.events / "decision.json", {"route": route, "reason": reason})
        previous = None
        if reuse:
            previous = state["pending"] if same_candidate(state["pending"], self.candidate) else state["confirmed"]
        previous_image = (state["metadata"] or {}).get("image") if state["running"] == self.candidate["image"] else state["running"]
        record = self.candidate | {
            "route": route,
            "previous_image": previous["previous_image"] if previous else previous_image or state["container_image"],
        }
        if not reuse:
            if route == "full":
                mark(self.events, "preflight_started_at")
                self.ansible("lewo-release", check=True)
                mark(self.events, "preflight_completed_at")
            playbook = "lewo-release" if route == "full" else "lewo-app-only"
            self.ansible(playbook, record=record, base=state)
            state = self.state()
            if not same_candidate(state["pending"], self.candidate) or not consistent(
                state, state["pending"], self.candidate["config_version"],
            ):
                raise ValueError("The active release does not match the switch checkpoint")
        self.state(state_action="confirm", record=record, base=state,
                   health_verified=all((self.events / field).is_file() for field in HEALTH))
        self.inventory(record, original)
        return "unchanged" if reuse else "deployed", reason


def main(mode, events):
    if mode == "gate":
        candidate = read(events)
        require_current_candidate(candidate["revision"], CandidateManifest(**candidate["manifest"]))
        return 0
    if mode == "finish":
        if not (events / "binding.json").is_file():
            print("Invalid dispatch binding. No valid result artifact can be associated with the request.", file=sys.stderr)
            return 1
        payload, reason = result(events, read(events / "binding.json"))
        write(events / "release-result.json", payload)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
            summary.write(f"\nLewo v2 outcome **{payload['outcome']}**. {reason}.\n\n")
            summary.write(f"`{payload['revision']}` · `{payload['digest']}` · route `{payload['route']}`.\n")
            if payload["outcome"] in {"deployed", "unchanged"}:
                manifest = read(events / "candidate.json")["manifest"]
                pair = {"revision": payload["revision"], "public_input_sha256": manifest["public_input_sha256"]}
                summary.write(f"\nConfirmed production pair `{json.dumps(pair)}`.\n")
        return int(payload["outcome"] not in SUCCESS)

    settings = os.environ
    if mode == "validate":
        if settings["GITHUB_RUN_ATTEMPT"] != "1":
            raise ValueError("Repeat promotion from Lewo to create a new receiver run")
        revision, run_id, attempt = dispatch(settings["LEWO_PROTOCOL_VERSION"], settings["LEWO_REVISION"],
                                             settings["LEWO_SOURCE_RUN"], settings["LEWO_SOURCE_ATTEMPT"])
        events.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not (events / "runner_started_at").is_file():
            mark(events, "runner_started_at")
        write(events / "binding.json", {
            "revision": revision, "source_run": run_id, "source_attempt": attempt,
            "run_id": positive_input(settings["GITHUB_RUN_ID"], "run_id"), "run_attempt": 1,
        })
        return 0
    if mode == "verify":
        binding = read(events / "binding.json")
        revision = binding["revision"]
        repo = events / "lewo.git"
        repo.mkdir()
        try:
            manifest = verify_candidate(repo, revision, binding["source_run"], binding["source_attempt"])
        except ERRORS:
            require_tip(revision)
            raise
        write(events / "candidate.json", {"revision": revision, "manifest": asdict(manifest)})
        with Path(settings["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write("verified=true\n")
        return 0
    outcome, reason = Release(events).run()
    write(events / "outcome.json", {"outcome": outcome, "reason": reason})
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("validate", "verify", "deploy", "gate", "finish"))
    parser.add_argument("events", type=Path)
    args = parser.parse_args()
    try:
        sys.exit(main(args.mode, args.events.resolve()))
    except Superseded as error:
        if args.mode == "gate":
            sys.exit(42)
        write(args.events / "outcome.json", {"outcome": "superseded", "reason": str(error)})
    except ERRORS as error:
        print(f"Lewo {args.mode} failed: {error}", file=sys.stderr)
        sys.exit(1)
