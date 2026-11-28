#!/usr/bin/env bash
# Start and stop the per-second system monitor on every worker.
set -u

HOSTS="${IC_MON_HOSTS:-worker1 worker2 worker3}"
ROOT="${IC_REMOTE_ROOT:-$HOME/infracloud}"
PY="${IC_REMOTE_PY:-python3}"
INTERVAL="${IC_MON_INTERVAL:-1}"
REMOTE_DIR="\$HOME/ic-mon"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10"

net_opt=""
[ -n "${IC_MON_NET_IF:-}" ] && net_opt="--net-include '${IC_MON_NET_IF}'"

usage() { sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }
[ $# -ge 1 ] || usage

case "$1" in

start)
  for h in $HOSTS; do
    printf '%-12s ' "$h"
    # shellcheck disable=SC2029
    $SSH "$h" "
      mkdir -p $REMOTE_DIR
      if [ -f $REMOTE_DIR/collector.pid ] && kill -0 \$(cat $REMOTE_DIR/collector.pid) 2>/dev/null; then
        echo 'already running (pid '\$(cat $REMOTE_DIR/collector.pid)')'; exit 0
      fi
      cd '$ROOT' || { echo 'repo not found at $ROOT'; exit 1; }
      nohup $PY src/mon/collector.py \
        --out $REMOTE_DIR/sysmetrics_\$(hostname).csv \
        --interval $INTERVAL $net_opt --quiet \
        >> $REMOTE_DIR/collector.log 2>&1 &
      echo \$! > $REMOTE_DIR/collector.pid
      sleep 2
      if kill -0 \$(cat $REMOTE_DIR/collector.pid) 2>/dev/null; then
        echo \"started (pid \$(cat $REMOTE_DIR/collector.pid))\"
      else
        echo 'failed to start, see '$REMOTE_DIR'/collector.log'; tail -3 $REMOTE_DIR/collector.log
      fi
    "
  done
  echo
  echo "Collectors are up. Verify with: scripts/mon.sh status"
  echo "Do not start the campaign before status shows a growing row count on"
  echo "every node: a run measured without monitoring cannot be repaired"
  echo "afterwards, it has to be run again."
  ;;

stop)
  for h in $HOSTS; do
    printf '%-12s ' "$h"
    $SSH "$h" "
      if [ ! -f $REMOTE_DIR/collector.pid ]; then echo 'no pid file'; exit 0; fi
      pid=\$(cat $REMOTE_DIR/collector.pid)
      kill -TERM \$pid 2>/dev/null && sleep 1
      kill -0 \$pid 2>/dev/null && { sleep 2; kill -KILL \$pid 2>/dev/null; }
      rm -f $REMOTE_DIR/collector.pid
      echo \"stopped (\$(wc -l < $REMOTE_DIR/sysmetrics_\$(hostname).csv) lines)\"
    "
  done
  ;;

status)
  for h in $HOSTS; do
    printf '%-12s ' "$h"
    $SSH "$h" "
      f=$REMOTE_DIR/sysmetrics_\$(hostname).csv
      if [ -f $REMOTE_DIR/collector.pid ] && kill -0 \$(cat $REMOTE_DIR/collector.pid) 2>/dev/null; then
        st='running'
      else
        st='DOWN   '
      fi
      if [ -f \$f ]; then
        echo \"\$st  rows=\$(( \$(wc -l < \$f) - 1 ))  last=\$(tail -1 \$f | cut -d, -f1)  now=\$(date -u +%Y-%m-%dT%H:%M:%SZ)\"
      else
        echo \"\$st  no data file yet\"
      fi
    " || echo "unreachable"
  done
  echo
  echo "'last' and 'now' must agree to within a couple of seconds. A drifting"
  echo "clock shifts samples into the neighbouring run and the resulting plots"
  echo "still look plausible, which is what makes it dangerous."
  ;;

fetch)
  dest="${2:-results/main/mon}"
  mkdir -p "$dest"
  for h in $HOSTS; do
    printf '%-12s ' "$h"
    name=$($SSH "$h" hostname)
    if scp -q "$h:\$HOME/ic-mon/sysmetrics_${name}.csv" "$dest/"; then
      echo "-> $dest/sysmetrics_${name}.csv  ($(wc -l < "$dest/sysmetrics_${name}.csv") lines)"
    else
      echo "FAILED"
    fi
  done
  echo
  echo "next: python scripts/aggregate_metrics.py --results-dir results/main \\"
  echo "          --sysmetrics $dest --summary"
  ;;

*) usage ;;
esac
