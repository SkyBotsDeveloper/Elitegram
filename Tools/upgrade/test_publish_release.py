"""Nonpublishing tests for the protected GitHub release handoff."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import publish_verified_release as publisher
from stage_release_site import sha256
from validate import RELEASES


class PublishTest(unittest.TestCase):
    head = "a" * 40
    tag = "v13.4.0"
    apk = "Elitegram-v13.4.0.apk"

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bundle = Path(tmp.name)
        (self.bundle / self.apk).write_bytes(b"test-only, not an installable APK")
        digest = sha256(self.bundle / self.apk)
        self.candidate = {
            "packageName": "com.skybotsdeveloper.elitegram",
            "versionName": "13.4.0",
            "versionCode": 73719,
            "minSdk": 23,
            "sha256": digest,
            "releaseUrl": f"{RELEASES}/tag/{self.tag}",
            "apkUrl": f"{RELEASES}/download/{self.tag}/{self.apk}",
        }
        self.live = dict(self.candidate, versionName="13.3.2", versionCode=73479, sha256="1" * 64)
        for key in ("releaseUrl", "apkUrl"):
            self.live[key] = self.live[key].replace("13.4.0", "13.3.2")
        (self.bundle / "android.json").write_text(json.dumps(self.candidate), encoding="utf-8")
        (self.bundle / "SHA256SUMS.txt").write_text(f"{digest}  {self.apk}\n", encoding="ascii")
        (self.bundle / "RELEASE_NOTES.md").write_text("Test fixture\n", encoding="utf-8")
        self.generated = {
            "tag_name": self.tag, "target_commitish": self.head, "draft": True, "prerelease": False,
            "assets": [{"name": name, "state": "uploaded", "digest": f"sha256:{sha256(self.bundle / name)}"}
                       for name in (self.apk, "SHA256SUMS.txt", "android.json")],
        }
        self.remote_tag = ""
        self.release = None
        self.mode = "workflow"
        self.branch = self.head
        self.writes = []
        patcher = patch.dict(publisher.os.environ, {
            "GITHUB_REPOSITORY": publisher.REPOSITORY, "GITHUB_REF": "refs/heads/main"
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(publisher, "command", self.command)
        patcher.start()
        self.addCleanup(patcher.stop)

    def command(self, *args):
        if args[0] == "curl":
            return json.dumps(self.live)
        if args[0] == "git":
            return self.remote_tag
        if args[:2] == ("gh", "api"):
            path = args[-1].removeprefix(f"{publisher.API}/")
            if path == "pages":
                return json.dumps({"build_type": self.mode})
            if path == "branches/main":
                return json.dumps({"commit": {"sha": self.branch}})
            if path == "releases?per_page=100":
                return json.dumps([[self.release] if self.release else []])
            if path == f"git/ref/tags/{self.tag}":
                return json.dumps({"object": {"sha": self.head}})
            if path == f"releases/tags/{self.tag}":
                return json.dumps(self.release)
        if args[:3] == ("gh", "release", "create"):
            self.assertIn("--draft", args)
            self.writes.append("create draft")
            self.release = self.generated
            return ""
        if args[:3] == ("gh", "release", "edit"):
            self.assertIn("--draft=false", args)
            self.writes.append("publish draft")
            self.release["draft"] = False
            return ""
        self.fail(f"Unexpected call: {args}")

    def test_publish_only_after_verified_draft(self):
        publisher.publish(self.bundle, self.head)
        self.assertEqual(self.writes, ["create draft", "publish draft"])

    def test_wrong_uploaded_digest_keeps_release_in_draft(self):
        self.generated["assets"][0]["digest"] = f"sha256:{'0' * 64}"
        with self.assertRaisesRegex(SystemExit, "Uploaded asset"):
            publisher.publish(self.bundle, self.head)
        self.assertEqual(self.writes, ["create draft"])
        self.assertTrue(self.release["draft"])

    def test_legacy_pages_stops_before_creating_a_release(self):
        self.mode = "legacy"
        with self.assertRaisesRegex(SystemExit, "before creating a release"):
            publisher.publish(self.bundle, self.head)
        self.assertFalse(self.writes)

    def test_stale_source_stops_before_creating_a_release(self):
        self.branch = "b" * 40
        with self.assertRaisesRegex(SystemExit, "commit has changed"):
            publisher.publish(self.bundle, self.head)
        self.assertFalse(self.writes)

    def test_published_matching_release_is_reused_for_deployment(self):
        self.release = dict(self.generated, draft=False)
        self.remote_tag = f"{self.head}\trefs/tags/{self.tag}"
        self.live = self.candidate
        publisher.publish(self.bundle, self.head)
        self.assertFalse(self.writes)


if __name__ == "__main__":
    unittest.main()
