"""Verify candidate evidence using the Lewo contract pinned in docs/lewo-production-runbook.md."""

from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

from candidate_manifest import CandidateManifest, _match, _positive_id, _utc_second, public_input_fingerprint

REPOSITORY = "artem-alekseenko/lewo"
WORKFLOW = "production-candidate.yml"
REPO_API = f"repos/{REPOSITORY}"
PUBLISH_JOB = "Build and publish verified candidate / Build and check image"
REQUIRED_JOBS = (
    "resolve",
    "Check candidate dependencies",
    "Build and publish verified candidate / Build production image",
    PUBLISH_JOB,
)
EVIDENCE_FILES = {"manifest.json": 64 * 1024, "application-image.cdx.json": 16 * 1024 * 1024}
OID = r"[0-9a-f]{40}"


class Superseded(Exception):
    """The requested revision is no longer the tip of Lewo main."""


def _oid(value, name):
    _match(value, OID, name)
    return value


def _github_bytes(endpoint, *options):
    return subprocess.run(
        ["gh", "api", "--hostname", "github.com", *options, endpoint],
        check=True, capture_output=True, timeout=30,
    ).stdout


def _github_api(endpoint):
    return json.loads(_github_bytes(endpoint))


def main_tip():
    ref = _github_api(f"{REPO_API}/git/ref/heads/main")
    if ref["ref"] != "refs/heads/main" or ref["object"]["type"] != "commit":
        raise ValueError("Expected a main commit ref from GitHub")
    return _oid(ref["object"]["sha"], "main tip")


def require_tip(revision):
    if main_tip() != revision:
        raise Superseded("Lewo main advanced")


def configured_fingerprint():
    names = {
        "VITE_FIREBASE_API_KEY": "LEWO_PROD_FIREBASE_API_KEY",
        "VITE_FIREBASE_APP_ID": "LEWO_PROD_FIREBASE_APP_ID",
        "buildx": "LEWO_PROD_BUILDX_VERSION",
        "buildkit": "LEWO_PROD_BUILDKIT_VERSION",
    }
    values = {}
    for key, name in names.items():
        variable = _github_api(f"{REPO_API}/actions/variables/{name}")
        if variable["name"] != name:
            raise ValueError(f"GitHub returned the wrong Actions variable for {name}")
        values[key] = variable["value"]
    return public_input_fingerprint(
        values | {"VITE_FIREBASE_PROJECT_ID": "lewo-prod", "VITE_FIREBASE_AUTH_DOMAIN": "lewo-prod.firebaseapp.com"},
        buildx_version=values["buildx"], buildkit_version=values["buildkit"],
    )


def git(repo, *args):
    return subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        check=True, capture_output=True, timeout=120,
    ).stdout


def _read_commit(repo, sha):
    _oid(sha, "commit SHA")
    if git(repo, "cat-file", "-t", sha) != b"commit\n":
        raise ValueError("Candidate source SHA must name a Git commit")
    raw = git(repo, "cat-file", "commit", sha)
    headers = raw.split(b"\n\n", 1)[0].splitlines()
    tree = _oid(headers[0].removeprefix(b"tree ").decode("ascii"), "commit tree")
    return tree, [line.removeprefix(b"parent ") for line in headers if line.startswith(b"parent ")]


def _fetch_commit(repo, sha):
    _oid(sha, "fetch SHA")
    try:
        git(repo, "cat-file", "-e", f"{sha}^{{commit}}")
    except subprocess.CalledProcessError:
        git(repo, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
            "fetch", "--filter=blob:none", "--no-tags", "--no-recurse-submodules",
            "--no-write-fetch-head", "origin", sha)
    return _read_commit(repo, sha)


POLICY_PATHS = (
    ".github/workflows/production-candidate.yml", ".github/workflows/check-image.yml",
    "deploy/SECURITY_SCAN_POLICY.md", "deploy/scripts", "backend/deny.toml", "artifacts/rollout",
)


def _is_test_only(path):
    # Mirrors Lewo deploy/scripts/candidate_evidence.py: tests never run in a release.
    name = path.rsplit("/", 1)[-1]
    return path.startswith("deploy/scripts/") and (
        name.startswith("test_") or name == "image_archive_test_fixtures.py"
        or path.startswith("deploy/scripts/fixtures/"))


def policy_fingerprint(repo, revision):
    entries = git(repo, "ls-tree", "-r", "--full-tree", revision, "--", *POLICY_PATHS).decode().strip()
    policy = "\n".join(entry for entry in entries.splitlines() if not _is_test_only(entry.split("\t", 1)[1]))
    return hashlib.sha256(policy.encode()).hexdigest()


def _items(endpoint, key=None):
    pages = json.loads(_github_bytes(f"{REPO_API}/{endpoint}?per_page=100", "--paginate", "--slurp"))
    if not isinstance(pages, list) or not pages:
        raise ValueError("Missing GitHub API page")
    for page in pages:
        items = page if key is None else page[key]
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError("Invalid GitHub API page")
        yield from items


def _merged_pr(destination):
    numbers = {pr["number"] for pr in _items(f"commits/{destination}/pulls")}
    merged = []
    for number in sorted(numbers):
        _positive_id(number, "PR number")
        pr = _github_api(f"{REPO_API}/pulls/{number}")
        if (pr["number"] == number and pr["merged"] is True and pr["state"] == "closed"
                and pr["merge_commit_sha"] == destination and pr["base"]["ref"] == "main"
                and pr["base"]["repo"]["full_name"] == REPOSITORY
                and (pr["head"]["repo"] or {}).get("full_name") == REPOSITORY):
            merged.append((number, _oid(pr["head"]["sha"], "merged PR head")))
    if len(merged) != 1:
        raise ValueError("Expected one merged same-repository PR for the destination")
    return merged[0]


def _successful_run(endpoint, run_id, attempt):
    run = _github_api(f"{REPO_API}/{endpoint}")
    if (run["id"] != run_id or run["run_attempt"] != attempt
            or run["status"] != "completed" or run["conclusion"] != "success"
            or run["event"] != "workflow_dispatch" or run["head_branch"] != "main"
            or run["repository"]["full_name"] != REPOSITORY
            or run["head_repository"]["full_name"] != REPOSITORY
            or run["path"] not in (f".github/workflows/{WORKFLOW}", f".github/workflows/{WORKFLOW}@main")):
        raise ValueError("Expected a successful attempt of the trusted main candidate workflow")
    return run


def _verify_jobs(attempt_endpoint, run):
    jobs = list(_items(f"{attempt_endpoint}/jobs", "jobs"))
    for name in REQUIRED_JOBS:
        matches = [job for job in jobs if job["name"] == name]
        if len(matches) != 1 or any(
            job["status"] != "completed" or job["conclusion"] != "success"
            or job["run_id"] != run["id"] or job["head_sha"] != run["head_sha"]
            for job in matches
        ):
            raise ValueError(f"Missing successful candidate job: {name}")
    publish = next(job for job in jobs if job["name"] == PUBLISH_JOB)
    uploads = [step for step in publish["steps"] if step["name"] == "Upload promotable candidate evidence"]
    if len(uploads) != 1 or uploads[0]["status"] != "completed" or uploads[0]["conclusion"] != "success":
        raise ValueError("Missing successful candidate evidence upload")
    return uploads[0]


def _evidence(run_endpoint, run, upload):
    name = f"production-candidate-{run['run_attempt']}"
    matches = [item for item in _items(f"{run_endpoint}/artifacts", "artifacts") if item["name"] == name]
    if len(matches) != 1 or matches[0]["expired"] is not False:
        raise ValueError("Missing unique unexpired candidate evidence artifact")
    artifact = matches[0]
    size = artifact["size_in_bytes"]
    if type(size) is not int or not 0 < size <= sum(EVIDENCE_FILES.values()) + 64 * 1024:
        raise ValueError("Invalid candidate evidence archive size")
    binding = artifact["workflow_run"]
    if (binding["id"] != run["id"] or binding["head_branch"] != "main"
            or binding["head_sha"] != run["head_sha"]
            or binding["repository_id"] != run["repository"]["id"]
            or binding["head_repository_id"] != run["head_repository"]["id"]):
        raise ValueError("Evidence artifact does not belong to the trusted run")
    created = _utc_second(artifact["created_at"], "artifact creation time")
    if not (_utc_second(upload["started_at"], "evidence upload start") <= created
            <= _utc_second(upload["completed_at"], "evidence upload completion")):
        raise ValueError("Evidence artifact was not created during the attempt's upload step")

    artifact_id = artifact["id"]
    _positive_id(artifact_id, "artifact ID")
    archive = _github_bytes(f"{REPO_API}/actions/artifacts/{artifact_id}/zip")
    if artifact["digest"] != f"sha256:{hashlib.sha256(archive).hexdigest()}":
        raise ValueError("Candidate evidence archive digest mismatch")
    with ZipFile(BytesIO(archive)) as evidence:
        if sorted(evidence.namelist()) != sorted(EVIDENCE_FILES) or any(
            evidence.getinfo(file).file_size > limit for file, limit in EVIDENCE_FILES.items()
        ):
            raise ValueError("Unexpected candidate evidence files or sizes")
        return (CandidateManifest.from_json(evidence.read("manifest.json")),
                evidence.read("application-image.cdx.json"))


def _verify_git(repo, manifest, destination, pr_number, head):
    destination_tree, _ = _read_commit(repo, destination)
    if (manifest.pr_number, manifest.head_sha) != (pr_number, head):
        raise ValueError("Candidate does not match the merged PR and its final head")
    if manifest.build_tree != destination_tree:
        raise ValueError("Candidate tree does not match the full destination tree")
    if pr_number is None:
        if manifest.build_sha != destination:
            raise ValueError("Recovery candidate must bind the exact destination commit")
    else:
        tree, parents = _fetch_commit(repo, manifest.build_sha)
        if (tree != destination_tree or manifest.base_sha != manifest.workflow_sha
                or parents != [manifest.base_sha.encode("ascii"), head.encode("ascii")]):
            raise ValueError("Candidate Git commit, tree or synthetic merge parents do not match")

    if manifest.workflow_sha != destination:
        _fetch_commit(repo, manifest.workflow_sha)
        git(repo, "merge-base", "--is-ancestor", manifest.workflow_sha, destination)
    if any(manifest.policy_sha256 != policy_fingerprint(repo, sha)
           for sha in (manifest.workflow_sha, destination)):
        raise ValueError("Candidate release policy fingerprint mismatch")


def verify_candidate(repo: Path, destination, run_id, attempt, *, now=None):
    require_tip(destination)
    run_endpoint = f"actions/runs/{run_id}"
    attempt_endpoint = f"{run_endpoint}/attempts/{attempt}"
    run = _successful_run(attempt_endpoint, run_id, attempt)
    upload = _verify_jobs(attempt_endpoint, run)
    manifest, sbom = _evidence(run_endpoint, run, upload)
    if (manifest.repository, manifest.run_id, manifest.run_attempt, manifest.workflow_sha) != (
        REPOSITORY, run_id, attempt, run["head_sha"],
    ):
        raise ValueError("Candidate manifest does not bind the trusted workflow attempt")
    git(repo, "init", "--bare", "--quiet")
    git(repo, "remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
    git(repo, "config", "remote.origin.promisor", "true")
    git(repo, "config", "remote.origin.partialclonefilter", "blob:none")
    _fetch_commit(repo, destination)
    pr_number, head = (None, None) if manifest.pr_number is None else _merged_pr(destination)
    _verify_git(repo, manifest, destination, pr_number, head)
    manifest.verify(now=now or datetime.now(timezone.utc), public_input_sha256=configured_fingerprint(), sbom=sbom)
    current_run = _successful_run(run_endpoint, run_id, attempt)
    if current_run["head_sha"] != manifest.workflow_sha:
        raise ValueError("Candidate attempt was superseded")
    require_tip(destination)
    return manifest


def require_current_candidate(revision, manifest):
    require_tip(revision)
    run = _successful_run(f"actions/runs/{manifest.run_id}", manifest.run_id, manifest.run_attempt)
    if run["head_sha"] != manifest.workflow_sha or configured_fingerprint() != manifest.public_input_sha256:
        raise ValueError("Candidate build configuration or workflow changed")
    if datetime.now(timezone.utc) >= _utc_second(manifest.expires_at, "scan expiry"):
        raise ValueError("Candidate scan expired before activation")
    require_tip(revision)


