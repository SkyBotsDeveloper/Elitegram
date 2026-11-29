"""Generate ignored CI config. Production values are supplied by a protected environment."""
import base64
import json
import os
from pathlib import Path
import re
import sys

os.umask(0o077)
production = sys.argv[1] == "production"
app = "com.skybotsdeveloper.elitegram"
config = Path("local.properties")
firebase_file = Path("TMessagesProj_App/google-services.json")
if config.exists() or firebase_file.exists():
    raise SystemExit("CI refuses to overwrite existing local configuration")

if production:
    required = ("ELITEGRAM_APP_ID", "ELITEGRAM_APP_HASH", "FIREBASE_JSON_BASE64",
                "RELEASE_KEYSTORE_BASE64", "RELEASE_STORE_PASSWORD", "RELEASE_KEY_ALIAS",
                "RELEASE_KEY_PASSWORD")
    if any(not os.environ.get(key) for key in required):
        raise SystemExit("Production signing environment is incomplete")
    app_id, app_hash = (os.environ[key] for key in required[:2])
    keystore = Path(os.environ["RUNNER_TEMP"]) / "elitegram-release.jks"
    keystore.write_bytes(base64.b64decode(os.environ["RELEASE_KEYSTORE_BASE64"], validate=True))
    firebase = json.loads(base64.b64decode(os.environ["FIREBASE_JSON_BASE64"], validate=True))
    if not any(client.get("client_info", {}).get("android_client_info", {}).get("package_name") == app
               for client in firebase.get("client", [])):
        raise SystemExit("Firebase configuration does not match Elitegram")
    extra = {"RELEASE_KEYSTORE_FILE": str(keystore), **{key: os.environ[key] for key in required[-3:]}}
else:
    app_id, app_hash = "1", "0" * 32
    firebase = {
        "project_info": {"project_number": "100000000000", "project_id": "elitegram-ci-test"},
        "client": [{
            "client_info": {"mobilesdk_app_id": "1:100000000000:android:0000000000000000",
                            "android_client_info": {"package_name": app}},
            "api_key": [{"current_key": "ci-placeholder-only"}],
        }],
        "configuration_version": "1",
    }
    extra = {}

if not re.fullmatch(r"[1-9][0-9]*", app_id) or not re.fullmatch(r"[0-9a-fA-F]{32}", app_hash):
    raise SystemExit("Invalid Telegram application configuration")


def escape(value):
    return "".join(ch if 33 <= ord(ch) <= 126 and ch != "\\" else f"\\u{ord(ch):04x}" for ch in value)


values = {"sdk.dir": os.environ["ANDROID_HOME"], "ELITEGRAM_APP_ID": app_id, "ELITEGRAM_APP_HASH": app_hash, **extra}
config.write_text("".join(f"{key}={escape(value)}\n" for key, value in values.items()), encoding="ascii")
firebase_file.write_text(json.dumps(firebase), encoding="utf-8")
