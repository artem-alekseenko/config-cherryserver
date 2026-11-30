"""Verify that only matching CI evidence can replace the production pin."""

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
REVISION = "a" * 40
RUN_ID = "247"
IMAGE = "ghcr.io/artem-alekseenko/lewo@sha256:" + "b" * 64


class ProductionCandidateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.inventory = root / "lewo.yml"
        self.original = (ROOT / "ansible/inventory/production/group_vars/web/lewo.yml").read_text()
        self.inventory.write_text(self.original)
        self.sbom = root / "application-image.cdx.json"
        self.sbom.write_bytes(b'{"bomFormat":"CycloneDX"}\n')
        self.evidence = root / "lewo-production-image.yml"
        self.record = (
            f"# LEWO revision: {REVISION}\n"
            f"# CI run: https://github.com/artem-alekseenko/lewo/actions/runs/{RUN_ID}\n"
            f"lewo_app_image: {IMAGE}\n"
            "lewo_image_scan_status: passed\n"
            f"lewo_sbom_sha256: {hashlib.sha256(self.sbom.read_bytes()).hexdigest()}\n"
        )
        self.evidence.write_text(self.record)

    def pin(self):
        return subprocess.run(
            [sys.executable, ROOT / "scripts/lewo-production-candidate.py", REVISION,
             RUN_ID, self.evidence, self.sbom, self.inventory],
            text=True, capture_output=True, timeout=10,
        )

    def test_pin_includes_only_verified_release_metadata(self):
        result = self.pin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), IMAGE)
        pinned = self.inventory.read_text()
        self.assertIn(self.record, pinned)
        self.assertIn("lewo_release_approved: false", pinned)
        self.assertEqual(self.pin().returncode, 0)
        self.assertEqual(self.inventory.read_text(), pinned)

    def test_rejects_wrong_revision_registry_run_and_sbom(self):
        bad_records = (
            self.record.replace(REVISION, "d" * 40),
            self.record.replace("/runs/247", "/runs/248"),
            self.record.replace("/lewo@sha256:", "/lewo-isolated-test-stand@sha256:"),
            self.record.replace("scan_status: passed", "scan_status: failed"),
            self.record + "lewo_release_approved: true\n",
        )
        for record in bad_records:
            with self.subTest(record=record):
                self.evidence.write_text(record)
                self.assertNotEqual(self.pin().returncode, 0)
                self.assertEqual(self.inventory.read_text(), self.original)
        self.evidence.write_text(self.record)
        self.sbom.write_bytes(b"tampered")
        self.assertNotEqual(self.pin().returncode, 0)
        self.assertEqual(self.inventory.read_text(), self.original)


if __name__ == "__main__":
    unittest.main()
