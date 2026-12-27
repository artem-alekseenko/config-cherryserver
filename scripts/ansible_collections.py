"""Install pinned collection archives locally or refresh them from Galaxy."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

import yaml


ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = ROOT / "requirements.yml"
ARCHIVES = ROOT / "ansible/archives"
COLLECTIONS = ROOT / "ansible/collections"


def checksums(archives):
    lines = []
    for archive in archives:
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{digest}  {archive.name}\n")
    return "".join(lines)


def checked_archives(directory, versions):
    archives = sorted(directory.glob("*.tar.gz"))
    names = {archive.name for archive in archives}
    for name, version in versions.items():
        if f"{name.replace('.', '-')}-{version}.tar.gz" not in names:
            raise SystemExit(f"Missing {name}:{version}. Run with --refresh.")
    return archives


def install(archives, destination, versions):
    subprocess.run(
        [
            "ansible-galaxy", "collection", "install", "--offline", "--force",
            "-p", destination, *archives,
        ],
        cwd=ROOT, check=True,
    )
    for name, version in versions.items():
        path = destination / "ansible_collections" / name.replace(".", "/")
        info = json.loads((path / "MANIFEST.json").read_text())["collection_info"]
        if info["version"] != version:
            raise SystemExit(f"{name}: expected {version}, got {info['version']}")


def refresh(versions):
    # Keep the previous bundle intact until the new dependency set installs offline.
    with tempfile.TemporaryDirectory(dir=ARCHIVES.parent) as temporary:
        staging = Path(temporary)
        subprocess.run(
            [
                "ansible-galaxy", "collection", "download", "--no-cache",
                "-r", REQUIREMENTS, "-p", staging,
            ],
            cwd=ROOT, check=True,
        )
        archives = checked_archives(staging, versions)
        install(archives, staging / "check", versions)
        (staging / "SHA256SUMS").write_text(checksums(archives))
        for archive in archives:
            archive.replace(ARCHIVES / archive.name)
        (staging / "SHA256SUMS").replace(ARCHIVES / "SHA256SUMS")
        names = {archive.name for archive in archives}
        for old in ARCHIVES.glob("*.tar.gz"):
            if old.name not in names:
                old.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", action="store_true",
        help="download and validate updated archives before installing",
    )
    args = parser.parse_args()
    requirements = yaml.safe_load(REQUIREMENTS.read_text())["collections"]
    versions = {item["name"]: item["version"] for item in requirements}
    if args.refresh:
        refresh(versions)

    archives = checked_archives(ARCHIVES, versions)
    if not archives or checksums(archives) != (ARCHIVES / "SHA256SUMS").read_text():
        raise SystemExit("Collection archives do not match ansible/archives/SHA256SUMS")
    install(archives, COLLECTIONS, versions)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode) from None
