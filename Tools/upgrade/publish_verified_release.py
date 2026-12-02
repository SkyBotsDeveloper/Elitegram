"""Publish only the verified bundle from the protected release job."""

from pathlib import Path
import json
import os
import subprocess
import sys
from time import sleep

from stage_release_site import load_manifest, sha256, validate_manifest
from validate import require


REPOSITORY = "SkyBotsDeveloper/Elitegram"
API = f"repos/{REPOSITORY}"
LIVE_MANIFEST = "https://skybotsdeveloper.github.io/Elitegram/updates/android.json"


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE).strip()


def api(path):
    return json.loads(command("gh", "api", f"{API}/{path}"))


def verify_release(release, tag, head, hashes):
    require(release.get("tag_name") == tag and release.get("target_commitish") == head
            and release.get("prerelease") is False, "Release source or status differs from the approved bundle")
    assets = release.get("assets", [])
    require(len(assets) == len(hashes)
            and all(asset.get("state") == "uploaded" for asset in assets)
            and {asset.get("name"): asset.get("digest") for asset in assets} == hashes,
            "Uploaded asset names or digests differ from the approved bundle")


def matching_release(tag):
    try:
        result = json.loads(command("gh", "release", "view", tag, "--repo", REPOSITORY,
                                    "--json", "tagName,targetCommitish,isDraft,isPrerelease,assets"))
    except subprocess.CalledProcessError as error:
        if error.returncode == 1 and (error.stderr or "").strip() == "release not found":
            return None
        raise
    return {
        "tag_name": result["tagName"], "target_commitish": result["targetCommitish"],
        "draft": result["isDraft"], "prerelease": result["isPrerelease"], "assets": result["assets"],
    }


def publish(bundle, head, recovery_commit=None):
    release_commit = recovery_commit or head
    require(os.environ["GITHUB_REPOSITORY"] == REPOSITORY
            and os.environ["GITHUB_REF"] == "refs/heads/main", "Only Elitegram main may publish")
    require(api("pages")["build_type"] == "workflow",
            "Configure GitHub Pages to deploy Actions artifacts before creating a release")

    candidate, apk = load_manifest(bundle / "android.json")
    sites = ("--proto", "=https", "--fail", "--silent", "--show-error", "--max-time", "30")
    live, _ = validate_manifest(json.loads(command("curl", *sites, LIVE_MANIFEST)))
    require(candidate["versionCode"] > live["versionCode"] or candidate == live,
            "The public updater has a newer version or a different release with the same code")
    require(api("branches/main")["commit"]["sha"] == head, "The reviewed main commit has changed")

    version = candidate["versionName"]
    tag = f"v{version}"
    hashes = {name: f"sha256:{sha256(bundle / name)}" for name in (apk, "SHA256SUMS.txt", "android.json")}
    require(hashes[apk] == f"sha256:{candidate['sha256']}" and
            (bundle / "SHA256SUMS.txt").read_text(encoding="ascii") == f"{candidate['sha256']}  {apk}\n",
            "Local release APK or checksum differs from the manifest")

    tag_path = f"refs/tags/{tag}"
    remote_tag = command("git", "ls-remote", "--refs", "origin", tag_path)
    require(remote_tag in ("", f"{release_commit}\t{tag_path}"), "The release tag points at a different commit")
    release = matching_release(tag)
    if release is None:
        require(recovery_commit is None, "The existing approved draft was not found; recovery will not create a release")
        require(candidate != live and not remote_tag, "A live manifest or tag already exists without its release")
        command("gh", "release", "create", tag, *map(str, (bundle / name for name in hashes)),
                "--repo", REPOSITORY, "--draft", "--target", release_commit, "--title", f"Elitegram {version}",
                "--notes-file", str(bundle / "RELEASE_NOTES.md"))
        for delay in (0, 1, 2, 4):
            if delay:
                sleep(delay)
            release = matching_release(tag)
            if release is not None:
                break
        require(release is not None, "The newly created draft is not visible; inspect it before retrying")

    # An incomplete or conflicting upload remains a draft for review.
    verify_release(release, tag, release_commit, hashes)
    if release["draft"]:
        require(api("branches/main")["commit"]["sha"] == head, "The reviewed main commit has changed")
        command("gh", "release", "edit", tag, "--repo", REPOSITORY, "--draft=false", "--latest")

    release = api(f"releases/tags/{tag}")
    require(release["draft"] is False and api(f"git/ref/{tag_path[5:]}")["object"]["sha"] == release_commit,
            "Public tag or release does not match the approved commit")
    verify_release(release, tag, release_commit, hashes)
    print(f"Verified GitHub release {tag} and all published assets.")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 4) or (len(sys.argv) == 4 and sys.argv[2] != "--recover-existing"):
        raise SystemExit("Usage: publish_verified_release.py BUNDLE [--recover-existing SIGNED_COMMIT]")
    publish(Path(sys.argv[1]), os.environ["GITHUB_SHA"], sys.argv[3] if len(sys.argv) == 4 else None)
