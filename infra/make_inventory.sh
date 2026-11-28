#!/usr/bin/env bash
# Read the live stack and write inventory.env, ssh_config and /etc/hosts.
set -euo pipefail

STACK="${IC_STACK:-ic-cluster}"
KEY="${IC_SSH_KEY:-$HOME/.ssh/id_rsa}"
USER_NAME="${IC_SSH_USER:-ubuntu}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCAL_ONLY="${1:-}"

command -v aws >/dev/null || { echo "aws CLI not found" >&2; exit 1; }
[ -f "$KEY" ] || { echo "ssh key not found: $KEY (set IC_SSH_KEY)" >&2; exit 1; }

echo "reading stack $STACK ..."
OUTPUTS="$(aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output text)"
[ -n "$OUTPUTS" ] || { echo "stack has no outputs, is it finished?" >&2; exit 1; }

get() { echo "$OUTPUTS" | awk -v k="$1" '$1==k {print $2}'; }
PG=$(get PlacementGroup);           AZ=$(get AvailabilityZone)

IPS="$(aws ec2 describe-instances \
    --filters "Name=tag:aws:cloudformation:stack-name,Values=$STACK" \
              "Name=instance-state-name,Values=running" \
    --query "Reservations[].Instances[].[Tags[?Key=='aws:cloudformation:logical-id']|[0].Value,PublicIpAddress,PrivateIpAddress]" \
    --output text)"
pub() { echo "$IPS" | awk -v k="$1" '$1==k {print $2}'; }
pri() { echo "$IPS" | awk -v k="$1" '$1==k {print $3}'; }

MASTER_PUB=$(pub Master);   MASTER_PRI=$(pri Master)
W1_PUB=$(pub Worker1);      W1_PRI=$(pri Worker1)
W2_PUB=$(pub Worker2);      W2_PRI=$(pri Worker2)
W3_PUB=$(pub Worker3);      W3_PRI=$(pri Worker3)

for v in MASTER_PUB MASTER_PRI W1_PUB W1_PRI W2_PUB W2_PRI W3_PUB W3_PRI; do
    [ -n "${!v}" ] && [ "${!v}" != None ] || { echo "no IP for $v: are all 4 instances running?" \
        "(start them with aws ec2 start-instances)" >&2; exit 1; }
done

cat > "$HERE/inventory.env" <<EOF
export IC_STACK="$STACK"
export IC_MASTER_PUB="$MASTER_PUB"
export IC_MASTER_PRI="$MASTER_PRI"
export IC_WORKER_PUBS="$W1_PUB $W2_PUB $W3_PUB"
export IC_WORKER_PRIS="$W1_PRI $W2_PRI $W3_PRI"
export IC_PLACEMENT_GROUP="$PG"
export IC_AZ="$AZ"
export IC_MON_HOSTS="worker1 worker2 worker3"
export IC_TC_HOSTS="worker1 worker2 worker3"
EOF

cat > "$HERE/hosts.fragment" <<EOF
$MASTER_PRI master
$W1_PRI worker1
$W2_PRI worker2
$W3_PRI worker3
EOF

cat > "$HERE/ssh_config" <<EOF
Host master
    HostName $MASTER_PUB
Host worker1
    HostName $W1_PUB
Host worker2
    HostName $W2_PUB
Host worker3
    HostName $W3_PUB
Host *
    User $USER_NAME
    IdentityFile $KEY
    StrictHostKeyChecking accept-new
    ServerAliveInterval 30
EOF

echo "wrote inventory.env, hosts.fragment, ssh_config"
echo "  master $MASTER_PUB ($MASTER_PRI)   AZ $AZ   placement group $PG"

[ "$LOCAL_ONLY" = "--local-only" ] && { echo "--local-only: nodes untouched"; exit 0; }

SSH="ssh -F $HERE/ssh_config -o BatchMode=yes -o ConnectTimeout=15"
ALL="master worker1 worker2 worker3"

echo
echo "pushing /etc/hosts ..."
for h in $ALL; do
    printf '  %-8s ' "$h"
    $SSH "$h" "sudo sed -i '/--- InfraCloud cluster (generated) ---/,+4d' /etc/hosts \
               && cat | sudo tee -a /etc/hosts >/dev/null && echo ok" \
        < "$HERE/hosts.fragment"
done

echo
echo "authorising master -> workers ..."
$SSH master "test -f ~/.ssh/id_ed25519 || ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/id_ed25519"
PUBKEY="$($SSH master "cat ~/.ssh/id_ed25519.pub")"
for h in worker1 worker2 worker3; do
    printf '  %-8s ' "$h"
    $SSH "$h" "mkdir -p ~/.ssh && chmod 700 ~/.ssh \
               && grep -qF '$PUBKEY' ~/.ssh/authorized_keys 2>/dev/null \
               || echo '$PUBKEY' >> ~/.ssh/authorized_keys; echo ok"
done
$SSH master "grep -qF '$PUBKEY' ~/.ssh/authorized_keys 2>/dev/null \
             || echo '$PUBKEY' >> ~/.ssh/authorized_keys"

echo
echo "verifying master can reach every node by name ..."
$SSH master "for h in master worker1 worker2 worker3; do \
    printf '  %-8s ' \$h; \
    ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 \
        \$h hostname || echo FAILED; done"

cat <<EOF

Next:
  ssh -F $HERE/ssh_config master
  bash infra/bootstrap.sh
  bash infra/start_cluster.sh
EOF
