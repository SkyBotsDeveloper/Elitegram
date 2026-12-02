"""Nonpublishing tests for the upstream candidate promotion guard."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import promote_candidate as promotion


class PromoteCandidateTest(unittest.TestCase):
    base = "a" * 40
    upstream = "b" * 40

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bundle = Path(temp.name)
        (self.bundle / "candidate.patch").write_bytes(b"test-only patch")
        (self.bundle / "candidate.json").write_text(json.dumps({
            "versionName": "13.5.0", "versionCode": 73729,
            "upstreamCommit": self.upstream, "candidateCommit": "c" * 40,
        }), encoding="ascii")

    def test_dry_run_checks_main_and_patch_without_push_or_pr(self):
        calls = []

        def fake(*args):
            calls.append(args)
            if args == ("git", "rev-parse", "FETCH_HEAD"):
                return self.base
            return ""

        with patch.object(promotion, "command", fake):
            promotion.promote(self.bundle, self.base, "SkyBotsDeveloper/Elitegram", dry_run=True)
        self.assertIn(("git", "apply", "--check", "--binary", str(self.bundle / "candidate.patch")), calls)
        self.assertFalse(any(args[:2] == ("gh", "pr") or args[:2] == ("git", "push") for args in calls))

    def test_wrong_repository_is_rejected_before_git_access(self):
        with patch.object(promotion, "command") as call:
            with self.assertRaisesRegex(SystemExit, "official repository"):
                promotion.promote(self.bundle, self.base, "attacker/fork", dry_run=True)
        call.assert_not_called()

    def test_stale_main_is_rejected_before_patch_application(self):
        calls = []

        def fake(*args):
            calls.append(args)
            if args == ("git", "rev-parse", "FETCH_HEAD"):
                return self.base
            return ""

        with patch.object(promotion, "command", fake):
            with self.assertRaisesRegex(SystemExit, "main changed"):
                promotion.promote(self.bundle, "d" * 40, "SkyBotsDeveloper/Elitegram", dry_run=True)
        self.assertFalse(any(args[:2] == ("git", "apply") for args in calls))

    def test_invalid_candidate_revision_is_rejected(self):
        metadata = json.loads((self.bundle / "candidate.json").read_text(encoding="ascii"))
        metadata["upstreamCommit"] = "not-a-commit"
        (self.bundle / "candidate.json").write_text(json.dumps(metadata), encoding="ascii")
        with self.assertRaisesRegex(SystemExit, "upstream commit is invalid"):
            promotion.load(self.bundle, self.base)


if __name__ == "__main__":
    unittest.main()
