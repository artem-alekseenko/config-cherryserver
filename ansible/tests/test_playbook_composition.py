"""Check installation boundaries with --list-tasks; never execute remote tasks."""

from functools import cache
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
PREPARE_ROLES = [
    "users", "common", "docker", "app_dirs", "ufw", "ssh_hardening", "nginx",
]


class AnsiblePlaybookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix="cherryserver-composition-")
        cls.addClassCleanup(cls.directory.cleanup)
        directory = Path(cls.directory.name)
        cls.inventory = directory / "hosts.yml"
        cls.inventory.write_text(
            "all:\n  children:\n    web:\n      hosts:\n"
            "        localhost:\n          ansible_connection: local\n"
        )
        config = directory / "ansible.cfg"
        config.write_text(
            "[defaults]\n"
            f"local_tmp = {directory / 'local-tmp'}\n"
            "retry_files_enabled = False\n"
        )
        cls.environment = os.environ.copy()
        for key in ("ANSIBLE_VAULT_IDENTITY_LIST", "ANSIBLE_VAULT_PASSWORD_FILE"):
            cls.environment.pop(key, None)
        cls.environment.update(
            ANSIBLE_CONFIG=str(config),
            ANSIBLE_ROLES_PATH=str(ROOT / "ansible/roles"),
            ANSIBLE_COLLECTIONS_PATH=str(ROOT / "ansible/collections"),
            ANSIBLE_LOCAL_TEMP=str(directory / "local-tmp"),
            ANSIBLE_NOCOLOR="1",
            ANSIBLE_FORCE_COLOR="0",
        )
        cls.ansible = shutil.which("ansible-playbook")
        if cls.ansible is None:
            raise RuntimeError("Run this test in the project's Ansible environment.")

    @classmethod
    @cache
    def task_names(cls, playbook):
        result = subprocess.run(
            [cls.ansible, "-i", str(cls.inventory), "--list-tasks",
             str(ROOT / "ansible/playbooks" / playbook)],
            cwd=ROOT, env=cls.environment, text=True, capture_output=True,
            check=True, timeout=60,
        )
        return [
            line.strip().split("\tTAGS:", 1)[0]
            for line in result.stdout.splitlines()
            if "\tTAGS:" in line and not line.strip().startswith("play #")
        ]

    @classmethod
    def role_order(cls, playbook):
        roles = []
        for name in cls.task_names(playbook):
            match = re.match(r"([a-z_]+) : ", name)
            if match and (not roles or roles[-1] != match[1]):
                roles.append(match[1])
        return roles


class PlaybookCompositionTests(AnsiblePlaybookTests):
    def test_full_site_lists_installation_and_existing_platform_branches(self):
        self.assertEqual(
            self.role_order("site.yml"),
            # --list-tasks also lists the conditional directory/service branches.
            ["lewo_site"] + PREPARE_ROLES + ["app_dirs", "nginx", "last_site", "certbot", "lewo_app", "mail", "monitoring", "unattended_upgrades"],
        )

    def test_bootstrap_keeps_http_certificate_order(self):
        self.assertEqual(
            self.role_order("bootstrap.yml"),
            PREPARE_ROLES + ["last_site", "certbot", "unattended_upgrades"],
        )

    def test_platform_has_no_site_certificate_or_monitoring_tasks(self):
        self.assertEqual(
            self.role_order("platform.yml"), PREPARE_ROLES + ["unattended_upgrades"],
        )

    def test_standalone_mail_does_not_reconfigure_other_components(self):
        self.assertEqual(self.role_order("mail.yml"), ["mail"])

    def test_standalone_monitoring_does_not_reconfigure_nginx_or_sites(self):
        self.assertEqual(self.role_order("monitoring.yml"), ["monitoring"])

    def test_release_keeps_approval_and_application_before_monitoring(self):
        self.assertEqual(
            self.task_names("lewo-release.yml")[0],
            "Require both deployment and release approval switches",
        )
        self.assertEqual(self.role_order("lewo-release.yml"), ["lewo_app", "monitoring"])


if __name__ == "__main__":
    unittest.main()
