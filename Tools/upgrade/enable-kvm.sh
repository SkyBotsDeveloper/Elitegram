#!/usr/bin/env bash
set -euo pipefail

if [[ ! -c /dev/kvm ]]; then
    echo "This runner has no KVM device"
    exit 1
fi
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
    sudo setfacl -m "u:$(id -un):rw" /dev/kvm
fi
[[ -r /dev/kvm && -w /dev/kvm ]]
