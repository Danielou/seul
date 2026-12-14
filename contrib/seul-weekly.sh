#!/bin/sh
# Weekly check: are the files of the last 8 days stored somewhere else?
# Notifies only when at least one recent file has no copy. Reports go to ~/.local/state/seul.
# Edit SEUL_OPTS: where are your copies?
SEUL_OPTS="--ssh nas:/srv/backup"
DIRS="$HOME"

state="${XDG_STATE_HOME:-$HOME/.local/state}/seul"
mkdir -p "$state"
report="$state/weekly-$(date +%Y-%m-%d-%H%M).md"
# shellcheck disable=SC2086
seul $DIRS --since 8d -q -o "$report" $SEUL_OPTS
status=$?
if [ "$status" -eq 1 ]; then
    n=$(grep -m1 -o '\*\*[^*]*\*\*' "$report" | tr -d '*')
    command -v notify-send >/dev/null && notify-send -u critical "seul" "Recent files with no copy: $n
$report"
elif [ "$status" -ne 0 ]; then
    command -v notify-send >/dev/null && notify-send "seul" "The weekly check failed (status $status)."
fi
exit 0
