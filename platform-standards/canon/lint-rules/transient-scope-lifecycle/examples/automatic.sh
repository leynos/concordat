#!/usr/bin/env bash
set -eu
log=$(mktemp)
unit="scope-${log##*/}.scope"
printf 'scope=%s log=%s\n' "$unit" "$log" >&2
status=0
systemd-run --user --scope --collect --unit="$unit" -- "$@" >"$log" 2>&1 || status=$?
printf 'scope=%s launcher_status=%s\n' "$unit" "$status" >>"$log"
exit "$status"
