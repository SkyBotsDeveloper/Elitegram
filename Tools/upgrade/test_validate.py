import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import validate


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

    def test_matching_metadata_and_checksum(self):
        self.run_gate(self.good_cert, self.badging)
        manifest = json.loads((self.output / "android.json").read_text())
        self.assertEqual(manifest["versionCode"], 73039)
        self.assertEqual(manifest["minSdk"], 23)
        self.assertEqual(manifest["sha256"], validate.hashlib.sha256(self.apk.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
