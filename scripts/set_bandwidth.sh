#!/usr/bin/env bash
# Shape egress with tc, for the bandwidth crossover experiment.
set -u

MBIT="${1:-}"
MODE="${2:-}"
IF="${IC_NET_IF:-$(ip route show default 2>/dev/null | awk '{print $5; exit}')}"
HOSTS="${IC_TC_HOSTS:-${IC_MON_HOSTS:-worker1 worker2 worker3}}"
ROOT="${IC_REMOTE_ROOT:-$HOME/infracloud}"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10"
SUDO="sudo -n"
command -v sudo >/dev/null 2>&1 || SUDO=""
[ "$(id -u)" = "0" ] && SUDO=""
RUN=""
[ "${IC_TC_DRYRUN:-}" = "1" ] && RUN="echo [dry-run]"

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }
[ -n "$MBIT" ] || usage

show_local() {
    printf '%-12s %-8s ' "$(hostname)" "${IF:-?}"
    local q
    q=$(tc qdisc show dev "$IF" 2>/dev/null | head -1) || q=""
    [ -n "$IF" ] && ip link show dev "$IF" >/dev/null 2>&1 || {
        echo "(interface not found)"; return 1; }
    echo "${q:-(no qdisc)}"
}

clear_local() {
    $RUN $SUDO tc qdisc del dev "$IF" root 2>/dev/null
    if tc qdisc show dev "$IF" 2>/dev/null | head -1 | grep -qE 'tbf'; then
        echo "ERROR: tbf still present on $IF after clearing" >&2
        return 1
    fi
    return 0
}

apply_local() {
    local mbit="$1"
    local burst limit
    burst=$(awk -v m="$mbit" 'BEGIN{b=m*1000000/8/250; if(b<15400)b=15400; printf "%d", b}')
    limit=$(awk -v m="$mbit" 'BEGIN{printf "%d", m*1000000/8*0.05}')

    $RUN $SUDO tc qdisc replace dev "$IF" root tbf \
        rate "${mbit}mbit" burst "$burst" limit "$limit" || return 1
    [ -n "$RUN" ] && return 0

    local now
    now=$(tc qdisc show dev "$IF" 2>/dev/null | head -1)
    case "$now" in
        *tbf*rate*) : ;;
        *) echo "ERROR: tbf not in force on $IF after apply: ${now:-<nothing>}" >&2
           return 1 ;;
    esac
    return 0
}

if [ "$MODE" = "--local" ]; then
    case "$MBIT" in
        status) show_local; exit $? ;;
        0)      clear_local && echo "$(hostname): limit cleared on $IF" ;;
        *)      apply_local "$MBIT" && echo "$(hostname): $IF limited to ${MBIT} Mbit/s" ;;
    esac
    exit $?
fi

rc=0
for h in $HOSTS; do
    printf '%-12s ' "$h"
    if ! $SSH "$h" "cd '$ROOT' && IC_NET_IF='${IC_NET_IF:-}' IC_TC_DRYRUN='${IC_TC_DRYRUN:-}' \
            bash scripts/set_bandwidth.sh '$MBIT' --local"; then
        echo "  FAILED on $h"
        rc=1
    fi
done

if [ "$rc" != 0 ]; then
    cat >&2 <<'WARN'

The bandwidth limit is not uniformly in force. Do not run the S2 bandwidth
block in this state: the rows would record bw_limit_mbit as though the link
had been throttled, and no later analysis could tell that it was not.
Usual cause: IC_NET_IF does not match the device on the node (ip -br link).
WARN
fi
exit $rc
