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
    if "defaultConfig.versionCode * 10 + variant.productFlavors.get(0).abiVersionCode" not in gradle:
        plugin = read(root, "buildSrc/src/main/kotlin/org/telegram/plugin/TelegramBuildAppPlugin.kt")
        require(re.search(r'"afat"\s+to\s+9\b', plugin)
                and "ABI_VERSION_CODES[flavor]" in plugin
                and "output.versionCode.set(baseVersionCode * 10 + abiVersionCode)" in plugin,
                "Canonical afat plugin version code scheme changed")
    else:
        require(re.search(r"\bafat\s*\{[\s\S]{0,1200}?abiVersionCode\s*=\s*9\b", gradle)
                and "defaultConfig.versionCode * 10 + variant.productFlavors.get(0).abiVersionCode" in gradle,
                "Canonical afat version code scheme changed")
    return int(property_value(root, "APP_VERSION_CODE")) * 10 + 9


def database_version(root):
    match = re.search(r"LAST_DB_VERSION\s*=\s*(\d+)",
                      read(root, JAVA + "messenger/MessagesStorage.java"))
    require(match, "MessagesStorage database version is missing")
    return int(match[1])


def database_migration_blocks(source):
    blocks = {}
    pattern = re.compile(r"\bif\s*\(\s*version\s*==\s*(\d+)\s*\)\s*\{")
    for match in pattern.finditer(source):
        depth = 0
        quote = None
        escaped = False
        line_comment = False
        block_comment = False
        end = None
        for index in range(match.end() - 1, len(source)):
            char = source[index]
            following = source[index + 1] if index + 1 < len(source) else ""
            if line_comment:
                if char == "\n":
                    line_comment = False
                continue
            if block_comment:
                if char == "*" and following == "/":
                    block_comment = False
                continue
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
                continue
            if char == "/" and following == "/":
                line_comment = True
                continue
            if char == "/" and following == "*":
                block_comment = True
                continue
            if char in ('"', "'"):
                quote = char
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
        require(end is not None, "Unbalanced Telegram database migration block")
        version = int(match[1])
        require(version not in blocks, f"Duplicate database migration block {version}")
        blocks[version] = source[match.start():end]
    return blocks


def additive_database_migration(block, version):
    body_start = block.index("{") + 1
    body = block[body_start:-1]
    statement = re.compile(r'database\.executeFast\("([^"\\]*(?:\\.[^"\\]*)*)"\)'
                           r"\.stepThis\(\)\.dispose\(\);")
    statements = list(statement.finditer(body))
    remainder = statement.sub("", body)
    remainder = re.sub(r"/\*.*?\*/|//[^\n]*", "", remainder, flags=re.S)
    assignment = re.fullmatch(r"\s*version\s*=\s*(\d+)\s*;\s*", remainder)
    require(assignment and int(assignment[1]) == version + 1,
            f"Database migration {version} has nontrivial or nonsequential logic")
    sql = [" ".join(match[1].replace(r"\"", '"').split()).rstrip(";") for match in statements]
    pragmas = [re.fullmatch(r"PRAGMA user_version\s*=\s*(\d+)", item, re.I) for item in sql]
    require(sum(item is not None for item in pragmas) == 1
            and next(item for item in pragmas if item is not None)[1] == str(version + 1),
            f"Database migration {version} does not advance user_version exactly once")
    for item, pragma in zip(sql, pragmas):
        if pragma:
            continue
        safe = (re.fullmatch(r"CREATE TABLE IF NOT EXISTS [A-Za-z_]\w*\s*\(.+\)", item, re.I)
                or re.fullmatch(r"CREATE INDEX IF NOT EXISTS [A-Za-z_]\w* ON [A-Za-z_]\w*\s*\(.+\)", item, re.I)
                or re.fullmatch(r"ALTER TABLE [A-Za-z_]\w* ADD COLUMN [A-Za-z_]\w* "
                                r"(?:INTEGER|REAL|TEXT|BLOB|NUMERIC)"
                                r"(?: DEFAULT (?:NULL|[-+]?(?:\d+(?:\.\d*)?|\.\d+)|'(?:''|[^'])*'))?", item, re.I))
        require(safe, f"Database migration {version} contains a non-additive SQL operation")
    require(statements, f"Database migration {version} has no explicit schema operation")


def validate_database_compatibility(root, baseline):
    old_version = database_version(baseline)
    new_version = database_version(root)
    require(new_version >= old_version, "Telegram database version rollback")
    path = JAVA + "messenger/DatabaseMigrationHelper.java"
    old_blocks = database_migration_blocks(read(baseline, path))
    new_blocks = database_migration_blocks(read(root, path))
    for version in range(old_version):
        require(old_blocks.get(version) == new_blocks.get(version),
                f"Existing database migration {version} changed")
    for version in range(old_version, new_version):
        block = new_blocks.get(version)
        require(block, f"Database migration {version} is missing; review compatibility")
        additive_database_migration(block, version)


def validate_branding(root):
    resources = {
        entry.attrib["name"]: entry.text or ""
        for entry in ET.parse(root / RES).getroot()
        if entry.tag == "string" and "name" in entry.attrib
    }
    require(resources.get("AppName") == "Elitegram"
            and resources.get("Page1Title") == "Elitegram"
            and resources.get("NoChats") == "Welcome to Elitegram",
            "Elitegram app or welcome-screen identity regressed")
    for strings_file in (root / "TMessagesProj/src/main/res").glob("values*/strings.xml"):
        localized = {
            entry.attrib["name"]: entry.text or ""
            for entry in ET.parse(strings_file).getroot()
            if entry.tag == "string" and entry.attrib.get("name") == "AppName"
        }
        if "AppName" in localized:
            require(localized["AppName"] == "Elitegram",
                    f"localized app name regressed in {strings_file.relative_to(root)}")
    require(all("**Elitegram**" in resources.get(f"Page{page}Message", "") for page in range(2, 7)),
            "Elitegram onboarding copy regressed")
    intro = read(root, JAVA + "ui/IntroActivity.java")
    require("context.getString(R.string.AppName)" in intro
            and "LocaleController.getString(R.string.Page1Title)" not in intro
            and "R.mipmap.elitegram_foreground" in intro and "R.drawable.telegram_logo" not in intro
            and "R.drawable.intro_tg_plane" not in intro and "ThemeColors.TELEGRAM_COLOR" not in intro
            and (root / "TMessagesProj/src/main/res/mipmap-hdpi/elitegram_foreground.png").is_file(),
            "Elitegram welcome-screen logo or hero artwork regressed")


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
        "ui/GroupCallActivity.java": ["ModConfig.isUseDeviceAudio", "ModConfig.isSelectedAudioActive",
                                       "selected_audio_item"],
        "messenger/utils/ModConfig.java": ["isUseDeviceAudio", "getSelectedAudioGeneration",
                                           "getCurrentVoiceEffect"],
    }
    for name, markers in hooks.items():
        content = read(root, JAVA + name)
        for marker in markers:
            require(re.search(marker, content), f"Review missing hook {name}: {marker}")
    audio = read(root, "TMessagesProj/src/main/java/org/webrtc/voiceengine/WebRtcAudioRecord.java")
    for marker in ("VoiceEffectsProcessor", "ModConfig", "getCurrentVoiceEffect",
                   "isUseDeviceAudio", "getSelectedAudioFileUri", "finishSelectedAudioPlayback"):
        require(marker in audio, f"Capture hook missing: {marker}")
    require(re.search(r"#define\s+MAX_ACCOUNT_COUNT\s+100\b", read(root, WIRE + "tgnet/Defines.h")),
            "Native capacity changed")
    require("MAX_ACCOUNT_COUNT" in read(root, WIRE + "tgnet/ConnectionsManager.cpp"),
            "Native slot guard missing")
    validate_database_compatibility(root, baseline)
    for name in ("ElitegramUpdateTrust.java", "ElitegramUpdateChecker.java", "ElitegramUpdateDownload.java"):
        path = JAVA + "messenger/" + name
        require(read(root, path) == read(baseline, path),
                f"Review updater trust or installer changes in {path}")
    name = JAVA + "tgnet/TLRPC.java"
    pattern = r"class TL_message extends Message \{\s+public static final int constructor = (0x[0-9a-f]+)"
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
    validate_branding(root)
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
    hasher = hashlib.sha256()
    with apk.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    digest = hasher.hexdigest()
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
