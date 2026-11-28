#!/usr/bin/env bash
# Campaign driver: preflight | datasets | calibrate | run | analyse | package.
set -euo pipefail

STEP="${1:-}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ -f /etc/profile.d/infracloud.sh ]; then
    # shellcheck disable=SC1091
    . /etc/profile.d/infracloud.sh
fi

PY="${IC_PY:-$HOME/ic-venv/bin/python}"
DATA_BASE="${IC_DATA_BASE:-hdfs:///data}"
OUT_BASE="${IC_OUTPUT_BASE:-hdfs:///out}"
RESULTS="${IC_RESULTS_DIR:-$ROOT/results/main}"
MASTER_URL="${IC_MASTER_URL:-spark://master:7077}"
WORKERS="${IC_MON_HOSTS:-worker1 worker2 worker3}"
SIZES="${IC_SIZES:-1 2 5 10}"
CODECS="${IC_CODECS:-snappy lz4 gzip zstd}"
PHASES="${IC_PHASES:-S0 S1 S2 S3}"
# Narrow what `run` executes, for topping up one part of the matrix.
ONLY_APPS="${IC_ONLY_APPS:-}"
ONLY_SIZES="${IC_ONLY_SIZES:-}"
CONFIG="${IC_CONFIG:-config/experiment.yaml}"
SIG_RULES="${IC_SIG_RULES:-}"

MAX_REP="${IC_MAX_REP:-}"
CAL_SIZE="${IC_CAL_SIZE:-1}"
DROP_CACHE="pdsh -w $(echo "$WORKERS" | tr ' ' ',') 'sync && echo 3 | sudo tee /proc/sys/vm/drop_caches' >/dev/null"

export PDSH_RCMD_TYPE=ssh
export IC_MON_HOSTS="$WORKERS" IC_TC_HOSTS="$WORKERS" IC_OUTPUT_BASE="$OUT_BASE"
export IC_RESULTS_DIR="$RESULTS"

say()  { printf '\n\033[1m== %s\033[0m  (%s)\n' "$*" "$(date -u +%T)"; }
die()  { printf '\nFATAL: %s\n' "$*" >&2; exit 1; }
ask()  { read -r -p "$1 [y/N] " a; [ "$a" = y ] || die "aborted by operator"; }

preflight() {
    local bad=0
    say "preflight"
    set +e

    echo "-- HDFS --"
    hdfs dfsadmin -report 2>/dev/null | grep -E 'Live datanodes|DFS Remaining' \
        | sed 's/^/   /' || { echo "   HDFS not reachable"; bad=1; }
    local live
    live=$(hdfs dfsadmin -report 2>/dev/null | sed -n 's/^Live datanodes (\([0-9]*\)).*/\1/p' | head -1)
    [ "${live:-0}" -ge 3 ] || { echo "   !! expected 3 live DataNodes, found ${live:-0}"; bad=1; }

    echo "-- free space --"
    local remain
    remain=$(hdfs dfs -df 2>/dev/null | awk 'NR==2 {printf "%d", $4/1024/1024/1024}')
    echo "   ${remain:-?} GiB remaining"
    [ "${remain:-0}" -ge "${IC_MIN_FREE_GIB:-150}" ] || {
        echo "   !! less than ${IC_MIN_FREE_GIB:-150} GiB free"; bad=1; }

    echo "-- Spark workers --"
    local sw
    sw=$(curl -s --max-time 5 http://master:8080/json/ 2>/dev/null \
         | grep -o '"aliveworkers" *: *[0-9]*' | grep -o '[0-9]*$')
    echo "   alive workers: ${sw:-unknown}"
    [ "${sw:-0}" -ge 3 ] || { echo "   !! expected 3 alive Spark workers"; bad=1; }

    echo "-- codecs (this is the step nobody may skip) --"
    hadoop checknative -a 2>/dev/null | grep -E 'zstd|snappy|lz4' | sed 's/^/   /'
    if hadoop checknative -a 2>/dev/null | grep -q 'zstd.*false'; then
        echo "   !! zstd native missing, one of the four codecs under study"
        echo "      would silently fail at write time."
        bad=1
    fi

    echo "-- clocks --"
    for h in master $WORKERS; do
        printf '   %-8s %s ntp=%s\n' "$h" \
            "$(ssh -o BatchMode=yes "$h" date -u +%T 2>/dev/null || echo UNREACHABLE)" \
            "$(ssh -o BatchMode=yes "$h" timedatectl show -p NTPSynchronized --value 2>/dev/null)"
    done

    echo "-- page-cache drop (needs passwordless sudo on every worker) --"
    if eval "$DROP_CACHE" 2>/dev/null; then echo "   ok"; else
        echo "   !! failed: runs would measure RAM, not disk"; bad=1; fi

    echo "-- tc throttle --"
    if scripts/set_bandwidth.sh status >/dev/null 2>&1; then
        scripts/set_bandwidth.sh status | sed 's/^/   /'
    else
        echo "   !! set_bandwidth.sh status failed; phase S2 cannot run"; bad=1
    fi

    echo "-- python --"
    "$PY" -c "import pyspark, pandas, matplotlib; print('   deps ok')" \
        || { echo "   !! missing python deps"; bad=1; }

    set -e
    [ "$bad" = 0 ] || die "preflight failed, fix the !! lines above. Running
       the campaign in this state produces numbers that look fine and are not."
    say "preflight clean"
}

datasets() {
    say "datasets: sizes [$SIZES] x codecs [none $CODECS]"
    mkdir -p "$RESULTS"
    for s in $SIZES; do
        local base="$DATA_BASE/ds_${s}g_none"
        if hdfs dfs -test -d "$base" 2>/dev/null; then
            echo "   ${s}g none   exists, skipped"
        else
            echo "   ${s}g none   generating ..."
            "$PY" src/gen/generate_dataset.py create --size-gb "$s" --part-mb 128 \
                --out "$base" --results-dir "$RESULTS"
        fi
        for c in $CODECS; do
            local tgt="$DATA_BASE/ds_${s}g_${c}"
            if hdfs dfs -test -d "$tgt" 2>/dev/null; then
                echo "   ${s}g ${c}   exists, skipped"
            else
                echo "   ${s}g ${c}   deriving ..."
                "$PY" src/gen/generate_dataset.py derive --src "$base" \
                    --out "$tgt" --codec "$c" --results-dir "$RESULTS"
            fi
        done
    done
    echo "-- stored sizes (this is figure 5's source, not runs.csv) --"
    hdfs dfs -du -h "$DATA_BASE" | sed 's/^/   /'
}

calibrate() {
    say "calibrating --sig-rules for app 2 (at ${CAL_SIZE} GiB)"
    cat <<EOF
   app 2 must be genuinely CPU-bound: CPU near saturation, disks near idle.
   The laptop value is meaningless here. Run a few values, read cpu_pct_mean
   and iowait_pct_mean, pick the smallest value that saturates, then write it
   into config/experiment.yaml and never touch it again. Changing it
   mid-campaign makes app 2's runs incomparable with each other.

   Calibrating at ${CAL_SIZE} GiB, not 10. Saturation is visible at any size,
   and cost is linear in rules x bytes: sweeping four values at 10 GiB would
   itself cost hours. Scale the chosen run time by 10/${CAL_SIZE} to predict
   the campaign, and sanity-check it against the budget before starting --
   app 2 contributes 42 of the 216 runs.
EOF
    local started
    started=$(date -u +%s)
    scripts/mon.sh start
    trap 'scripts/mon.sh stop || true' EXIT

    for r in 10 25 60 121; do
        echo
        echo "   == sig_rules=$r =="
        eval "$DROP_CACHE" || true
        "$PY" src/apps/run_app.py --app a2_cpu --config C0 --size-gb "$CAL_SIZE" \
            --phase S0 --scenario-tag "calibration_r$r" --rep 1 --bw-limit-mbit 0 \
            --dataset-base "$DATA_BASE" --results-dir "$RESULTS/calibration" \
            --master "$MASTER_URL" --cluster aws-ec2 --sig-rules "$r" \
            --notes "sig_rules=$r" \
          || echo "   !! sig_rules=$r failed, continuing the sweep"
    done
    scripts/mon.sh stop
    trap - EXIT
    scripts/mon.sh fetch "$RESULTS/calibration/mon"

    echo
    echo "   sweep took $((($(date -u +%s) - started) / 60)) min"
    say "per-run resource profile"
    "$PY" scripts/aggregate_metrics.py --results-dir "$RESULTS/calibration" \
        --sysmetrics "$RESULTS/calibration/mon" --rerun >/dev/null

    IC_CAL_DIR="$RESULTS/calibration" "$PY" - <<'PYEOF'
import csv, os
d = os.environ["IC_CAL_DIR"]
runs = {r["run_id"]: r for r in csv.DictReader(open(f"{d}/runs.csv", newline=""))}
met = {m["run_id"]: m for m in csv.DictReader(open(f"{d}/run_metrics.csv", newline=""))
       if m["host"] == "__cluster__"}
print(f"\n   {'rules':>7} {'time_s':>8} {'cpu%':>7} {'iowait%':>8} {'cov':>5}")
rows = []
for rid, r in runs.items():
    if r["status"] != "ok":
        continue
    rules = r["scenario_tag"].rsplit("_r", 1)[-1]
    m = met.get(rid, {})
    rows.append((int(rules) if rules.isdigit() else 0, float(r["duration_s"]),
                 m.get("cpu_pct_mean", ""), m.get("iowait_pct_mean", ""),
                 m.get("coverage", "")))
for rules, dur, cpu, io, cov in sorted(rows):
    f = lambda v: f"{float(v):.1f}" if v else "-"   # noqa: E731
    print(f"   {rules:>7} {dur:>8.1f} {f(cpu):>7} {f(io):>8} {cov:>5}")
PYEOF
    cat <<EOF

   Pick the smallest sig_rules whose cpu% is near saturation with iowait
   low, then set it in ONE place:
       apps.a2_cpu.sig_rules in config/experiment.yaml
   run_matrix.py reads that key and prints the value it resolved, and records
   it in runs.csv. Do not also set IC_SIG_RULES: a second copy of a number
   that must never vary is a way for it to vary.
EOF
}

run_phases() {
    say "campaign: phases $PHASES"
    mkdir -p "$RESULTS"

    say "starting monitoring on $WORKERS"
    scripts/mon.sh start
    trap 'echo; echo "stopping collectors ..."; scripts/mon.sh stop || true' EXIT

    for ph in $PHASES; do
        say "phase $ph"
        "$PY" scripts/run_matrix.py --phases "$ph" \
            --config "$CONFIG" \
            --dataset-base "$DATA_BASE" --output-base "$OUT_BASE" \
            --results-dir "$RESULTS" \
            --launcher spark-submit --master "$MASTER_URL" \
            --cluster aws-ec2 ${SIG_RULES:+--sig-rules "$SIG_RULES"} \
            ${MAX_REP:+--max-rep "$MAX_REP"} \
            ${ONLY_APPS:+--apps $ONLY_APPS} \
            ${ONLY_SIZES:+--sizes $ONLY_SIZES} \
            --drop-cache-cmd "$DROP_CACHE" \
            --tc-script scripts/set_bandwidth.sh \
            --settle-s 10 \
          || echo "   phase $ph reported failures, continuing; check_runs will list them"

        scripts/cleanup_phase.sh "$ph"
    done

    say "clearing any bandwidth limit"
    scripts/set_bandwidth.sh 0 || true

    say "collecting sysmetrics"
    scripts/mon.sh stop
    trap - EXIT
    scripts/mon.sh fetch "$RESULTS/mon"
}

analyse() {
    say "aggregating metrics into run windows"
    if ! ls "$RESULTS/mon"/sysmetrics*.csv >/dev/null 2>&1; then
        echo "   !! no sysmetrics under $RESULTS/mon, so figures 2, 3 and 4 have"
        echo "      no data behind them. Run: scripts/mon.sh fetch $RESULTS/mon"
        die "refusing to analyse without monitoring data"
    fi
    "$PY" scripts/aggregate_metrics.py --results-dir "$RESULTS" \
        --sysmetrics "$RESULTS/mon" --rerun

    say "validating"
    "$PY" scripts/check_runs.py "$RESULTS/runs.csv" --summary || true

    say "figures"
    "$PY" scripts/plot_results.py --results-dir "$RESULTS"
    echo "   $(ls "$RESULTS/figures"/*.png 2>/dev/null | wc -l) figures in $RESULTS/figures"
}

package() {
    say "packaging"
    local stamp tar
    stamp=$(date -u +%Y%m%d-%H%M)
    tar="$HOME/infracloud-results-$stamp.tar.gz"

    {
        echo "# captured $(date -u +%FT%TZ)"
        aws ec2 describe-placement-groups --group-names "${IC_PLACEMENT_GROUP:-ic-cluster}" \
            --query 'PlacementGroups[].{Name:GroupName,Strategy:Strategy,State:State}' \
            --output table 2>/dev/null || echo "(aws CLI unavailable on this node)"
        aws ec2 describe-instances \
            --filters "Name=placement-group-name,Values=${IC_PLACEMENT_GROUP:-ic-cluster}" \
            --query 'Reservations[].Instances[].{Id:InstanceId,Type:InstanceType,AZ:Placement.AvailabilityZone,PG:Placement.GroupName}' \
            --output table 2>/dev/null || true
    } > "$RESULTS/placement_evidence.txt"

    { echo "# cluster as it ran, $(date -u +%FT%TZ)"
      hadoop checknative -a 2>/dev/null || true
      echo; hdfs dfsadmin -report 2>/dev/null | head -20 || true
      echo; "$PY" -c "import pyspark; print('pyspark', pyspark.__version__)"
    } > "$RESULTS/cluster_env.txt" 2>&1

    tar czf "$tar" -C "$(dirname "$RESULTS")" "$(basename "$RESULTS")" \
        -C "$ROOT" "$CONFIG"
    echo "   $tar  ($(du -h "$tar" | cut -f1))"
    cat <<EOF

   Download it before deleting the stack:
       scp -F infra/ssh_config master:$tar .

   Terminating with the results still on the master is the classic way to
   lose a campaign. Download, open the tarball, THEN delete the stack.
EOF
}

case "$STEP" in
    preflight) preflight ;;
    datasets)  datasets ;;
    calibrate) calibrate ;;
    run)       run_phases ;;
    analyse)   analyse ;;
    package)   package ;;
    all)
        preflight
        datasets
        ask "Datasets are in place. Start the campaign (~21 hours)?"
        run_phases
        analyse
        package
        ;;
    *) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
