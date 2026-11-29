"""Fail closed on source invariants and signed release metadata."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter

APP = "com.skybotsdeveloper.elitegram"
RELEASES = "https://github.com/SkyBotsDeveloper/Elitegram/releases"
JAVA = "TMessagesProj/src/main/java/org/telegram/"
WIRE = "TMessagesProj/jni/"
RES = "TMessagesProj/src/main/res/values/strings.xml"
SIGNING_TRUST = JAVA + "messenger/ElitegramUpdateTrust.java"
CERT = re.search(r'PRODUCTION_CERT_SHA256 = "([0-9a-f]{64})"', (Path(__file__).resolve().parents[2] / SIGNING_TRUST).read_text(encoding="utf-8"))[1]


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def read(root, name):
    return (root / name).read_text(encoding="utf-8")


def property_value(root, key):
    return re.search(rf"^{key}=(.+)$", read(root, "gradle.properties"), re.M)[1]


def apk_version(root):
    gradle = read(root, "TMessagesProj_App/build.gradle")
    require(re.search(r"\bafat\s*\{[^}]*\}\s*abiVersionCode\s*=\s*9\b", gradle, re.S)
            or re.search(r"\bafat\s*\{[\s\S]{0,1200}?abiVersionCode\s*=\s*9\b", gradle),
            "Canonical afat variant suffix changed")
    require("defaultConfig.versionCode * 10 + variant.productFlavors.get(0).abiVersionCode" in gradle,
            "Version code scheme changed")
    return int(property_value(root, "APP_VERSION_CODE")) * 10 + 9


def source(root, baseline, version, code):
    require(property_value(root, "APP_PACKAGE") == APP, "Elitegram package changed")
    require(property_value(root, "APP_VERSION_NAME") == version
            and property_value(root, "APP_VERSION_CODE") == code, "Version properties need reconciliation")
    old_code = apk_version(baseline)
    require(apk_version(root) >= old_code, "Version code rollback")
    if version != property_value(baseline, "APP_VERSION_NAME"):
        require(apk_version(root) > old_code, "New version needs a higher APK code")
    hooks = {
        "messenger/UserConfig.java": [r"MAX_ACCOUNT_COUNT\s*=\s*100\b", "isValidAccountIndex"],
        "tgnet/ConnectionsManager.java": ["UserConfig.MAX_ACCOUNT_COUNT", "shouldSuppressReadReceipt",
                                         "shouldSuppressStoryView", "onReplyMessageCompleted"],
        "messenger/MessagesController.java": ["DeletedMessagesArchive.getInstance", "mergeIntoHistory",
                                               "shouldHideTyping", "emptyMessagesMedia"],
        "messenger/DeletedMessagesArchive.java": ["DATABASE_VERSION = 1", "hasPositivePeerProtection"],
        "messenger/DeletedMessagesArchivePolicy.java": ["if \\(protectedPeer\\)", "ttl_or_view_once"],
        "messenger/voip/VoIPService.java": ["isNoMicBlink", "stopSelectedAudioPlayback"],
        "ui/LaunchActivity.java": ["ElitegramUpdateChecker.check", "canShowElitegramUpdate"],
        "ui/MainTabsActivity.java": ["ElitegramUpdateBanner", "didEndCall"],
        "ui/DialogsActivity.java": ["new ElitegramPromoBanner"],
        "ui/ProfileActivity.java": ["ModConfig.getDC"],
        "ui/SettingsActivity.java": ["new ElitegramFeaturesActivity"],
    }
    for name, markers in hooks.items():
        content = read(root, JAVA + name)
        for marker in markers:
            require(re.search(marker, content), f"Review missing hook {name}: {marker}")
    audio = read(root, "TMessagesProj/src/main/java/org/webrtc/voiceengine/WebRtcAudioRecord.java")
    for marker in ("VoiceEffectsProcessor", "ModConfig"):
        require(marker in audio, f"Capture hook missing: {marker}")
    require(re.search(r"#define\s+MAX_ACCOUNT_COUNT\s+100\b", read(root, WIRE + "tgnet/Defines.h")),
            "Native capacity changed")
    require("MAX_ACCOUNT_COUNT" in read(root, WIRE + "tgnet/ConnectionsManager.cpp"),
            "Native slot guard missing")
    for name, pattern in {
        JAVA + "messenger/MessagesStorage.java": r"LAST_DB_VERSION\s*=\s*(\d+)",
        JAVA + "tgnet/TLRPC.java": r"class TL_message extends Message \{\s+public static final int constructor = (0x[0-9a-f]+)",
    }.items():
        before, after = (re.search(pattern, read(tree, name)) for tree in (baseline, root))
        require(before and after and before[1] == after[1],
                f"Review data compatibility for {name} before approving this candidate")
    for name in ("DeletedMessagesArchive.java", "DeletedMessagesArchivePolicy.java"):
        path = JAVA + "messenger/" + name
        require(read(root, path) == read(baseline, path), f"Review archive schema or eligibility changes in {path}")
    for name in ("messenger/MessagesController.java", "ui/ChatActivity.java", "ui/PhotoViewer.java",
                 "ui/Stories/PeerStoriesView.java"):
        require(not re.search(r"SharedConfig\.(?:isAllowRestrictedGroupScreenshot|isSaveViewOnceMedia|isDownloadRestrictedStories)\(",
                              read(root, JAVA + name)), f"Protected-content override restored in {name}")
    counts = lambda tree: Counter(e.attrib["name"] for e in ET.parse(tree / RES).getroot() if "name" in e.attrib)
    before, after = counts(baseline), counts(root)
    require(not [key for key, count in after.items() if count > max(1, before[key])],
            "New duplicate default resource keys")
    required = {key for key in before if key.startswith("Elitegram")}
    require(required <= after.keys(), "Elitegram string resource missing")
    print("Source invariants passed; Android build and runtime checks are separate gates.")


def signed(root, apk, output, sdk_tools):
    with zipfile.ZipFile(apk) as archive:
        require(archive.testzip() is None and "AndroidManifest.xml" in archive.namelist(),
                "APK ZIP integrity failed")
    signer = subprocess.check_output(["java", "-jar", str(sdk_tools / "lib/apksigner.jar"),
                                      "verify", "--print-certs", str(apk)], text=True)
    digests = re.findall(r"Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})", signer)
    require([digest.lower() for digest in digests] == [CERT], "Production APK signer differs from the pinned Elitegram release certificate")
    aapt = sdk_tools / ("aapt.exe" if sys.platform == "win32" else "aapt")
    badging = subprocess.check_output([str(aapt), "dump", "badging", str(apk)], text=True)
    require(not re.search(r"^application-debuggable\b", badging, re.M), "Debuggable APK cannot be released")
    version = property_value(root, "APP_VERSION_NAME")
    match = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging, re.M)
    require(match and match.groups() == (APP, str(apk_version(root)), version), "APK metadata mismatch")
    minimum = re.search(r"^sdkVersion:'(\d+)'", badging, re.M)
    require(minimum, "APK minSdk missing")
    native = re.search(r"^native-code:(.*)$", badging, re.M)
    require(native and all(f"'{abi}'" in native[1] for abi in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")),
            "Canonical APK is missing supported native architectures")
    current = json.loads(read(root, "docs/updates/android.json"))
    require(current["versionCode"] < int(match[2]), "APK code must increase")
    tag = f"v{version}"
    asset = f"Elitegram-{tag}.apk"
    with apk.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copyfile(apk, output / asset)
    (output / "android.json").write_text(json.dumps(dict(
        packageName=APP, versionName=version, versionCode=int(match[2]), minSdk=int(minimum[1]),
        releaseUrl=f"{RELEASES}/tag/{tag}", apkUrl=f"{RELEASES}/download/{tag}/{asset}", sha256=digest
    ), indent=2) + "\n", encoding="utf-8")
    (output / "SHA256SUMS.txt").write_text(f"{digest}  {asset}\n", encoding="ascii")
    notes = f"# Elitegram {version}\n\nAndroid API {minimum[1]} or newer. Universal APK version code `{match[2]}`.\n"
    if current["versionCode"] < 73469 <= int(match[2]):
        migration = root / "Tools/upgrade/SIGNING-MIGRATION.md"
        if migration.exists():
            notes += "\n" + migration.read_text(encoding="utf-8").split("\n", 1)[1]
    notes += f"\nAPK SHA-256: `{digest}`\n"
    (output / "RELEASE_NOTES.md").write_text(notes, encoding="utf-8")
    print(f"Prepared {asset} with verified pinned signer and code {match[2]}.")


if __name__ == "__main__":
    mode, root, *args = sys.argv[1:]
    if mode == "source":
        source(Path(root), Path(args[0]), *args[1:])
    elif mode == "signed":
        signed(Path(root), *map(Path, args))
    else:
        raise SystemExit("Expected source or signed")
