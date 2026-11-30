"""Offline checks for the isolated release boundaries and readiness gate."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


def read_yaml(path):
    return yaml.safe_load((ROOT / path).read_text())


class IsolatedReleaseTests(unittest.TestCase):
    def test_preparation_and_release_have_separate_entry_points(self):
        main = read_yaml("ansible/roles/lewo_isolated_test/tasks/main.yml")
        self.assertFalse(any(task.get("ansible.builtin.import_tasks") == "release.yml" for task in main))
        release = read_yaml("ansible/playbooks/lewo-test-release.yml")[0]
        self.assertEqual(release["tasks"][0]["ansible.builtin.import_role"]["tasks_from"], "release")

    def test_certbot_preserves_managed_site_in_both_publication_phases(self):
        tasks = read_yaml("ansible/roles/certbot/tasks/main.yml")
        http = next(task for task in tasks if task.get("vars", {}).get("certbot_standalone_phase") == "http")
        tls = next(task for task in tasks if task.get("vars", {}).get("certbot_standalone_phase") == "tls")
        for task in (http, tls):
            self.assertTrue(any(
                "lewo_isolated_release_enabled | default(false) | bool" in condition
                and "certbot_certificate.cert_name == 'test.lewo.app'" in condition
                for condition in task["when"]
            ))

    def test_health_retries_and_has_a_bounded_failure(self):
        script = ROOT / "ansible/roles/lewo_isolated_test/files/direct-health.sh"
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            curl = tmp / "curl"
            curl.write_text("#!/bin/bash\n"
                            "n=0; [[ ! -f $COUNT_FILE ]] || read -r n < \"$COUNT_FILE\"\n"
                            "n=$((n+1)); echo \"$n\" > \"$COUNT_FILE\"\n"
                            "if (( n <= FAIL_COUNT )); then echo 503; else echo 200; fi\n")
            curl.chmod(0o755)
            sleep = tmp / "sleep"
            sleep.write_text("#!/bin/bash\nexit 0\n")
            sleep.chmod(0o755)
            env = os.environ | {"PATH": f"{tmp}:{os.environ['PATH']}", "COUNT_FILE": str(tmp / "count"), "FAIL_COUNT": "2"}
            result = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((tmp / "count").read_text().strip(), "4")
            (tmp / "count").unlink()
            env["FAIL_COUNT"] = "100"
            result = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((tmp / "count").read_text().strip(), "30")


if __name__ == "__main__":
    unittest.main()
