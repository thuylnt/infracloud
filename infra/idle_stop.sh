#!/usr/bin/env bash
# Stop the instances when they have been idle, to avoid paying for nothing.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IDLE_MIN="${IC_IDLE_MIN:-720}"
STAMP="${IC_IDLE_STAMP:-/dev/shm/ic_busy}"

if [ "${1:-}" != "--now" ]; then
    if pgrep -f 'campaign\.sh|run_matrix\.py|generate_dataset\.py|spark-submit|SparkSubmit' >/dev/null \
       || [ -n "$(who)" ]; then
        touch "$STAMP"; exit 0
    fi
    [ -f "$STAMP" ] || { touch "$STAMP"; exit 0; }
    idle=$(( ($(date +%s) - $(stat -c %Y "$STAMP")) / 60 ))
    [ "$idle" -ge "$IDLE_MIN" ] || exit 0
    echo "$(date -u +%FT%TZ) idle for $idle min, stopping the cluster"
fi

echo "$(date -u +%FT%TZ) stopping HDFS and Spark"
bash "$HERE/start_cluster.sh" --stop || true
for h in worker1 worker2 worker3; do
    ssh -o BatchMode=yes -o ConnectTimeout=10 "$h" 'sudo shutdown -h now' || true
done
echo "$(date -u +%FT%TZ) shutting down the master"
sudo shutdown -h now
