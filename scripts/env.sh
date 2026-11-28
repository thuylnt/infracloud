# Shared defaults sourced by the other scripts.
# shellcheck shell=bash

export JAVA_HOME="${JAVA_HOME:-/usr/lib/jvm/jdk-17.0.5}"
export PATH="$JAVA_HOME/bin:$PATH"

export IC_VENV="${IC_VENV:-$HOME/ic-venv}"
export PATH="$IC_VENV/bin:$PATH"
export PYSPARK_PYTHON="$IC_VENV/bin/python"
export PYSPARK_DRIVER_PYTHON="$IC_VENV/bin/python"

IC_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export IC_ROOT
export PYTHONPATH="$IC_ROOT/src:${PYTHONPATH:-}"

export IC_SCRATCH="${IC_SCRATCH:-$HOME/ic-data}"
mkdir -p "$IC_SCRATCH"

if [ -z "${IC_ENV_QUIET:-}" ]; then
    echo "java    : $(java -version 2>&1 | head -1)"
    echo "python  : $(python --version 2>&1)  [$IC_VENV]"
    echo "project : $IC_ROOT"
    echo "scratch : $IC_SCRATCH"
fi
