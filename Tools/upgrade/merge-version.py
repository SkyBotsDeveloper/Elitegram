"""Reconcile only the package/version block when both sides changed it."""
from pathlib import Path
import re
import subprocess
import sys

candidate, version, code = sys.argv[1:]
path = Path(candidate) / "gradle.properties"
contents = path.read_text(encoding="utf-8")
pattern = (
    r"^<<<<<<< [^\n]+\n"
    r"APP_VERSION_CODE=\d+\nAPP_VERSION_NAME=\d+\.\d+\.\d+\n"
    r"APP_PACKAGE=com\.skybotsdeveloper\.elitegram\n=======\n"
    rf"APP_VERSION_CODE={re.escape(code)}\nAPP_VERSION_NAME={re.escape(version)}\n"
    r"APP_PACKAGE=org\.telegram\.messenger\n>>>>>>> [^\n]+$"
)
replacement = f"APP_VERSION_CODE={code}\nAPP_VERSION_NAME={version}\nAPP_PACKAGE=com.skybotsdeveloper.elitegram"
merged, matches = re.subn(pattern, replacement, contents, flags=re.M)
if matches == 1 and not re.search(r"^(<<<<<<<|=======|>>>>>>>)", merged, re.M):
    path.write_text(merged, encoding="utf-8", newline="\n")
    subprocess.run(["git", "-C", candidate, "add", "--", "gradle.properties"], check=True)
