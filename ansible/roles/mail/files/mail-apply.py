#!/usr/bin/env python3
"""Apply the rendered Stalwart plan and start the mail server.

Usage: mail-apply.py MAIL_ROOT RECOVERY_PORT, with {"domain", "accounts"} JSON on
stdin. When the plan, server settings or mailbox list changed, mail is stopped
for a few seconds and the plan is applied in recovery mode, which listens on
loopback only and needs no permanent administrator. Otherwise the script only
makes sure that the server runs. Existing mailboxes and their passwords are
never modified. Prints "changed" or "unchanged"; never prints secrets.
"""

import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request


def main():
    root = Path(sys.argv[1])
    url = f"http://127.0.0.1:{int(sys.argv[2])}"
    request = json.load(sys.stdin)
    plan = (root / "plan.ndjson").read_text()
    state = root / "applied.sha256"
    installed = state.exists()

    digest = hashlib.sha256()
    for part in (plan, (root / "etc/config.json").read_text(),
                 (root / "compose.yml").read_text(), request["domain"],
                 json.dumps(sorted(a["name"] for a in request["accounts"]))):
        digest.update(part.encode() + b"\0")
    digest = digest.hexdigest()

    if installed and state.read_text().strip() == digest:
        print("changed" if start(root) else "unchanged")
        return

    try:
        with recovery(root, url) as environment:
            apply_plan(root, plan, request, environment)
            zone = save_dns_zone(root, request["domain"], environment)
        start(root)
        # A new domain gets its DKIM keys only after the first normal start.
        for _ in range(3):
            if "_domainkey" in zone:
                break
            time.sleep(5)
            with recovery(root, url) as environment:
                zone = save_dns_zone(root, request["domain"], environment)
            start(root)
        else:
            sys.exit("Stalwart did not generate DKIM keys; see docker logs.")
    except BaseException:
        # Bring back a working server, but never expose a half-configured one.
        if installed:
            start(root)
        else:
            compose(root, "stop", "stalwart")
        raise
    state.write_text(digest + "\n")
    print("changed")


@contextlib.contextmanager
def recovery(root, url):
    """Stop mail and run the loopback-only server with a one-time password."""
    # Hex only: Stalwart takes a password that starts with "_" for a hash.
    password = secrets.token_hex(32)
    environment = os.environ | {
        "MAIL_RECOVERY_PASSWORD": password,
        "NO_COLOR": "1",
        "STALWART_URL": url,
        "STALWART_USER": "admin",
        "STALWART_PASSWORD": password,
    }
    compose(root, "stop", "stalwart")
    try:
        compose(root, "--profile", "recovery", "up", "--detach",
                "--force-recreate", "recovery", env=environment)
        wait_until_ready(url)
        yield environment
    finally:
        compose(root, "--profile", "recovery", "rm", "--stop", "--force", "recovery")


def apply_plan(root, plan, request, environment):
    domain = request["domain"]
    existing = {
        account["emailAddress"]
        for account in query(root, "Account", environment)
    }
    missing = {
        f"account-{index}": {
            "@type": "User",
            "name": account["name"],
            "description": account["description"] or account["name"],
            "domainId": "#domain",
            "credentials": {
                "0": {"@type": "Password", "secret": account["password"]},
            },
        }
        for index, account in enumerate(request["accounts"])
        if f"{account['name']}@{domain}" not in existing
    }
    additions = {"Account": missing}
    # Certificates have no key for a repeatable plan. This one refers to files
    # that Certbot renews in place, so it is created once and never changes.
    if not query(root, "Certificate", environment):
        additions["Certificate"] = {"tls": {
            "certificate": {"@type": "File", "filePath": "/tls/fullchain.pem"},
            "privateKey": {"@type": "File", "filePath": "/tls/privkey.pem"},
        }}
    plan = plan.rstrip("\n") + "\n"
    for kind, objects in additions.items():
        if objects:
            plan += json.dumps(
                {"@type": "create", "object": kind, "value": objects}) + "\n"
    cli(root, environment, "apply", "--stdin", stdin=plan)


def save_dns_zone(root, domain, environment):
    """Save the DNS records that Stalwart expects, for manual publication."""
    identifier = next(item["id"] for item in query(root, "Domain", environment)
                      if item["name"] == domain)
    details = json.loads(
        cli(root, environment, "get", "Domain", identifier, "--json"))
    (root / "dns-zone.txt").write_text(details["dnsZoneFile"])
    return details["dnsZoneFile"]


def query(root, kind, environment):
    output = cli(root, environment, "query", kind, "--json")
    return [json.loads(line) for line in output.splitlines() if line.strip()]


def cli(root, environment, *arguments, stdin=None):
    return run([str(root / "bin/stalwart-cli"), *arguments], environment, stdin)


def compose(root, *arguments, env=None):
    return run(["docker", "compose", "--file", str(root / "compose.yml"),
                *arguments], env)


def start(root):
    """Start the server and report whether its container was replaced."""
    before = container_id(root)
    compose(root, "up", "--detach", "--wait", "--wait-timeout", "120", "stalwart")
    return container_id(root) != before


def container_id(root):
    return compose(root, "ps", "--quiet", "stalwart").strip()


def run(command, env=None, stdin=None):
    result = subprocess.run(command, env=env, input=stdin, text=True,
                            capture_output=True, timeout=300)
    if result.returncode:
        sys.exit(f"{Path(command[0]).name} failed:\n{result.stdout}{result.stderr}")
    return result.stdout


def wait_until_ready(url):
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"{url}/healthz/live", timeout=2):
                return
        except (urllib.error.URLError, OSError):
            time.sleep(1)
    sys.exit("Stalwart did not start in recovery mode; see docker logs.")


if __name__ == "__main__":
    main()
