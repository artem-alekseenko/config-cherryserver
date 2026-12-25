"""Exercise the real site orchestration locally with non-mutating role stubs."""

import json
from itertools import product
from pathlib import Path
import shutil
import subprocess
import test_playbook_composition as composition
import unittest


SWITCHES = [
    "site_manage_platform", "site_manage_last", "site_manage_lewo",
    "site_manage_certificates", "site_manage_monitoring",
]
# Mail owns its certificate and affects no other component, so it is tested separately
# instead of doubling the number of combinations below.
ALL_SWITCHES = SWITCHES + ["site_manage_mail"]
ALL_CERTIFICATES = ["last.international", "lewo.app", "test.lewo.app"]


class SiteComponentTests(composition.AnsiblePlaybookTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root = Path(cls.directory.name)
        (cls.root / "group_vars").symlink_to(
            composition.ROOT / "ansible/inventory/production/group_vars",
            target_is_directory=True,
        )
        cls.playbooks = cls.root / "playbooks"
        shutil.copytree(composition.ROOT / "ansible/playbooks", cls.playbooks)
        cls.stub_roles = cls.root / "roles"
        roles = {
            "users": ["main"], "common": ["main"], "docker": ["main"],
            "app_dirs": ["main"], "ufw": ["main"], "ssh_hardening": ["main"],
            "nginx": ["main", "service"], "last_site": ["vhost"],
            "certbot": ["main"], "lewo_site": ["application"],
            "mail": ["main"], "monitoring": ["main"], "unattended_upgrades": ["main"],
        }
        for role, entries in roles.items():
            directory = cls.stub_roles / role / "tasks"
            directory.mkdir(parents=True)
            for entry in entries:
                marker = "nginx_service" if entry == "service" else role
                task = (
                    f"---\n- name: Record {marker} without system changes\n"
                    "  ansible.builtin.set_fact:\n"
                    "    component_test_executed: \"{{ (component_test_executed | default([]))"
                    " + ['" + marker + "'] }}\"\n"
                )
                if role == "certbot":
                    task += "    component_test_certbot_seen: \"{{ certbot_certificates }}\"\n"
                    task += "  when: certbot_enabled | bool\n"
                if role == "monitoring":
                    task += "  when: monitoring_enabled | bool\n"
                (directory / f"{entry}.yml").write_text(task)

        # Keep the real early approval guard even when application work is stubbed.
        shutil.copy2(
            composition.ROOT / "ansible/roles/lewo_site/tasks/approval.yml",
            cls.stub_roles / "lewo_site/tasks/approval.yml",
        )
        (cls.stub_roles / "nginx/tasks/context.yml").write_text("---\n[]\n")

        source = (cls.playbooks / "site.yml").read_text()
        source = source.replace("gather_facts: true", "gather_facts: false")
        source += """
- name: Collect local orchestration evidence
  hosts: web
  become: false
  gather_facts: false
  tasks:
    - name: Write test evidence without secrets
      ansible.builtin.copy:
        dest: "{{ component_test_report }}"
        mode: "0600"
        content: >-
          {{ {'executed': component_test_executed | default([]),
              'selected': site_selected_certificates,
              'registry': certbot_certificates,
              'certbot_seen': component_test_certbot_seen | default([]),
              'deployment': lewo_deployment_enabled,
              'approval': lewo_release_approved} | to_json }}
"""
        (cls.playbooks / "site.yml").write_text(source)

    def invoke(self, overrides, *, real=False):
        report = self.root / f"{self._testMethodName}.json"
        variables = {"ansible_become": False, "component_test_report": str(report)} | overrides
        environment = self.environment | {
            "ANSIBLE_REMOTE_TEMP": str(self.root / "remote-tmp"),
        }
        if not real:
            environment["ANSIBLE_ROLES_PATH"] = str(self.stub_roles)
        playbook = (composition.ROOT / "ansible/playbooks/site.yml") if real else self.playbooks / "site.yml"
        result = subprocess.run(
            [self.ansible, "-i", str(self.inventory), str(playbook),
             "--extra-vars", json.dumps(variables)],
            cwd=composition.ROOT, env=environment, capture_output=True,
            text=True, timeout=60,
        )
        return result, report

    def run_selection(self, overrides, expected_roles, expected_certificates):
        result, report = self.invoke(overrides)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = json.loads(report.read_text())
        self.assertEqual(evidence["executed"], expected_roles)
        self.assertEqual([x["cert_name"] for x in evidence["selected"]], expected_certificates)
        self.assertEqual([x["cert_name"] for x in evidence["registry"]], ALL_CERTIFICATES)
        self.assertEqual(
            evidence["selected"],
            [x for x in evidence["registry"] if x["cert_name"] in expected_certificates],
        )
        self.assertTrue(evidence["deployment"])
        self.assertFalse(evidence["approval"])
        expected_seen = expected_certificates if "certbot" in expected_roles else []
        self.assertEqual([x["cert_name"] for x in evidence["certbot_seen"]], expected_seen)

    @staticmethod
    def only(*names):
        return {switch: switch in names for switch in ALL_SWITCHES}

    def test_defaults_preserve_order_and_all_certificate_definitions(self):
        self.run_selection(
            {}, composition.PREPARE_ROLES + [
                "last_site", "certbot", "lewo_site", "mail", "monitoring",
                "unattended_upgrades",
            ], ALL_CERTIFICATES,
        )

    def test_last_on_existing_platform(self):
        self.run_selection(
            self.only("site_manage_last", "site_manage_certificates"),
            ["app_dirs", "last_site", "certbot"], ["last.international"],
        )

    def test_lewo_only_keeps_both_independent_lineages(self):
        self.run_selection(
            self.only("site_manage_lewo", "site_manage_certificates"),
            ["certbot", "lewo_site"], ["lewo.app", "test.lewo.app"],
        )

    def test_cli_boolean_strings_are_handled_as_switches(self):
        overrides = {
            key: str(value).lower()
            for key, value in self.only("site_manage_lewo", "site_manage_certificates").items()
        }
        self.run_selection(overrides, ["certbot", "lewo_site"], ["lewo.app", "test.lewo.app"])

    def test_monitoring_keeps_shared_grafana_certificate_without_last_site(self):
        self.run_selection(
            self.only("site_manage_monitoring", "site_manage_certificates"),
            ["certbot", "monitoring"], ["last.international"],
        )

    def test_mail_does_not_select_other_certificates(self):
        self.run_selection(self.only("site_manage_mail"), ["mail"], [])

    def test_mail_can_be_skipped_during_a_restore(self):
        self.run_selection(
            {"site_manage_mail": False}, composition.PREPARE_ROLES + [
                "last_site", "certbot", "lewo_site", "monitoring", "unattended_upgrades",
            ], ALL_CERTIFICATES,
        )

    def test_platform_without_sites_starts_nginx_and_skips_site_directories(self):
        self.run_selection(
            self.only("site_manage_platform", "site_manage_certificates"),
            ["users", "common", "docker", "ufw", "ssh_hardening", "nginx", "nginx_service", "unattended_upgrades"], [],
        )

    def test_certificate_switch_skips_certbot(self):
        self.run_selection(
            {"site_manage_certificates": False},
            composition.PREPARE_ROLES + ["last_site", "lewo_site", "mail", "monitoring", "unattended_upgrades"],
            ALL_CERTIFICATES,
        )

    def test_no_owners_does_not_fall_back_to_legacy_certbot_domains(self):
        self.run_selection(self.only("site_manage_certificates"), [], [])

    def test_existing_monitoring_disable_switch_is_still_honored(self):
        self.run_selection(
            self.only("site_manage_monitoring", "site_manage_certificates") | {"monitoring_enabled": False},
            [], [],
        )

    def test_invalid_switch_fails_before_any_role(self):
        result, report = self.invoke({"site_manage_last": "flase"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("site_manage_last must be a YAML boolean", result.stdout)
        self.assertFalse(report.exists())

    def test_missing_certificate_fails_before_any_role(self):
        result, report = self.invoke({"certbot_certificates": []})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("selected components require", result.stdout)
        self.assertFalse(report.exists())

    def test_real_site_with_all_components_off_changes_nothing(self):
        result, _ = self.invoke(self.only(), real=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("changed=0", result.stdout)

    def test_deployed_lewo_without_approval_keeps_the_site_run_going(self):
        result, report = self.invoke({
            "lewo_deployment_enabled": True, "lewo_release_approved": False,
        })
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Keep the running release without approval", result.stdout)
        self.assertIn("lewo_site", json.loads(report.read_text())["executed"])

    def test_all_switch_combinations(self):
        for values in product((False, True), repeat=len(SWITCHES)):
            with self.subTest(switches=dict(zip(SWITCHES, values))):
                platform, last, lewo, certificates, monitoring = values
                selected = (["last.international"] if last or monitoring else [])
                selected += ["lewo.app", "test.lewo.app"] if lewo else []
                expected = []
                if platform:
                    expected = composition.PREPARE_ROLES.copy()
                    if not last:
                        expected.remove("app_dirs")
                        expected.append("nginx_service")
                elif last:
                    expected.append("app_dirs")
                if last:
                    expected.append("last_site")
                if certificates and selected:
                    expected.append("certbot")
                if lewo:
                    expected.append("lewo_site")
                if monitoring:
                    expected.append("monitoring")
                if platform:
                    expected.append("unattended_upgrades")
                self.run_selection(
                    dict(zip(SWITCHES, values)) | {"site_manage_mail": False}, expected, selected)

    def test_real_site_leaves_a_deployed_lewo_untouched_without_approval(self):
        overrides = self.only("site_manage_lewo") | {
            "lewo_deployment_enabled": True, "lewo_release_approved": False,
        }
        result, _ = self.invoke(overrides, real=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Keep the running release without approval", result.stdout)
        self.assertIn("changed=0", result.stdout)


if __name__ == "__main__":
    unittest.main()
