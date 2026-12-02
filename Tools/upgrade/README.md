# Telegram Android upgrade maintenance

## Scheduled candidate promotion and current release state

- The scheduled workflow fetches official Telegram first-parent history, accepts only an exact stable-release commit/version match, integrates on an isolated worktree, and runs source gates, a debug build, and API 33 smoke test before creating/reusing one same-repository candidate PR. The promotion job applies only the validated patch artifact; it does not execute candidate scripts with write credentials.
- The candidate PR runs the secretless `Android PR Validation` check. After that workflow succeeds, `Auto-merge validated Telegram candidate` uses the same repository-only GitHub App to request a merge commit preserving upstream ancestry. The App-generated PR event starts validation without per-run workflow approval, and its merge push starts the normal release workflow. GitHub itself enforces main's required check and conversation resolution; the bot does not merge around branch protection. Failure jobs create one deduplicated owner issue per source revision.
- Draft publication uses direct tag lookup (`gh release view TAG`) and verifies exact tag target, asset names, and API digests before publishing. Recovery mode requires the existing draft and cannot create another release. The normal release workflow calls the same implementation.
- Elitegram 13.4.0 (code 73719) is published from the verified signed artifact. Its draft lookup recovery, production signing, signed upgrade acceptance, Pages deployment, public manifest, checksum, and APK URL all passed. Authenticated account/chat/archive retention remains untested.

### Owner actions required before unattended releases

Current repository settings were verified on 2026-12-03: main requires `Android PR Validation`, conversation resolution, and blocks force-push/deletion; approvals are zero. GitHub auto-merge is disabled, `ELITEGRAM_AUTO_PUBLISH` is unset, and both `production-signing` and `production-release` require the sole owner as reviewer. The owner subsequently enabled auto-merge and configured a main-only candidate-promotion environment with administrator bypass disabled.

To enable unattended compatible updates, the owner must explicitly approve and apply these GitHub settings:

1. Repository **Settings → General → Pull Requests → Allow auto-merge**.
2. Create a repository-only GitHub App with exactly Contents read/write and Pull requests read/write. Install it only on Elitegram. Configure environment `candidate-promotion`, restrict deployment branches to `main`, and set `UPGRADE_APP_ID` as an environment variable plus `UPGRADE_APP_PRIVATE_KEY` as an environment secret. The short-lived app token is minted only after candidate build/smoke success or after the secretless PR check completes; PR validation jobs receive no app token or signing secrets. This avoids enabling the broader Actions setting that lets `GITHUB_TOKEN` create/approve PRs.
3. Remove the required-reviewer rule from `production-signing` and `production-release`, while keeping each environment restricted to `main`. Keep production signing secrets scoped only to `production-signing` and release writes scoped only to `production-release`.
4. Set repository variable `ELITEGRAM_AUTO_PUBLISH=true` only after items 1–3 and a successful scheduled candidate dry-run. This variable is currently unset.

Do not weaken main protection, grant repository-wide write defaults, expose signing secrets to PR workflows, or enable publication before owner approval. Pages deployment remains branch-restricted and uses its own environment.

`upstream.txt` pins the official Telegram Android commit integrated on this branch. The workflow fetches official first-parent history and accepts an exact stable release subject only when both values match its Gradle properties. The candidate worktree merges the official release into the current Elitegram ref, preserving both histories. The only automatic conflict resolution is the shared Gradle version/package block. Remaining merge conflicts, native interface changes, archive or DB version changes, and changed hooks fail closed before candidate promotion. The workflow uploads a report and, for clean source candidates, a tested integration patch.

The source gate preserves the archive schema and historical Telegram DB migration blocks. A new DB version passes automatically only when every contiguous migration step is limited to additive table/index creation or column addition and increments `user_version` exactly once. Destructive, data-rewriting, nonsequential, or otherwise complex migrations fail closed for review.

- Scheduled checks run on the default branch twice weekly and stop before building when no newer exact stable Telegram release is found. Manual dispatch can validate a branch. This automation never publishes unless the separate publication gate is explicitly approved.
- Candidate builds use synthetic configuration, compile one canonical debug APK, and test launch and retention of a synthetic marker across reinstall. This is a smoke test, not a migration test of real account data or a version-changing upgrade.
- For a manual signed candidate, dispatch with `prepare_signed`. The `production-signing` environment currently requires owner review and contains the API, Firebase, and signing secrets. Use the owner-approved 2026 production key. CI reads the same public certificate pin as the in-app updater. Review integrated source and build dependencies before making production secrets available.
- Signed preparation produces an APK, checksum and proposed manifest. The signed upgrade smoke test uses the current public release as its baseline. The site preview verifies the candidate bundle and prepares one consistent set of static release links and updater metadata.
- The publication job requires either explicit signed preparation and publication inputs or an integrated main push with automatic publication enabled, plus the protected production-release environment and Actions-based Pages. It verifies the assets while the release is still a draft, then publishes the approved commit and deploys the verified site artifact. It never writes to main. On deployment failure, rerun the failed job on the same workflow so it uses the same artifacts. The final read-only check verifies the live site, manifest and checksum.
- Do not update the pin merely to skip a failed check. Reconcile the candidate, review any source or compatibility gate changes, run the checks, and record the upstream commit that actually entered the tree.

- The signed workflow stages a site preview with the candidate manifest, checks both APK digests and updates the website's static fallback without changing its design. It can be reviewed from the `elitegram-verified-site-preview` artifact. This job only reads GitHub data and cannot deploy it.
- The Actions-based Pages deployment, published 13.4.0 release, public manifest, checksum, and APK URL have been verified. `ELITEGRAM_AUTO_PUBLISH` remains unset; environment reviewers still require owner approval for production signing and release. Do not change these gates without the owner's explicit approval.

- The required GitHub Actions check is Android PR Validation. It runs without production secrets on PRs to main. Same-repository branch pushes also start the check, so the required context exists when a PR event is delayed. Strict main protection requires the branch to be up to date. No APK build is part of this check.
- The initial 13.4.0 signed run can use the recorded debug smoke result when every application file still matches the validated source. Signed compilation and signed in-place upgrade checks are still required.

<!-- Temporary promotion probe 46959044873 -->
