#!/usr/bin/env bash
set -euo pipefail

root=$(git rev-parse --show-toplevel)
candidate=${1:?Pass an unused candidate worktree path}
base=$(<"$root/Tools/upgrade/upstream.txt")
[[ "$base" =~ ^[0-9a-f]{40}$ ]]
git fetch --no-tags https://github.com/TelegramMessenger/Telegram-Android.git \
    refs/heads/master:refs/elitegram-ci/telegram
git merge-base --is-ancestor "$base" HEAD
git merge-base --is-ancestor "$base" refs/elitegram-ci/telegram
revision=
while IFS=$'\t' read -r sha subject; do
    if [[ "$subject" =~ ^[Uu]pdate\ to\ ([0-9]+\.[0-9]+\.[0-9]+)\ \(([0-9]+)\)$ ]]; then
        version=${BASH_REMATCH[1]}
        code=${BASH_REMATCH[2]}
        props=$(git show "$sha:gradle.properties")
        if grep -Fxq "APP_VERSION_NAME=$version" <<< "$props" &&
           grep -Fxq "APP_VERSION_CODE=$code" <<< "$props"; then
            revision=$sha
            break
        fi
    fi
done < <(git log --first-parent --format='%H%x09%s' "$base..refs/elitegram-ci/telegram")

if [[ -z "$revision" ]]; then
    echo "No newer stable Telegram source release after $base"
    exit 0
fi
echo "Telegram $version ($code) at $revision"
git config user.name elitegram-upgrade
git config user.email elitegram-upgrade@users.noreply.github.com
git worktree add -b "upgrade/telegram-$version-${revision:0:8}" "$candidate" HEAD
if ! git -C "$candidate" merge --no-ff --no-commit "$revision"; then
    if git -C "$candidate" diff --name-only --diff-filter=U | grep -Fxq gradle.properties; then
        python3 "$root/Tools/upgrade/merge-version.py" "$candidate" "$version" "$code"
    fi
    unresolved=$(git -C "$candidate" diff --name-only --diff-filter=U)
    if [[ -n "$unresolved" ]] || ! git -C "$candidate" rev-parse -q --verify MERGE_HEAD >/dev/null; then
        echo "Resolve these conflicts on the isolated candidate before running CI again:"
        printf '%s\n' "$unresolved"
        exit 1
    fi
fi
python3 "$root/Tools/upgrade/validate.py" source "$candidate" "$root" "$version" "$code"
printf '%s\n' "$revision" > "$candidate/Tools/upgrade/upstream.txt"
git -C "$candidate" add -- Tools/upgrade/upstream.txt
git -C "$candidate" diff --cached --check
git -C "$candidate" commit -m "Integrate official Telegram Android $version ($code)"
git -C "$candidate" log -1 --format='Candidate %H'
