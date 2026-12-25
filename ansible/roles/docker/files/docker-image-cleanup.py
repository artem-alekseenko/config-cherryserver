#!/usr/bin/env python3
"""Remove Docker images that nothing has used for a number of days.

The build date says nothing about use: a fresh pull can bring an old build.
So the script stores when it first saw an image unused and counts from there.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def docker(*args, check=True):
    return subprocess.run(["docker", *args], check=check, capture_output=True, text=True)


def inspect(kind, ids):
    return json.loads(docker(kind, "inspect", *ids).stdout) if ids else []


def repository(name):
    name = name.split("@")[0]
    head, _, tail = name.rpartition("/")
    return f"{head}/{tail.split(':')[0]}" if head else tail.split(":")[0]


def release_digests(directory):
    """Digests of the current and previous release. Stop if they are unknown."""
    if not directory or not os.path.isdir(directory):
        return set()
    found = set()
    for name in ("current.json", "previous.json"):
        with open(os.path.join(directory, name), encoding="utf-8") as file:
            digests = set(DIGEST.findall(file.read()))
        if not digests:
            raise ValueError(f"no image digest in {name}")
        found |= digests
    return found


def unused_images(keep_repositories, keep_digests):
    # Images first: a container started in between still protects its image.
    images = inspect("image", sorted(set(docker("image", "ls", "-q", "--no-trunc").stdout.split())))
    containers = inspect("container", docker("container", "ls", "-aq").stdout.split())
    used = {container["Image"] for container in containers}
    result = {}
    for image in images:
        names = (image.get("RepoTags") or []) + (image.get("RepoDigests") or [])
        digests = {image["Id"]} | {name.split("@")[1] for name in names if "@" in name}
        if image["Id"] in used or digests & keep_digests:
            continue
        if any(repository(name) in keep_repositories for name in names):
            continue
        result[image["Id"]] = sorted(names)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--release-dir", default="")
    parser.add_argument("--keep-repository", action="append", default=[])
    parser.add_argument("--dry-run", action="store_true")
    options = parser.parse_args(argv)

    now = time.time()
    unused = unused_images(set(options.keep_repository), release_digests(options.release_dir))
    try:
        with open(options.state, encoding="utf-8") as file:
            seen = json.load(file)
    except FileNotFoundError:
        seen = {}
    # An image that is used again leaves the state, so its count starts over.
    seen = {image: seen.get(image, now) for image in unused}

    failed = 0
    for image, names in unused.items():
        age = (now - seen[image]) / 86400
        label = f"{image[7:19]} {names[0] if names else '<none>'} unused for {age:.0f} days"
        if age < options.days:
            print("keep", label)
            continue
        if options.dry_run:
            print("would remove", label)
            continue
        # By name, because Docker refuses an ID that has several tags. Without
        # --force Docker also refuses an image that a container uses.
        result = docker("image", "rm", *(names or [image]), check=False)
        if result.returncode and docker("image", "inspect", image, check=False).returncode == 0:
            failed += 1
            print("failed", label, result.stderr.strip(), file=sys.stderr)
            continue
        del seen[image]
        print("removed", label)

    if not options.dry_run:
        temporary = options.state + ".new"
        with open(temporary, "w", encoding="utf-8") as file:
            json.dump(seen, file, indent=1)
        os.replace(temporary, options.state)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
