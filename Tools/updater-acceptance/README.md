# Elitegram updater acceptance harness

This harness runs only in a debuggable `afatDebug` package whose application ID
ends in `.updateracceptance`. It invokes `ElitegramUpdateChecker.parse`,
`ElitegramUpdateDownload` and the production `ElitegramUpdateBanner.renderState`.
Only the connection transport is scripted. Production URL allowlisting, transfer,
checksum, package/version/minSdk checks, installed-signer comparison, cache
cleanup and resource rendering still run in the updater itself. The debug-only
test path accepts the installed test APK's signer so a temporary test key can
exercise the same-signer update; normal/release builds always require the pinned
production certificate. It cannot change the production trust pin or endpoint.

Run from the repository root in PowerShell:

```powershell
.\Tools\updater-acceptance\run.ps1 -Serial emulator-5554
```

The script builds a lower-version debug baseline and a one-step-higher debug
candidate with the same isolated package and debug signer, creates a temporary
wrong-signer fixture, installs only the test package, stages fixtures, and starts
the acceptance activity. It requires an existing API 33 `PlayStore_Android13`
AVD (or an explicitly selected online emulator); it never wipes/creates an AVD
or touches the production package. Pass `-OutputRoot` to select existing build
outputs (default `C:\Elitegram-13.3.1-build\out`). Existing release native libraries
are reused without native recompilation. The runner refuses to build if these
libraries are absent. The existing AVD must pass its own disk-space preflight.

Coverage: scripted HTTP 503 and retry, interrupted stream and retry, cancellation
and recovery, checksum rejection, different-signer rejection, production banner
progress/error/action resources, temporary partial cleanup, Android unknown-source
permission handoff, and private sentinel staging. If Android requires approval,
the harness stops at the system approval/installer UI; it does not grant settings,
skip Play Protect, or confirm installation. After an approved in-place update,
relaunch `UpdaterAcceptanceActivity` with `--ez verify-retained-data true --el candidate-code <code> --es candidate-version <version>` to
check the private preference and file sentinels.

The production release APK/signing credentials are never inputs. The harness
leaves the isolated test package and final ready-to-install test APK on the AVD
only when Android approval is pending; the script removes its host-side temporary
APK/key fixtures after recording results.
