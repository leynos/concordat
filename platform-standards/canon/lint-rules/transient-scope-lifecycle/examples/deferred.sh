#!/usr/bin/env bash
set -eu
log=$(mktemp)
unit="timeout-${log##*/}.scope"
printf 'scope=%s log=%s\n' "$unit" "$log" >&2
cleanup() {
    status=$?
    systemctl --user reset-failed "$unit" >>"$log" 2>&1 || exit 1
    exit "$status"
}
trap cleanup EXIT
status=0
systemd-run --user --scope --unit="$unit" -p RuntimeMaxSec=2s -- sleep 30 >"$log" 2>&1 || status=$?
printf 'scope=%s launcher_status=%s\n' "$unit" "$status" >>"$log"
snapshot=$(systemctl --user show "$unit" -p LoadState -p Result)
printf '%s\n' "$snapshot" >>"$log"
grep -Fxq LoadState=loaded <<<"$snapshot"
grep -Fxq Result=timeout <<<"$snapshot"
