#!/usr/bin/env bash
set -euo pipefail

[[ "$GITHUB_REPOSITORY" == 'SkyBotsDeveloper/Elitegram' && "$GITHUB_REF" == refs/heads/main ]]
grep -Fxq 'APP_VERSION_NAME=13.4.0' gradle.properties
grep -Fxq 'APP_VERSION_CODE=7371' gradle.properties
run=46908800131
revision=e1020eb245a64bb03467ea2000017a814c0f7ba8
root="repos/$GITHUB_REPOSITORY/actions/runs/$run"
gh api "$root" | jq -e --arg revision "$revision" \
    '.head_repository.full_name == "SkyBotsDeveloper/Elitegram" and
     .path == ".github/workflows/telegram-upgrade.yml" and .event == "workflow_dispatch" and
     .head_sha == $revision and .conclusion == "success"' >/dev/null
gh api "$root/jobs" | jq -e \
    'any(.jobs[]; .name == "retry_debug_smoke" and .conclusion == "success" and
        any(.steps[]; .name == "Verify the saved artifact'\''s source and run Android smoke checks" and
            .conclusion == "success"))' >/dev/null
git merge-base --is-ancestor "$revision" HEAD
git diff --exit-code "$revision" HEAD -- . \
    ':(exclude).github/**' ':(exclude)docs/**' ':(exclude)Tools/upgrade/**'
git diff --exit-code "$revision" HEAD -- Tools/upgrade/configure.py Tools/upgrade/upstream.txt
echo "Reused the successful 13.4.0 debug smoke result for the unchanged app source."
