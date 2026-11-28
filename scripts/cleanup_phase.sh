#!/usr/bin/env bash
# Remove the HDFS output and spill files left by one phase.
set -euo pipefail

PHASE="${1:-}"
MODE="${2:-}"
BASE="${IC_OUTPUT_BASE:-hdfs:///out}"
RESULTS="${IC_RESULTS_DIR:-results/main}"
OWNED="a3_out"

usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }
[ -n "$PHASE" ] || usage

DELETE=1
LOGIT=1
case "$PHASE" in
    --report) DELETE=0; PHASE="(report)" ;;
esac
[ "$MODE" = "--dry-run" ] && { DELETE=0; LOGIT=0; }

TARGET="${BASE%/}/$OWNED"

case "$BASE" in
    ""|"/"|"hdfs://"|"hdfs:///"|"file://"|"file:///")
        echo "refusing: IC_OUTPUT_BASE is empty or a filesystem root" >&2; exit 2 ;;
esac
case "$TARGET" in
    */"$OWNED") : ;;
    *) echo "refusing: '$TARGET' does not end in /$OWNED" >&2; exit 2 ;;
esac
case "$TARGET" in
    *"/data/"*|*"/data") echo "refusing: '$TARGET' is inside the dataset tree" >&2; exit 2 ;;
esac
PATHPART="${TARGET#*://}"
if [ "$(printf '%s' "$PATHPART" | tr -cd '/' | wc -c)" -lt 2 ]; then
    echo "refusing: '$TARGET' is too shallow to be an output directory" >&2
    exit 2
fi

if [ "${TARGET#file://}" != "$TARGET" ]; then
    LOCAL="${TARGET#file://}"
    du_cmd() { du -sh "$LOCAL" 2>/dev/null || echo "(absent)  $LOCAL"; }
    exists() { [ -e "$LOCAL" ]; }
    del_cmd() { rm -rf "$LOCAL"; }
else
    du_cmd() { hdfs dfs -du -h -s "$TARGET" 2>/dev/null || echo "(absent)  $TARGET"; }
    exists() { hdfs dfs -test -e "$TARGET" 2>/dev/null; }
    del_cmd() { hdfs dfs -rm -r -f -skipTrash "$TARGET"; }
fi

STAMP="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
SIZE="$(du_cmd)"
LINE="$(printf '%s  phase=%-9s %s' "$STAMP" "$PHASE" "$SIZE")"
echo "$LINE"

if [ "$LOGIT" = 1 ]; then
    mkdir -p "$RESULTS"
    echo "$LINE" >> "$RESULTS/disk_usage.log"
fi

if [ "$DELETE" = 0 ]; then
    echo "not deleting $TARGET"
    exit 0
fi

if exists; then
    del_cmd
    echo "deleted $TARGET"
else
    echo "nothing to delete at $TARGET"
fi
