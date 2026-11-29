# Elitegram Android 13.3.1 checkpoint

Date: 2026-11-30. Baseline: local commit `e73168a25`. Latest official stable source checked: Telegram 13.3.1 (7346), revision `5fc363df8fdccbe9bf636a4be1a958c2832f3cd5`. Integrated candidate is on the local upgrade branch; automatic publication remains disabled.

## Verified release candidate

- Package `com.skybotsdeveloper.elitegram`, version 13.3.1, universal APK version code 73469, minSdk 23, targetSdk 36, ABIs arm64-v8a/armeabi-v7a/x86/x86_64.
- APK: `C:\Elitegram-13.3.1-build\out\TMessagesProj_App\outputs\apk\afat\release\app.apk` (83,781,411 bytes), with a second release bundle and checksum in `C:\Elitegram-13.3.1-build\release-candidate`.
- APK SHA-256: `5545f771d614235b0df3af90e13e5d1c17fa9bcbfcedc2904fabbf2e5486a30b`.
- New owner-authorized RSA-4096 signing certificate SHA-256: `305ad0e48f841ebc0012f9a89b26f5d3d3133ceae955a43bf9db1a8ae50cc8cd`. The original key remains preserved. This certificate change requires the publicly announced one-time uninstall/fresh-install migration; app-private sessions/settings/local archives cannot transfer across signing identities. After migration, same-certificate releases use Android's in-place installer and do not uninstall or clear data.
- Private key/password are outside the repository at `C:\Users\strad\Elitegram-secrets\production-2026`; the owner access instructions are in `ACCESS.md`. A separate backup is at `D:\Elitegram-signing-backup-2026`. Password material is locally DPAPI-protected. Never copy credentials into source or CI logs.
- `docs/updates/android.json` is prepared for this APK, but its GitHub release URL is not live until an approved release is published.

## Checks

- One `:TMessagesProj_App:assembleAfatRelease` completed successfully; no Gradle clean.
- APK ZIP integrity, package/version/minSdk/native ABIs, production signer, non-debuggable release gate, SHA-256 and pinned certificate all verified.
- Focused updater/release tests: 11 Python cases and 12 Java trust checks pass. Source compatibility checks pass against `e73168a25`; a synthetic SQLite run of the 181→182 migration preserved a sentinel message row. The migration only creates an `IF NOT EXISTS` table; historical migration blocks and the Elitegram archive schema remain unchanged.
- No emulator was connected after the earlier temporary smoke AVD was cleaned up. This 13.3.1 APK has not had a post-build runtime or installer-flow test; no authenticated login was repeated.
- Local disk at finalization: C: about 16 GiB free; D: about 0.3 GiB free. Keep future build outputs on C: and avoid large D: writes until space is reclaimed.

## Automation and release gates

- `Tools/upgrade/upstream.txt` pins the integrated upstream revision. Scheduled detection runs twice weekly and only makes an isolated three-way candidate branch/build when an exact newer stable release exists; it resolves only the known Gradle version/package conflict, runs source/build/smoke gates, and uploads an actionable report/patch on failures or candidate review.
- After a reviewed candidate is merged to the default branch, dispatch `telegram-upgrade.yml` with `prepare_signed=true` to use the protected `production-signing` environment. Configure the documented app/Firebase/signing secrets there; values are not committed.
- Production publication remains disabled. Do not set `ELITEGRAM_AUTO_PUBLISH=true` until the owner approves the candidate, acceptance tests, signing continuity, protected `production-release` environment, and public migration announcement. The workflow rejects duplicate releases and verifies the uploaded APK digest before it advances the manifest.
- Focused maintenance checks: `python3 -B Tools/upgrade/test_validate.py`; Java trust check as shown in the workflow; then let the scheduled/manual workflow run `Tools/upgrade/prepare.sh` and the isolated candidate build. Any non-additive DB migration, protected-content hook loss, native account-capacity regression, conflict, or failed test blocks the candidate.
