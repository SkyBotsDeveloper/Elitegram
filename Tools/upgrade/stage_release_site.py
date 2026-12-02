"""Prepare a Pages artifact from the verified production release bundle."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

from validate import APP, RELEASES, require


MANIFEST = Path("updates/android.json")


def load_manifest(path):
    return validate_manifest(json.loads(path.read_text(encoding="utf-8")))


def validate_manifest(data):
    require(isinstance(data, dict), "Release manifest must be a JSON object")
    version = data.get("versionName")
    code = data.get("versionCode")
    sdk = data.get("minSdk")
    digest = data.get("sha256")
    require(isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version),
            "Invalid release version")
    require(type(code) is int and 0 < code <= 2_100_000_000, "Invalid Android version code")
    require(type(sdk) is int and sdk > 0, "Invalid Android minimum SDK")
    require(isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest), "Invalid SHA-256")
    tag = f"v{version}"
    asset = f"Elitegram-{tag}.apk"
    require(data.get("packageName") == APP
            and data.get("apkUrl") == f"{RELEASES}/download/{tag}/{asset}"
            and data.get("releaseUrl") == f"{RELEASES}/tag/{tag}",
            "Release package or official URL mismatch")
    return data, asset


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stage(docs, bundle, output):
    current, _ = load_manifest(docs / MANIFEST)
    candidate, apk_name = load_manifest(bundle / "android.json")
    code = candidate["versionCode"]
    require(code > current["versionCode"] or candidate == current,
            "Release would downgrade or replace the published version code")
    require(list(bundle.glob("*.apk")) == [bundle / apk_name], "Release APK name or count mismatch")
    digest = candidate["sha256"]
    require(sha256(bundle / apk_name) == digest, "Release APK SHA-256 differs from the manifest")
    sums = (bundle / "SHA256SUMS.txt").read_text(encoding="ascii")
    require(sums == f"{digest}  {apk_name}\n", "Published checksum file differs from the manifest")

    page = (docs / "index.html").read_text(encoding="utf-8")
    require("One-time signing migration:" in page, "Signing migration warning is missing")
    fields = (
        (r"(<span data-release-version>)[^<]*(</span>)", candidate["versionName"], 2),
        (r'(data-release-apk href=")[^"]*(")', candidate["apkUrl"], 2),
        (r"(<code data-release-hash>)[^<]*(</code>)", digest, 1),
        (r'(data-release-notes href=")[^"]*(")', candidate["releaseUrl"], 1),
    )
    for pattern, value, expected in fields:
        page, count = re.subn(pattern, lambda match: match[1] + value + match[2], page)
        require(count == expected, f"Unexpected website release markup: expected {expected} matching fields")

    require(not output.exists() and not output.resolve().is_relative_to(docs.resolve()),
            "Choose a new output directory outside the website source")
    shutil.copytree(docs, output)
    (output / "index.html").write_text(page, encoding="utf-8", newline="\n")
    shutil.copyfile(bundle / "android.json", output / MANIFEST)
    print(f"Staged website and updater manifest for Elitegram {candidate['versionName']} ({code}).")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: stage_release_site.py DOCS VERIFIED_RELEASE OUTPUT")
    stage(*map(Path, sys.argv[1:]))
