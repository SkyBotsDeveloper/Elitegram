#!/usr/bin/env bash
set -euo pipefail
apk=${1:?APK required}
export ANDROID_AVD_HOME="$RUNNER_TEMP/elitegram-avd"
mkdir -p "$ANDROID_AVD_HOME"
[[ -r /dev/kvm && -w /dev/kvm ]] || { echo "Runner KVM access required"; exit 1; }
echo no | avdmanager create avd -n elitegram-ci -k 'system-images;android-33;google_apis;x86_64'
"$ANDROID_HOME/emulator/emulator" -avd elitegram-ci -port 5580 -no-window -no-snapshot -no-audio -no-boot-anim \
    -accel on -gpu swiftshader_indirect -memory 2048 -cores 2 >"$RUNNER_TEMP/emulator.log" 2>&1 &
guest=$!
finish() {
    local status=$?
    if ((status != 0)); then
        echo "Emulator or smoke test exited with status $status"
        tail -n 60 "$RUNNER_TEMP/emulator.log" >&2
    fi
    kill "$guest" 2>/dev/null || true
    exit "$status"
}
trap finish EXIT
adb=("$ANDROID_HOME/platform-tools/adb" -s emulator-5580)
pkg=com.skybotsdeveloper.elitegram
for ((attempt=0; attempt<90; attempt++)); do
    if [[ $("${adb[@]}" get-state 2>/dev/null || true) == device ]]; then
        break
    fi
    if ! kill -0 "$guest" 2>/dev/null; then
        echo "Emulator exited before ADB became available"
        exit 1
    fi
    sleep 2
done
[[ $("${adb[@]}" get-state 2>/dev/null || true) == device ]]
for ((attempt=0; attempt<90; attempt++)); do
    [[ $("${adb[@]}" shell getprop sys.boot_completed | tr -d '\r') == 1 ]] && break
    sleep 2
done
[[ $("${adb[@]}" shell getprop sys.boot_completed | tr -d '\r') == 1 ]]
if [[ "$apk" == --boot-only ]]; then
    echo "API 33 emulator booted with hardware acceleration."
    exit 0
fi
if [[ $# == 2 ]]; then
    "${adb[@]}" install "$2"
    before=$("${adb[@]}" shell dumpsys package "$pkg" | tr -d '\r')
    initial_install=$(sed -n 's/^[[:space:]]*firstInstallTime=//p' <<< "$before")
    data_directory=$(sed -n 's/^[[:space:]]*dataDir=//p' <<< "$before")
    [[ -n "$initial_install" && -n "$data_directory" ]]
    "${adb[@]}" install -r "$apk"
    after=$("${adb[@]}" shell dumpsys package "$pkg" | tr -d '\r')
    grep -F "firstInstallTime=$initial_install" <<< "$after" >/dev/null
    grep -F "dataDir=$data_directory" <<< "$after" >/dev/null
else
    "${adb[@]}" install "$apk"
    "${adb[@]}" shell "run-as $pkg mkdir -p files"
    "${adb[@]}" shell "run-as $pkg sh -c 'echo elitegram-ci-marker > files/ci-marker'"
    "${adb[@]}" install -r "$apk"
    [[ $("${adb[@]}" shell run-as "$pkg" cat files/ci-marker | tr -d '\r') == elitegram-ci-marker ]]
fi
"${adb[@]}" logcat -b all -c
timeout 30 "${adb[@]}" shell am start -n "$pkg/org.telegram.messenger.DefaultIcon"
focused=0
for ((attempt=0; attempt<45; attempt++)); do
    if "${adb[@]}" shell dumpsys window | grep -F 'mCurrentFocus=' | grep -F "$pkg" >/dev/null; then
        focused=1
        break
    fi
    sleep 2
done
[[ $focused == 1 ]]
initial_pid=$("${adb[@]}" shell pidof "$pkg" | tr -d '\r')
[[ -n "$initial_pid" ]]
sleep 30
[[ $("${adb[@]}" shell pidof "$pkg" | tr -d '\r') == "$initial_pid" ]]
if "${adb[@]}" logcat -d -b events -s am_anr am_crash | grep -F "$pkg"; then
    echo "Application crash or ANR"
    exit 1
fi
if [[ $# == 2 ]]; then
    echo "Signed in-place update, unchanged package data directory and startup passed."
else
    echo "Fresh launch and same-package replacement with synthetic data passed."
fi
