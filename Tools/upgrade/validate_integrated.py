"""Check an integrated tree against the source of the public updater release."""

from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from stage_release_site import load_manifest
from validate import JAVA, RES, apk_version, property_value, require, source


def validate_integrated(root, manifest_path, require_newer=False):
    published, _ = load_manifest(manifest_path)
    if require_newer:
        require(apk_version(root) > published["versionCode"], "No newer version to sign")
    tag = f"refs/tags/v{published['versionName']}^{{commit}}"

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    upstream = (root / "Tools/upgrade/upstream.txt").read_text(encoding="utf-8").strip()
    require(re.fullmatch(r"[0-9a-f]{40}", upstream), "Invalid integrated upstream revision")
    git("merge-base", "--is-ancestor", upstream, "HEAD")
    baseline = git("rev-parse", "--verify", tag).decode().strip()
    git("merge-base", "--is-ancestor", baseline, "HEAD")

    version_code_plugin = "buildSrc/src/main/kotlin/org/telegram/plugin/TelegramBuildAppPlugin.kt"
    paths = [
        "gradle.properties", "TMessagesProj_App/build.gradle", RES, version_code_plugin,
        JAVA + "tgnet/TLRPC.java",
        *(JAVA + "messenger/" + name for name in (
            "MessagesStorage.java", "DatabaseMigrationHelper.java",
            "DeletedMessagesArchive.java", "DeletedMessagesArchivePolicy.java",
            "ElitegramUpdateTrust.java", "ElitegramUpdateChecker.java", "ElitegramUpdateDownload.java",
        )),
    ]
    with TemporaryDirectory(prefix="elitegram-published-source-") as directory:
        reference = Path(directory)
        for name in paths:
            destination = reference / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(git("show", f"{baseline}:{name}"))
        require(apk_version(reference) == published["versionCode"]
                and property_value(reference, "APP_VERSION_NAME") == published["versionName"],
                "The published tag does not match the public updater version")
        source(root, reference, property_value(root, "APP_VERSION_NAME"),
               property_value(root, "APP_VERSION_CODE"))


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or (len(sys.argv) == 4 and sys.argv[3] != "--require-newer"):
        raise SystemExit("Usage: validate_integrated.py SOURCE PUBLISHED_MANIFEST [--require-newer]")
    validate_integrated(Path(sys.argv[1]), Path(sys.argv[2]), len(sys.argv) == 4)
