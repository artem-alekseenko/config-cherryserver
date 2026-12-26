import os
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).parents[1] / "roles/ssh_hardening/files/fail2ban-metrics.sh"
# Output format of Fail2ban 1.0.2 from Ubuntu 24.04.
FAKE = r"""#!/usr/bin/env bash
[[ "$MODE" != down ]] || { echo "Failed to access socket path" >&2; exit 255; }
if [[ $# == 1 ]]; then
  printf 'Status\n|- Number of jail:\t2\n`- Jail list:\tsshd, nginx-auth\n'
  exit 0
fi
[[ "$MODE" != unreadable ]] || exit 255
[[ "$MODE" != partial || "$2" == sshd ]] || exit 255
[[ "$2" == sshd ]] && n=1 || n=5
printf 'Status for the jail: %s\n|- Filter\n' "$2"
printf '|  |- Currently failed:\t%s\n|  |- Total failed:\t%s\n' $n $((n + 1))
printf '|  `- File list:\t/var/log/auth.log\n`- Actions\n'
printf '   |- Currently banned:\t%s\n   |- Total banned:\t%s\n' $((n + 2)) $((n + 3))
printf '   `- Banned IP list:\t192.0.2.1 2001:db8::1\n'
"""
SSHD = {
    'fail2ban_failing_addresses{jail="sshd"}': 1,
    'fail2ban_failures_total{jail="sshd"}': 2,
    'fail2ban_banned_addresses{jail="sshd"}': 3,
    'fail2ban_bans_total{jail="sshd"}': 4,
}
NGINX = {key.replace("sshd", "nginx-auth"): value + 4 for key, value in SSHD.items()}


class Fail2banMetricsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name)
        (self.root / "bin").mkdir()
        fake = self.root / "bin/fail2ban-client"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.output = self.root / "fail2ban.prom"

    def export(self, mode="ok"):
        subprocess.run(
            [str(SCRIPT), str(self.output)], check=True,
            env={**os.environ, "MODE": mode, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"},
        )
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o644)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["bin", "fail2ban.prom"])
        lines = self.output.read_text().splitlines()
        samples = [line.rsplit(" ", 1) for line in lines if not line.startswith("#")]
        return {name: int(value) for name, value in samples}

    def test_every_jail_is_exported_without_addresses(self):
        self.assertEqual(self.export(), {"fail2ban_up": 1, **SSHD, **NGINX})
        self.assertNotIn("192.0.2.1", self.output.read_text())

    def test_samples_of_one_metric_stay_together(self):
        self.export()
        names = [line.split("{")[0].split(" ")[0] for line in self.output.read_text().splitlines()
                 if not line.startswith("#")]
        runs = [name for index, name in enumerate(names) if index == 0 or names[index - 1] != name]
        self.assertEqual(len(runs), len(set(runs)))

    def test_stopped_server_replaces_old_values(self):
        self.export()
        self.assertEqual(self.export("down"), {"fail2ban_up": 0})

    def test_no_readable_jail_is_down(self):
        self.assertEqual(self.export("unreadable"), {"fail2ban_up": 0})

    def test_unreadable_jail_does_not_hide_the_others(self):
        self.assertEqual(self.export("partial"), {"fail2ban_up": 1, **SSHD})


if __name__ == "__main__":
    unittest.main()
