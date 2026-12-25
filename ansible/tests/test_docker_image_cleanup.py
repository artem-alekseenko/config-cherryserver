import importlib.util
import json
import pathlib
import tempfile
import types
import unittest

PATH = pathlib.Path(__file__).parents[1] / "roles/docker/files/docker-image-cleanup.py"
spec = importlib.util.spec_from_file_location("cleanup", PATH)
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)
DAY = 86400


def sha(char):
    return "sha256:" + char * 64


class CleanupTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name)
        self.state = self.root / "state.json"
        self.release = self.root / "release"
        self.release.mkdir()
        (self.release / "current.json").write_text(json.dumps({"image": "lewo@" + sha("c")}))
        (self.release / "previous.json").write_text(json.dumps({"image": "lewo@" + sha("b")}))
        self.images = {
            sha("1"): (["grafana:1"], []),
            sha("2"): (["grafana:2"], []),
            sha("3"): ([], ["registry/lewo@" + sha("b")]),
            sha("4"): ([], ["registry:5000/minio-client@" + sha("d")]),
        }
        self.used = {sha("2")}
        self.refuse = False
        self.now = 1000 * DAY
        real_docker, real_time = cleanup.docker, cleanup.time
        self.addCleanup(setattr, cleanup, "docker", real_docker)
        self.addCleanup(setattr, cleanup, "time", real_time)
        cleanup.docker = self.docker
        cleanup.time = types.SimpleNamespace(time=lambda: self.now)

    def docker(self, *args, check=True):
        def answer(out="", code=0):
            return types.SimpleNamespace(stdout=out, stderr="refused" if code else "", returncode=code)
        kind, action, rest = args[0], args[1], args[2:]
        if (kind, action) == ("image", "ls"):
            return answer("\n".join(self.images))
        if (kind, action) == ("container", "ls"):
            return answer("\n".join("c" + image for image in self.used))
        if (kind, action) == ("container", "inspect"):
            return answer(json.dumps([{"Image": item[1:]} for item in rest]))
        if (kind, action) == ("image", "inspect"):
            if any(item not in self.images for item in rest):
                return answer(code=1)
            return answer(json.dumps([
                {"Id": item, "RepoTags": self.images[item][0], "RepoDigests": self.images[item][1]}
                for item in rest]))
        self.assertEqual((kind, action), ("image", "rm"))
        self.assertNotIn("--force", rest)
        if self.refuse:
            return answer(code=1)
        self.images = {k: v for k, v in self.images.items() if not set(rest) & set(v[0] + v[1] + [k])}
        return answer()

    def run_script(self, *extra):
        return cleanup.main(["--days", "30", "--state", str(self.state), "--release-dir",
                             str(self.release), "--keep-repository", "registry:5000/minio-client", *extra])

    def test_first_run_only_records(self):
        self.assertEqual(self.run_script(), 0)
        self.assertEqual(len(self.images), 4)
        self.assertEqual(list(json.loads(self.state.read_text())), [sha("1")])

    def test_removes_only_unprotected_image_after_the_period(self):
        self.run_script()
        self.now += 29 * DAY
        self.run_script()
        self.assertIn(sha("1"), self.images)
        self.now += 2 * DAY
        self.assertEqual(self.run_script(), 0)
        self.assertEqual(set(self.images), {sha("2"), sha("3"), sha("4")})

    def test_use_restarts_the_period(self):
        self.run_script()
        self.used.add(sha("1"))
        self.now += 20 * DAY
        self.run_script()
        self.used.discard(sha("1"))
        self.now += 20 * DAY
        self.run_script()
        self.assertIn(sha("1"), self.images)

    def test_dry_run_changes_nothing(self):
        self.run_script()
        before = self.state.read_text()
        self.now += 40 * DAY
        self.run_script("--dry-run")
        self.assertEqual((len(self.images), self.state.read_text()), (4, before))

    def test_unknown_rollback_image_stops_the_run(self):
        self.run_script()
        self.now += 40 * DAY
        (self.release / "previous.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.run_script()
        (self.release / "previous.json").unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_script()
        self.assertEqual(len(self.images), 4)

    def test_refused_image_is_reported_and_kept(self):
        self.run_script()
        self.now += 40 * DAY
        self.refuse = True
        self.assertEqual(self.run_script(), 1)
        self.assertIn(sha("1"), json.loads(self.state.read_text()))


if __name__ == "__main__":
    unittest.main()
