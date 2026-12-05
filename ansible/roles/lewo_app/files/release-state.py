"""Read the runtime state used by both guarded Lewo release routes."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

STACK = "lewo-production"
DEPENDENCIES = ("postgres", "tempo", "loki", "otel-collector", "alloy")
ONE_SHOTS = ("migrate", "login-roles", "catalogue-import", "release-state")


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=30)


def registry(ref, config):
    remote = json.loads(docker("manifest", "inspect", "--verbose", ref))
    descriptor = remote["Descriptor"]
    manifest = remote.get("OCIManifest") or remote["SchemaV2Manifest"]
    platform = descriptor["platform"]
    if (descriptor["digest"] != ref.split("@", 1)[1] or manifest["config"]["digest"] != config
            or (platform["os"], platform["architecture"]) != ("linux", "amd64")):
        raise ValueError("Registry manifest or platform does not match the verified candidate")


def image(ref, config, build):
    inspected, = json.loads(docker("image", "inspect", ref))
    # The containerd store uses the manifest digest as the image ID. The
    # registry check has already verified the config digest inside that manifest.
    if (ref not in inspected["RepoDigests"] or inspected["Id"] not in (config, ref.partition("@")[2])
            or (inspected["Os"], inspected["Architecture"]) != ("linux", "amd64")
            or inspected["Config"]["User"] != "65532:65532"
            or inspected["Config"]["Labels"]["org.opencontainers.image.revision"] != build):
        raise ValueError("Pulled image does not match the verified manifest")


def topology(paths, containers):
    digest = hashlib.sha256()
    for path in sorted(paths):
        file = Path(path)
        if not file.is_file():
            return None
        data = file.read_bytes()
        if file.name == "runtime.env":
            data = re.sub(rb"(?m)^LEWO_APP_IMAGE=.*$", b"LEWO_APP_IMAGE=", data)
        info = file.stat()
        digest.update(json.dumps([path, os.path.realpath(path), info.st_uid, info.st_gid, info.st_mode,
                                  hashlib.sha256(data).hexdigest()]).encode())
    for name in DEPENDENCIES:
        container = containers.get(name)
        if container is None:
            return None
        digest.update(json.dumps([
            name, container["Config"]["Image"], container["Image"], container["HostConfig"], container["Mounts"],
        ], sort_keys=True).encode())
    return digest.hexdigest()


def read_json(path):
    if not path.exists():
        return None
    return json.loads(path.read_text())


def snapshot(root, env, metadata, paths):
    ids = docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={STACK}").split()
    containers = {}
    for container in json.loads(docker("inspect", *ids)) if ids else []:
        service = container["Config"]["Labels"]["com.docker.compose.service"]
        if service in containers:
            raise ValueError(f"Multiple containers for Lewo service {service}")
        containers[service] = container

    app = containers.get("app")
    env = Path(env)
    pins = re.findall(r"(?m)^LEWO_APP_IMAGE=(.*)$", env.read_text()) if env.exists() else []
    dependencies = all(containers.get(name, {}).get("State", {}).get("Running") for name in DEPENDENCIES)
    postgres_ready = containers.get("postgres", {}).get("State", {}).get("Health", {}).get("Status") == "healthy"
    one_shots_ok = all(
        containers.get(name, {}).get("State", {}).get("Status") == "exited"
        and containers[name]["State"]["ExitCode"] == 0 for name in ONE_SHOTS
    )
    return {
        "running": app["Config"]["Image"] if app and app["State"]["Running"] else None,
        "container_image": app["Config"]["Image"] if app else None,
        # This field holds Docker's image ID, which depends on the image store.
        "config_id": app["Image"] if app and app["State"]["Running"] else None,
        "container_id": app["Id"] if app and app["State"]["Running"] else None,
        "pin": pins[0] if len(pins) == 1 else None,
        "topology": topology(paths, containers),
        "postgres_present": "postgres" in containers,
        "dependencies_ok": dependencies and postgres_ready and one_shots_ok,
        "metadata": read_json(Path(metadata)),
        "confirmed": read_json(root / "release" / "confirmed-v2.json"),
        "pending": read_json(root / "release" / "pending-v2.json"),
    }


def running(project, ref, config):
    container, = json.loads(docker("inspect", f"{project}-app-1"))
    if config:
        expected_ids = (config, ref.partition("@")[2])
    else:
        previous, = json.loads(docker("image", "inspect", ref))
        expected_ids = (previous["Id"],)
    if (not container["State"]["Running"] or container["Config"]["Image"] != ref
            or container["Image"] not in expected_ids):
        raise ValueError("Running application image does not match the expected image")


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    try:
        if mode == "snapshot":
            root, env, metadata, *paths = args
            print(json.dumps(snapshot(Path(root), env, metadata, paths)))
        elif mode == "image":
            image(*args)
        elif mode == "registry":
            registry(*args)
        elif mode == "running":
            running(*args)
        else:
            raise ValueError("Unknown Lewo state operation")
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as error:
        sys.exit(str(error))
