"""Verify GitHub Actions release evidence and pin the candidate in inventory."""

import argparse
import hashlib
import re
from pathlib import Path


SHA = r"[0-9a-f]{40}"
DIGEST = r"[0-9a-f]{64}"
IMAGE = rf"ghcr\.io/artem-alekseenko/lewo@sha256:{DIGEST}"
RUN_PREFIX = "https://github.com/artem-alekseenko/lewo/actions/runs/"
INVENTORY_RELEASE = re.compile(
    rf"^(?:# Scanned lewo-prod build of Lewo commit {SHA}\.\n"
    rf"|# LEWO revision: {SHA}\n# CI run: {re.escape(RUN_PREFIX)}[1-9][0-9]*\n)"
    rf"(?:# LEWO v2: attempt=[1-9][0-9]* build={SHA} previous=(?:none|sha256:{DIGEST}) "
    rf"public_input_sha256={DIGEST}\n)?"
    rf"lewo_app_image: {IMAGE}\nlewo_image_scan_status: passed\n"
    rf"lewo_sbom_sha256: {DIGEST}$",
    re.MULTILINE,
)


def release_record(contents):
    matches = list(INVENTORY_RELEASE.finditer(contents))
    if len(matches) != 1:
        raise ValueError("Expected one existing Lewo release record in inventory")
    return matches[0].group()


def pin_candidate(revision, run_id, candidate, sbom, inventory):
    if not re.fullmatch(SHA, revision) or not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("Invalid Lewo revision or CI run ID")

    with sbom.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    lines = candidate.read_text(encoding="utf-8").splitlines()
    if len(lines) != 5 or not re.fullmatch(rf"lewo_app_image: {IMAGE}", lines[2]):
        raise ValueError("Invalid production image reference in CI evidence")

    expected = [
        f"# LEWO revision: {revision}",
        f"# CI run: {RUN_PREFIX}{run_id}",
        lines[2],
        "lewo_image_scan_status: passed",
        f"lewo_sbom_sha256: {checksum}",
    ]
    if lines != expected:
        raise ValueError("CI evidence does not match the revision, run, scan result or SBOM")

    contents = inventory.read_text(encoding="utf-8")
    inventory.write_text(contents.replace(release_record(contents), "\n".join(expected), 1), encoding="utf-8")
    return lines[2].removeprefix("lewo_app_image: ")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("run_id")
    parser.add_argument("candidate", type=Path)
    parser.add_argument("sbom", type=Path)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    try:
        print(pin_candidate(args.revision, args.run_id, args.candidate, args.sbom, args.inventory))
    except ValueError as error:
        parser.exit(1, f"{error}\n")
