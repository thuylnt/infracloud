#!/usr/bin/env bash
# Short end-to-end pilot in Spark local mode, for a laptop or CI.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
SCRATCH="${IC_SCRATCH:-$(mktemp -d)}"
PY="${PYTHON:-python}"
SIZE=0.2
export PYTHONPATH="$ROOT/src:${PYTHONPATH:-}"
export PYSPARK_PYTHON="${PYSPARK_PYTHON:-$(command -v "$PY")}"
export PYSPARK_DRIVER_PYTHON="$PYSPARK_PYTHON"

echo "scratch: $SCRATCH"
"$PY" src/gen/generate_dataset.py create --size-gb "$SIZE" --part-mb 32 \
    --out "file://$SCRATCH/ds_${SIZE}g_none" --results-dir "$SCRATCH/results"
for c in snappy lz4 gzip; do
    "$PY" src/gen/generate_dataset.py derive --src "file://$SCRATCH/ds_${SIZE}g_none" \
        --out "file://$SCRATCH/ds_${SIZE}g_$c" --codec "$c" --results-dir "$SCRATCH/results"
done

"$PY" scripts/run_matrix.py --config config/experiment.local.yaml \
    --dataset-base "file://$SCRATCH" --output-base "file://$SCRATCH/out" \
    --results-dir "$SCRATCH/results" --master "local[4]" \
    --cluster docker-local --no-event-log --launcher "$PY"

"$PY" scripts/check_runs.py "$SCRATCH/results/runs.csv" --summary
