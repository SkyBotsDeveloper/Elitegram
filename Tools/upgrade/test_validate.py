import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import validate


class BrandingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / validate.RES).parent.mkdir(parents=True)
        (self.root / validate.JAVA / "ui").mkdir(parents=True)
        (self.root / "TMessagesProj/src/main/res/mipmap-hdpi").mkdir(parents=True)
        strings = [
            '<string name="AppName">Elitegram</string>',
            '<string name="Page1Title">Elitegram</string>',
            '<string name="NoChats">Welcome to Elitegram</string>',
        ]
        strings.extend(f'<string name="Page{page}Message">**Elitegram**</string>' for page in range(2, 7))
        (self.root / validate.RES).write_text("<resources>" + "".join(strings) + "</resources>")
        (self.root / (validate.JAVA + "ui/IntroActivity.java")).write_text(
            "context.getString(R.string.AppName) R.mipmap.elitegram_foreground")
        (self.root / "TMessagesProj/src/main/res/mipmap-hdpi/elitegram_foreground.png").write_bytes(b"asset")

    def test_elitegram_welcome_identity_passes(self):
        validate.validate_branding(self.root)

    def test_telegram_intro_logo_is_rejected(self):
        intro = self.root / (validate.JAVA + "ui/IntroActivity.java")
        intro.write_text("R.drawable.telegram_logo")
        with self.assertRaisesRegex(SystemExit, "welcome-screen logo or hero artwork regressed"):
            validate.validate_branding(self.root)

    def test_telegram_intro_hero_art_is_rejected(self):
        intro = self.root / (validate.JAVA + "ui/IntroActivity.java")
        intro.write_text("R.mipmap.elitegram_foreground R.drawable.intro_tg_plane")
        with self.assertRaisesRegex(SystemExit, "welcome-screen logo or hero artwork regressed"):
            validate.validate_branding(self.root)

    def test_localized_telegram_app_name_is_rejected(self):
        localized = self.root / "TMessagesProj/src/main/res/values-es/strings.xml"
        localized.parent.mkdir(parents=True)
        localized.write_text('<resources><string name="AppName">Telegram</string></resources>')
        with self.assertRaisesRegex(SystemExit, "localized app name regressed"):
            validate.validate_branding(self.root)


class SigningGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "docs/updates").mkdir(parents=True)
        (self.root / "TMessagesProj_App").mkdir()
        (self.root / "docs/updates/android.json").write_text('{"versionCode":70389}')
        (self.root / "gradle.properties").write_text("APP_VERSION_CODE=7303\nAPP_VERSION_NAME=13.2.2\n")
        (self.root / "TMessagesProj_App/build.gradle").write_text(
            "afat { abiVersionCode = 9 }\ndefaultConfig.versionCode * 10 + variant.productFlavors.get(0).abiVersionCode")
        self.apk = self.root / "fixture.apk"
        with zipfile.ZipFile(self.apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"synthetic manifest fixture")
        self.output = self.root / "out"
        self.good_cert = f"Signer #1 certificate SHA-256 digest: {validate.CERT}"
        self.badging = ("package: name='com.skybotsdeveloper.elitegram' versionCode='73039' versionName='13.2.2'\n"
                        "sdkVersion:'23'\nnative-code: 'arm64-v8a' 'armeabi-v7a' 'x86' 'x86_64'\n")

    def run_gate(self, cert, badging):
        with patch("validate.subprocess.check_output", side_effect=[cert, badging]):
            validate.signed(self.root, self.apk, self.output, self.root)

    def test_wrong_certificate_rejected(self):
        with self.assertRaisesRegex(SystemExit, "signer differs"):
            self.run_gate("Signer #1 certificate SHA-256 digest: " + "a" * 64, self.badging)

    def test_wrong_package_rejected(self):
        with self.assertRaisesRegex(SystemExit, "metadata mismatch"):
            self.run_gate(self.good_cert, self.badging.replace("com.skybotsdeveloper.elitegram", "org.telegram.messenger"))

    def test_downgrade_rejected(self):
        (self.root / "docs/updates/android.json").write_text('{"versionCode":73040}')
        with self.assertRaisesRegex(SystemExit, "APK code must increase"):
            self.run_gate(self.good_cert, self.badging)

    def test_debuggable_apk_rejected_even_with_production_signer(self):
        with self.assertRaisesRegex(SystemExit, "Debuggable APK"):
            self.run_gate(self.good_cert, self.badging + "application-debuggable\n")

    def test_corrupt_apk_rejected_before_signature_check(self):
        with zipfile.ZipFile(self.apk, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("AndroidManifest.xml", b"synthetic manifest fixture")
        contents = bytearray(self.apk.read_bytes())
        with zipfile.ZipFile(self.apk) as archive:
            info = archive.getinfo("AndroidManifest.xml")
        offset = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
        contents[offset] ^= 1
        self.apk.write_bytes(contents)
        with self.assertRaisesRegex(SystemExit, "APK ZIP integrity failed"):
            validate.signed(self.root, self.apk, self.output, self.root)

    def test_matching_metadata_and_checksum(self):
        self.run_gate(self.good_cert, self.badging)
        manifest = json.loads((self.output / "android.json").read_text())
        self.assertEqual(manifest["versionCode"], 73039)
        self.assertEqual(manifest["minSdk"], 23)
        self.assertEqual(manifest["sha256"], validate.hashlib.sha256(self.apk.read_bytes()).hexdigest())

    def make_migration_pair(self, added_sql):
        base = self.root / "base"
        current = self.root / "current"
        for tree, version in ((base, 181), (current, 182)):
            storage = tree / validate.JAVA / "messenger/MessagesStorage.java"
            helper = tree / validate.JAVA / "messenger/DatabaseMigrationHelper.java"
            storage.parent.mkdir(parents=True, exist_ok=True)
            storage.write_text(f"LAST_DB_VERSION = {version};")
            migration = ('if (version == 180) {\n'
                         '    database.executeFast("CREATE TABLE IF NOT EXISTS old_table(id INTEGER)")'
                         '.stepThis().dispose();\n'
                         '    database.executeFast("PRAGMA user_version = 181").stepThis().dispose();\n'
                         '    version = 181;\n'
                         '}\n')
            if tree == current:
                migration += ('if (version == 181) {\n'
                              f'    database.executeFast("{added_sql}").stepThis().dispose();\n'
                              '    database.executeFast("PRAGMA user_version = 182").stepThis().dispose();\n'
                              '    version = 182;\n'
                              '}\n')
            helper.write_text(migration)
        return current, base

    def test_additive_database_migration_is_accepted(self):
        current, base = self.make_migration_pair(
            "CREATE TABLE IF NOT EXISTS new_table(id INTEGER)")
        validate.validate_database_compatibility(current, base)

    def test_nullable_column_migration_is_accepted(self):
        current, base = self.make_migration_pair(
            "ALTER TABLE messages ADD COLUMN local_note TEXT")
        validate.validate_database_compatibility(current, base)

    def test_destructive_database_migration_is_blocked(self):
        current, base = self.make_migration_pair("DROP TABLE messages")
        with self.assertRaisesRegex(SystemExit, "non-additive SQL"):
            validate.validate_database_compatibility(current, base)

    def test_required_column_without_default_is_blocked(self):
        current, base = self.make_migration_pair(
            "ALTER TABLE messages ADD COLUMN required_note TEXT NOT NULL")
        with self.assertRaisesRegex(SystemExit, "non-additive SQL"):
            validate.validate_database_compatibility(current, base)

    def test_rewritten_historical_database_migration_is_blocked(self):
        current, base = self.make_migration_pair(
            "CREATE TABLE IF NOT EXISTS new_table(id INTEGER)")
        helper = current / validate.JAVA / "messenger/DatabaseMigrationHelper.java"
        helper.write_text(helper.read_text().replace(
            "CREATE TABLE IF NOT EXISTS old_table", "DROP TABLE old_table; CREATE TABLE IF NOT EXISTS old_table"))
        with self.assertRaisesRegex(SystemExit, "migration 180 changed"):
            validate.validate_database_compatibility(current, base)


if __name__ == "__main__":
    unittest.main()
