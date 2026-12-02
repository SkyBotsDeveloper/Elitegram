"""Promote a smoke-tested upstream patch as a protected same-repository PR."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from validate import require


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE).strip()


def raw_command(*args):
    return subprocess.check_output(args, stderr=subprocess.PIPE)


def load(directory, base):
    metadata_path = directory / "candidate.json"
    patch_path = directory / "candidate.patch"
    require(metadata_path.is_file() and patch_path.is_file(), "Candidate artifact is incomplete")
    metadata = json.loads(metadata_path.read_text(encoding="ascii"))
    version = metadata.get("versionName", "")
    revision = metadata.get("upstreamCommit", "")
    tree = metadata.get("candidateTree", "")
    code = metadata.get("versionCode")
    require(bool(re.fullmatch(r"\d+\.\d+\.\d+", version)), "Candidate version is invalid")
    require(isinstance(code, int) and code > 0, "Candidate version code is invalid")
    require(bool(re.fullmatch(r"[0-9a-f]{40}", revision)), "Candidate upstream commit is invalid")
    require(bool(re.fullmatch(r"[0-9a-f]{40}", tree)), "Candidate tree is invalid")
    require(revision != base, "Candidate does not advance the upstream pin")
    return metadata, patch_path


def promote(directory, base, repository, dry_run=False):
    require(repository == "SkyBotsDeveloper/Elitegram", "Candidate promotion is restricted to the official repository")
    require(bool(re.fullmatch(r"[0-9a-f]{40}", base)), "Base commit is invalid")
    metadata, patch_path = load(directory, base)
    command("git", "fetch", "origin", "main")
    require(command("git", "rev-parse", "FETCH_HEAD") == base, "Protected main changed during candidate validation")
    command("git", "apply", "--check", "--binary", str(patch_path))
    if dry_run:
        print(f"Dry run passed: Telegram {metadata['versionName']} ({metadata['upstreamCommit'][:12]}) is ready for a protected PR.")
        return

    version = metadata["versionName"]
    revision = metadata["upstreamCommit"]
    branch = f"upgrade/telegram-{version}-{revision[:8]}"
    existing = json.loads(command("gh", "pr", "list", "--repo", repository, "--state", "all",
                                  "--head", branch, "--json", "number,state,url"))
    require(len(existing) <= 1, "Multiple PRs exist for this candidate; inspect them before retrying")
    if existing and existing[0]["state"] == "MERGED":
        print(f"Candidate already merged: {existing[0]['url']}")
        return
    require(not existing or existing[0]["state"] == "OPEN",
            "A previous candidate PR was closed; inspect it before retrying")

    branch_ref = f"refs/heads/{branch}"
    remote_ref = command("git", "ls-remote", "--heads", "origin", branch_ref)
    if remote_ref:
        fields = remote_ref.split()
        require(len(fields) == 2 and fields[1] == branch_ref, "Candidate branch lookup was ambiguous")
        command("git", "fetch", "origin", branch_ref)
        remote_sha = command("git", "rev-parse", "FETCH_HEAD")
        require(remote_sha == fields[0], "Candidate branch changed while being checked")
        require(command("git", "show", "-s", "--format=%P", remote_sha) == f"{base} {revision}",
                "Existing candidate branch has different merge parents")
        require(raw_command("git", "diff", "--binary", base, remote_sha) == patch_path.read_bytes(),
                "Existing candidate branch differs from the tested patch")
        remote_upstream = command("git", "show", f"{remote_sha}:Tools/upgrade/upstream.txt").strip()
        remote_props = command("git", "show", f"{remote_sha}:gradle.properties")
        require(remote_upstream == revision, "Existing candidate branch has a different upstream pin")
        require(re.search(rf"^APP_VERSION_NAME={re.escape(version)}$", remote_props, re.M) is not None and
                re.search(rf"^APP_VERSION_CODE={metadata['versionCode']}$", remote_props, re.M) is not None,
                "Existing candidate branch has different version metadata")
    if existing:
        require(remote_ref, "Open candidate PR has no remote branch")
        print(f"Reusing candidate PR: {existing[0]['url']}")
        return

    if not remote_ref:
        command("git", "switch", "-c", branch, base)
        command("git", "apply", "--index", "--binary", str(patch_path))
        upstream = Path("Tools/upgrade/upstream.txt").read_text(encoding="ascii").strip()
        require(upstream == revision, "Candidate patch does not contain its declared upstream pin")
        properties = Path("gradle.properties").read_text(encoding="utf-8")
        require(re.search(rf"^APP_VERSION_NAME={re.escape(version)}$", properties, re.M) is not None,
                "Candidate patch version differs from its metadata")
        require(re.search(rf"^APP_VERSION_CODE={metadata['versionCode']}$", properties, re.M) is not None,
                "Candidate patch version code differs from its metadata")
        command("git", "diff", "--cached", "--check")
        command("git", "config", "user.name", "elitegram-upgrade")
        command("git", "config", "user.email", "elitegram-upgrade@users.noreply.github.com")
        command("git", "fetch", "--no-tags", "https://github.com/TelegramMessenger/Telegram-Android.git",
                "refs/heads/master")
        command("git", "merge-base", "--is-ancestor", revision, "FETCH_HEAD")
        tree = command("git", "write-tree")
        require(tree == metadata["candidateTree"], "Candidate tree differs from the tested tree")
        merge = command("git", "commit-tree", tree, "-p", base, "-p", revision,
                        "-m", f"Integrate official Telegram Android {version}")
        command("git", "push", "origin", f"{merge}:{branch_ref}")

    body = (f"Automated Telegram Android {version} candidate.\n\n"
            f"- Upstream commit: `{revision}`\n"
            f"- Version code: `{metadata['versionCode']}`\n"
            f"- Debug build and API 33 smoke test passed before promotion.\n"
            "- Secretless `Android PR Validation` and the protected main rules must pass before merge.\n"
            "- Production signing and release remain separate main-branch gates.\n")
    body_path = Path(os.environ.get("RUNNER_TEMP", ".")) / "telegram-candidate-pr.md"
    body_path.write_text(body, encoding="utf-8")
    url = command("gh", "pr", "create", "--repo", repository, "--base", "main", "--head", branch,
                  "--title", f"Integrate Telegram Android {version}", "--body-file", str(body_path))
    print(f"Opened protected candidate PR: {url}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("base")
    parser.add_argument("repository")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    promote(args.directory, args.base, args.repository, args.dry_run)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        print(error.stderr or error, file=sys.stderr)
        raise SystemExit(error.returncode or 1)
