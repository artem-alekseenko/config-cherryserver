"""Run the mail role against local Docker: deliver, back up and restore mail."""

import base64
import imaplib
import json
import os
from pathlib import Path
import re
import shutil
import smtplib
import ssl
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[2]
S3_IMAGE = ("rclone/rclone:latest@sha256:"
            "62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134")
PROJECT = "mail-role-test"
SMTP, SUBMISSIONS, IMAPS = 28025, 28465, 28993
PASSWORDS = {name: f"Local-Test-{name}-7391" for name in
             ("info", "support", "postmaster", "abuse")}


def run(*command, check=True, **options):
    result = subprocess.run(command, text=True, capture_output=True,
                            timeout=180, **options)
    if check and result.returncode:
        raise AssertionError(f"{command}\n{result.stdout}\n{result.stderr}")
    return result


class MailRoleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(prefix="mail-role-test-")
        cls.addClassCleanup(directory.cleanup)
        cls.work = Path(directory.name)
        cls.mail = cls.work / "mail"
        cls.live = cls.work / "live"
        cls.hook = cls.work / "tls-hook"
        (cls.work / "s3/backups").mkdir(parents=True)
        cls.key = base64.b64encode(os.urandom(32)).decode()
        cls.tls = ssl.create_default_context()
        cls.tls.check_hostname = False
        cls.tls.verify_mode = ssl.CERT_NONE
        cls.variables = {
            "mail_root": str(cls.mail),
            "mail_owner": os.getuid(), "mail_group": os.getgid(),
            "mail_container_uid": os.getuid(), "mail_container_gid": os.getgid(),
            "mail_container_name": PROJECT, "mail_compose_project": PROJECT,
            "mail_published_ports": [f"127.0.0.1:{SMTP}:25",
                                     f"127.0.0.1:{SUBMISSIONS}:465",
                                     f"127.0.0.1:{IMAPS}:993"],
            "mail_certificate_dir": str(cls.live), "mail_test_hook": str(cls.hook),
            "mail_http_port": 28090, "mail_recovery_port": 28091,
            "mail_backup_s3_endpoint": f"http://{PROJECT}-s3:9000",
            "mail_backup_s3_bucket": "backups",
            "vault_mail_backup_s3_key_id": "testaccesskey01",
            "vault_mail_backup_s3_secret": "testsecretkey0123456789",
            "vault_mail_backup_encryption_key": cls.key,
            "vault_mail_account_passwords": PASSWORDS,
        }
        # Ignore the production Vault identity: this test must run without it.
        config = cls.work / "ansible.cfg"
        config.write_text("[defaults]\nretry_files_enabled = False\n")
        cls.environment = {
            key: value for key, value in os.environ.items()
            if not key.startswith("ANSIBLE_VAULT")
        } | {"ANSIBLE_CONFIG": str(config), "ANSIBLE_FORCE_COLOR": "0",
             "ANSIBLE_ROLES_PATH": str(ROOT / "ansible/roles"),
             "ANSIBLE_LOCAL_TEMP": str(cls.work / "ansible-tmp")}
        cls.addClassCleanup(cls.remove_containers)
        cls.remove_containers()
        cls.issue_certificate()

    @classmethod
    def issue_certificate(cls):
        """Stand in for Certbot."""
        cls.live.mkdir(exist_ok=True)
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-days", "2", "-subj", "/CN=mail.lewo.app",
            "-addext", "subjectAltName=DNS:mail.lewo.app",
            "-keyout", str(cls.live / "privkey.pem"),
            "-out", str(cls.live / "fullchain.pem"))

    @classmethod
    def remove_containers(cls):
        for name in (PROJECT, f"{PROJECT}-recovery-1", f"{PROJECT}-s3"):
            run("docker", "rm", "--force", name, check=False)
        run("docker", "network", "rm", f"{PROJECT}_default", check=False)

    def role(self, **overrides):
        result = run(
            shutil.which("ansible-playbook"), "-i", "ansible/tests/inventory.yml",
            "ansible/tests/mail-local.yml", "--extra-vars",
            json.dumps(self.variables | overrides), cwd=ROOT, check=False,
            env=self.environment,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def login(self, name, password=None):
        client = imaplib.IMAP4_SSL("127.0.0.1", IMAPS, ssl_context=self.tls, timeout=20)
        client.login(f"{name}@lewo.app", password or PASSWORDS[name])
        return client

    def subjects(self, name):
        with self.login(name) as client:
            client.select("INBOX", readonly=True)
            _, found = client.search(None, "ALL")
            return [client.fetch(number, "(BODY[HEADER.FIELDS (SUBJECT)])")[1][0][1]
                    .decode().removeprefix("Subject:").strip()
                    for number in found[0].split()]

    @staticmethod
    def dkim_records(zone):
        """Return the DKIM part; the order of other records is not stable."""
        return sorted(re.findall(r"\S+_domainkey\.[^_]*?\"\s*\)?\n", zone))

    def serves_current_certificate(self):
        served = ssl.get_server_certificate(("127.0.0.1", IMAPS))
        return served.strip() == (self.live / "fullchain.pem").read_text().strip()

    @staticmethod
    def started_at():
        return run("docker", "inspect", "--format", "{{.State.StartedAt}}", PROJECT).stdout

    def wait_for(self, check, message):
        for _ in range(40):
            if check():
                return
            time.sleep(0.5)
        self.fail(message + "\n" + run("docker", "logs", "--tail", "30", PROJECT).stderr)

    def test_mail_survives_a_reinstall(self):
        self.role()

        with self.subTest("a second run changes nothing"):
            self.assertIn("changed=0", self.role())

        with self.subTest("a renewed certificate is served without a restart"):
            self.assertTrue(self.serves_current_certificate())
            started = self.started_at()
            self.issue_certificate()
            self.assertFalse(self.serves_current_certificate())
            other = os.environ | {"RENEWED_LINEAGE": "/etc/letsencrypt/live/other"}
            self.assertEqual(run(str(self.hook), env=other).stdout, "")
            self.assertEqual(run(str(self.hook)).stdout, "updated\n")
            self.wait_for(self.serves_current_certificate, "old certificate is still served")
            self.assertEqual(self.started_at(), started)

        with self.subTest("anonymous senders cannot relay to other domains"):
            with smtplib.SMTP("127.0.0.1", SMTP, timeout=20) as client:
                client.ehlo("client.example.net")
                client.mail("someone@example.net")
                self.assertGreaterEqual(client.rcpt("victim@example.org")[0], 500)

        with self.subTest("each address has its own inbox"):
            with smtplib.SMTP_SSL("127.0.0.1", SUBMISSIONS, context=self.tls, timeout=20) as client:
                client.login("info@lewo.app", PASSWORDS["info"])
                for name in PASSWORDS:
                    client.sendmail("info@lewo.app", f"{name}@lewo.app",
                                    f"From: info@lewo.app\r\nTo: {name}@lewo.app\r\n"
                                    f"Subject: for {name}\r\n\r\nHello\r\n")
            for name in PASSWORDS:
                self.wait_for(lambda: self.subjects(name), f"no mail for {name}")
                self.assertEqual(self.subjects(name), [f"for {name}"])

        zone = (self.mail / "dns-zone.txt").read_text()
        self.assertIn("_domainkey", zone)
        self.assertIn("lewo.app. IN MX 10 mail.lewo.app.", zone)

        with self.subTest("changing settings keeps mail and existing passwords"):
            stale = PASSWORDS | {"info": "Another-Password-0000"}
            self.variables["mail_message_budget_bytes"] = 100000000
            self.role(vault_mail_account_passwords=stale)
            self.assertEqual(self.subjects("info"), ["for info"])

        backup = self.make_backup()

        with self.subTest("monitoring sees the backup and keeps its last known time"):
            self.assertAlmostEqual(self.backup_metric(PROJECT), time.time(), delta=120)
            saved = self.backup_metric(PROJECT)
            # This container has no backup event, like a recreated mail server.
            self.assertEqual(self.backup_metric(f"{PROJECT}-s3"), saved)

        # Reinstall: nothing but Vault, the repository and the bucket remains.
        run("docker", "rm", "--force", PROJECT)
        shutil.rmtree(self.mail / "data")
        (self.mail / "applied.sha256").unlink()
        self.role(mail_restore=True)
        key_file = self.work / "backup.key"
        key_file.write_text(self.key)
        image = next(line.split("image: ")[1] for line in
                     (self.mail / "compose.yml").read_text().splitlines() if "image: " in line)
        run("docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
            "-v", f"{self.mail}/etc:/etc/stalwart:ro",
            "-v", f"{self.mail}/data:/var/lib/stalwart",
            "-v", f"{backup.parent}:/restore:ro", "-v", f"{key_file}:/backup.key:ro",
            image, "--config", "/etc/stalwart/config.json",
            "--restore-backup", "/restore", "--backup-key-file", "/backup.key")
        self.role()
        for name in PASSWORDS:
            self.assertEqual(self.subjects(name), [f"for {name}"])
        self.assertEqual(self.dkim_records((self.mail / "dns-zone.txt").read_text()),
                         self.dkim_records(zone))

    def make_backup(self):
        run("docker", "run", "--detach", "--name", f"{PROJECT}-s3",
            "--network", f"{PROJECT}_default", "--user", f"{os.getuid()}:{os.getgid()}",
            "-v", f"{self.work}/s3:/data", S3_IMAGE, "serve", "s3", "/data",
            "--addr", ":9000", "--auth-key", "testaccesskey01,testsecretkey0123456789")
        self.request_backup()
        pattern = "backups/stalwart/backup-*/manifest.json"
        self.wait_for(lambda: list((self.work / "s3").glob(pattern)), "no backup in S3")
        manifest = next((self.work / "s3").glob(pattern))
        self.assertIn("aes256Gcm", manifest.read_text())
        return manifest.parent

    def backup_metric(self, container):
        output = self.work / "mail_backup.prom"
        run("ansible/roles/mail/files/mail-backup-metric.sh", container, str(output))
        name, value = output.read_text().split()
        self.assertEqual(name, "mail_backup_last_success_unixtime")
        return int(value)

    def request_backup(self):
        """Request a backup in recovery mode, as an operator would before a reinstall."""
        run("docker", "stop", PROJECT)
        compose = ("docker", "compose", "--file", str(self.mail / "compose.yml"))
        environment = os.environ | {"MAIL_RECOVERY_PASSWORD": "local-only-password",
                                    "STALWART_URL": "http://127.0.0.1:28091",
                                    "STALWART_USER": "admin",
                                    "STALWART_PASSWORD": "local-only-password"}
        run(*compose, "--profile", "recovery", "up", "--detach", "--wait", "recovery", env=environment)
        run(str(self.mail / "bin/stalwart-cli"), "create", "Task/StoreMaintenance",
            "--field", "maintenanceType=backup", "--field",
            'status={"@type":"Pending","due":"2026-01-01T00:00:00Z"}', env=environment)
        run(*compose, "--profile", "recovery", "rm", "--stop", "--force", "recovery")
        run("docker", "start", PROJECT)


if __name__ == "__main__":
    unittest.main()
