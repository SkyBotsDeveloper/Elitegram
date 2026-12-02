# Android 13.4.0 integration checkpoint

- Published baseline: Elitegram 13.3.2, APK code 73479. Its release, signature and updater manifest remain active.
- Candidate: official Telegram 13.4.0 (7371), revision 378037ad3c81fe838d8e16fbf3af0b4b58e9f0df. Elitegram 13.4.0 afat code is 73719. Kept the Elitegram package, upstream networking callbacks and existing privacy hooks. WebRTC M159 defaults to a new audio module, so ordinary Elitegram calls retain the legacy capture module used by Selected Audio, Device Audio and Voice Effects. Requires call runtime validation.
- Source invariants and 15 focused gate tests passed, including downgrade, wrong signer and migration rejection fixtures. Negative upstream dry run 46872149019 stopped at the real merge conflicts. Candidate run 46876210260 stopped at missing runner SDK tools; the retry provisioned them and exposed a superseded Media3 build workaround. The following run rejected the removed global AGP BuildConfig switch. Both were corrected on the candidate. Run 46878708676 is the newest nonpublishing build.
- Website review #1 updates the unchanged site layout from the verified updater manifest, including the one-time signing warning and a 13.3.2 fallback. The rendered fields and rejection of a foreign APK URL were checked locally. Production deployment requires the normal review and merge.
- Automation review #3 adds secretless validation, scoped and deduplicated failure notifications, and a read-only signed replacement smoke gate. Mocked issue creation, deduplication, and signed replacement metadata checks passed. The source gate rejects updater certificate, transport or installer changes. The signed smoke gate does not prove authenticated account, chat or archive retention.
- Main review and both production environment reviews still apply. Do not promote or sign the candidate until the build/runtime checks and required source review pass. Existing publication still requires manual dispatch and a protected-branch manifest update. Automatic promotion, release and updater deployment need an end-to-end nonpublishing validation before activation.

## Hosted build and runtime checkpoint

- Run 46878708676 completed the 13.4.0 debug APK build in 1h 4m 2s. All 15 Python gate tests and 12 updater trust assertions passed. The workflow stopped before installing the app because the runner could not access KVM. That runner did not retain the APK.
- Runner KVM access is now scoped to the job user. The first boot-only probe (46906523372) passed the permission check but ADB timed out. Probe 46907906223 captures the emulator’s actual launch log on failure. No signing or publication is requested.
- Build and smoke jobs are separate. Run 46908120461 rebuilds once to retain the missing APK. A failed smoke job can be rerun against the retained artifact. The smoke gate now checks that the original app process survives for 30 seconds.
- Reviews for site #1 and automation #3 are outstanding. The candidate #2 stays in draft until runtime acceptance. The published 13.3.2 release remains active.
- Instrumented probe 46907906223 identified the next runner failure as `emulator: command not found`. The smoke script now uses the executable under the installed Android SDK. Probe 46908734026 then booted API 33 successfully with hardware acceleration.
- Smoke-only run 46908800131 is queued behind build 46908120461, with signing and publication disabled. It uses the retained debug APK. The source diff between the artifact build and smoke retry is confined to workflow and emulator tooling. App runtime and the protected signed acceptance remain pending.

## Debug runtime acceptance and publication safeguards

- Hosted artifact build 46908120461 produced the retained debug APK. Run 46908800131 reused it, passed 30 seconds of uninterrupted startup and preserved a synthetic app-private marker during a debug reinstall. This does not establish production-signed upgrade or authenticated account retention.
- Integrated 13.4.0 source passed the gate against the exact v13.3.2 release tag. The signed preparation gate rejected the already-published code before compilation.
- Automation PR #3 adds a verified site preview, draft asset verification, protected Pages artifact deployment and a final public convergence check. Five mocked publication tests and 15 existing gate tests passed. Static permissions and shell syntax checks passed. The publication switch is unset and Pages still serves main's docs directory.
- GitHub requires an independent approving collaborator. The only current collaborator is the PR author. Website deployment, production signing and signed upgrade acceptance remain pending authorized review.

## Final publication and unattended pipeline status (2026-12-03)

- Elitegram 13.4.0/code 73719 is published from the verified signed bundle. Recovery run 46935819242 passed prepare, draft verification/publication, Pages deployment, and live byte-for-byte site/manifest plus APK/checksum URL verification. No rebuild or re-sign was needed.
- The normal release job uses the same corrected direct-by-tag draft lookup and fail-closed asset/target digest checks as recovery mode.
- Scheduled candidate code now packages a deterministic validated patch and metadata, waits for its debug build/API 33 smoke test, then opens/reuses one PR. A repository-only GitHub App token is minted after tests; App-created PRs trigger the secretless required check without a manual workflow approval. A trusted `workflow_run` job requests normal squash auto-merge only after `Android PR Validation` succeeds, using the App so the resulting main push triggers release CI. It never checks out or executes candidate PR code with a write token. Upgrade/PR/auto-merge failures notify through deduplicated issues.
- Focused publication, candidate-promotion, and source-gate tests passed (28 total); YAML/source checks passed. No Android build/release was run for these workflow changes.
- Unattended release remains disabled by repository settings: auto-merge=false, `ELITEGRAM_AUTO_PUBLISH` unset, the `candidate-promotion` GitHub App/environment credentials are not configured, and owner review is required in `production-signing` and `production-release`. See `Tools/upgrade/README.md`; these owner-approved changes are required before future scheduled candidates can merge/sign/publish without manual action.
- Authenticated account, chat, and local archive retention have not been validated by the synthetic upgrade smoke tests.
