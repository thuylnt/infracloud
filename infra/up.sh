#!/usr/bin/env bash
# Start the stopped instances and refresh the inventory and the SSH rule.
set -euo pipefail

STACK="${IC_STACK:-ic-cluster}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
die() { echo "up.sh: $*" >&2; exit 1; }
command -v aws >/dev/null || die "aws CLI not found"

MYIP="$(curl -fsS --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]')"
[[ $MYIP =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || die "could not read your public IP (got '$MYIP')"
CUR="$(aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Parameters[?ParameterKey=='SshCidr'].ParameterValue" --output text)"

if [ "$CUR" = "$MYIP/32" ]; then
    echo "== ssh: stack already allows $MYIP/32"
else
    echo "== ssh: SshCidr $CUR -> $MYIP/32 (stack update, ~1 min)"
    params=()
    for k in $(aws cloudformation describe-stacks --stack-name "$STACK" \
                 --query 'Stacks[0].Parameters[].ParameterKey' --output text); do
        if [ "$k" = SshCidr ]; then
            params+=("ParameterKey=SshCidr,ParameterValue=$MYIP/32")
        else
            params+=("ParameterKey=$k,UsePreviousValue=true")
        fi
    done
    aws cloudformation update-stack --stack-name "$STACK" \
        --use-previous-template --parameters "${params[@]}" >/dev/null
    aws cloudformation wait stack-update-complete --stack-name "$STACK"
fi

ids_in() {
    aws ec2 describe-instances \
        --filters "Name=tag:aws:cloudformation:stack-name,Values=$STACK" \
                  "Name=instance-state-name,Values=$1" \
        --query 'Reservations[].Instances[].InstanceId' --output text
}
STOPPING="$(ids_in stopping)"
# shellcheck disable=SC2086  # word splitting of the id list is intended
[ -z "$STOPPING" ] || { echo "== waiting for instances still stopping"; aws ec2 wait instance-stopped --instance-ids $STOPPING; }

STOPPED="$(ids_in stopped)"
ALL="$(ids_in pending,running,stopped)"
[ "$(echo "$ALL" | wc -w)" -eq 4 ] || die "expected 4 instances in stack $STACK, found: ${ALL:-none}"

if [ -n "$STOPPED" ]; then
    echo "== starting $(echo "$STOPPED" | wc -w) instance(s)"
    # shellcheck disable=SC2086
    aws ec2 start-instances --instance-ids $STOPPED >/dev/null
fi
echo "== waiting for status checks (2-4 min on a fresh start)"
# shellcheck disable=SC2086
aws ec2 wait instance-status-ok --instance-ids $ALL

bash "$HERE/make_inventory.sh" --local-only

SSH="ssh -F $HERE/ssh_config -o BatchMode=yes -o ConnectTimeout=15"
if [ -n "$STOPPED" ]; then
    echo "== restarting HDFS + Spark on the master"
    $SSH master 'cd ~/infracloud && bash infra/start_cluster.sh --stop && bash infra/start_cluster.sh'
else
    echo "== cluster was already running; status:"
    $SSH master 'cd ~/infracloud && bash infra/start_cluster.sh --status'
fi

echo
echo "Ready:  ssh -F infra/ssh_config master"
