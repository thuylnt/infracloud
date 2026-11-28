#!/usr/bin/env bash
# Format HDFS on first use, then start HDFS and Spark from the master.
set -euo pipefail

export HADOOP_HOME="${HADOOP_HOME:-/opt/hadoop}"
export SPARK_HOME="${SPARK_HOME:-/opt/spark}"
export HADOOP_CONF_DIR="$HADOOP_HOME/etc/hadoop"
export PDSH_RCMD_TYPE=ssh
PATH="$HADOOP_HOME/bin:$HADOOP_HOME/sbin:$SPARK_HOME/bin:$SPARK_HOME/sbin:$PATH"

[ "$(hostname)" = "master" ] || {
    echo "run this on the master (hostname is '$(hostname)')" >&2; exit 1; }

case "${1:-}" in
--stop)
    stop-dfs.sh || true
    "$SPARK_HOME/sbin/stop-worker.sh" 2>/dev/null || true
    "$SPARK_HOME/sbin/stop-workers.sh" 2>/dev/null || true
    "$SPARK_HOME/sbin/stop-master.sh" || true
    echo "stopped"; exit 0 ;;
--status)
    echo "-- local daemons --"; jps | sed 's/^/   /'
    echo "-- hdfs --"; hdfs dfsadmin -report 2>/dev/null | head -12 | sed 's/^/   /'
    exit 0 ;;
--format)
    read -r -p "Format the NameNode? This erases HDFS. Type FORMAT: " ans
    [ "$ans" = "FORMAT" ] || { echo "aborted"; exit 1; }
    hdfs namenode -format -force -nonInteractive
    ;;
esac

echo "== starting HDFS"
start-dfs.sh

echo "== waiting for DataNodes"
for _ in $(seq 30); do
    live=$(hdfs dfsadmin -report 2>/dev/null | sed -n 's/^Live datanodes (\([0-9]*\)).*/\1/p' | head -1)
    [ "${live:-0}" -ge 3 ] && break
    sleep 5
done
live=$(hdfs dfsadmin -report 2>/dev/null | sed -n 's/^Live datanodes (\([0-9]*\)).*/\1/p' | head -1)
if [ "${live:-0}" -lt 3 ]; then
    echo "ERROR: only ${live:-0} live DataNode(s); expected 3." >&2
    echo "       Check /var/lib/hdfs/logs/*datanode*.log on the workers." >&2
    echo "       The usual cause is /data not mounted, so dfs.datanode.data.dir" >&2
    echo "       landed on the root volume or does not exist." >&2
    exit 1
fi
echo "   $live live DataNodes"

echo "== HDFS directories"
hdfs dfs -mkdir -p /data /out /spark-logs
hdfs dfs -chmod 777 /spark-logs

echo "== starting Spark standalone"
"$SPARK_HOME/sbin/start-master.sh"
"$SPARK_HOME/sbin/start-workers.sh"
sleep 5

echo
echo "== verification"
echo "-- daemons on the master --"
jps | sed 's/^/   /'
echo "-- capacity --"
hdfs dfs -df -h / | sed 's/^/   /'
echo "-- native codecs (zstd must be true) --"
hadoop checknative -a 2>/dev/null | grep -E 'zstd|snappy|lz4|bzip2' | sed 's/^/   /' || true
echo "-- clocks across the cluster --"
for h in master worker1 worker2 worker3; do
    printf '   %-8s %s  ntp=%s\n' "$h" \
        "$(ssh -o BatchMode=yes "$h" date -u +%T)" \
        "$(ssh -o BatchMode=yes "$h" timedatectl show -p NTPSynchronized --value)"
done

cat <<'EOF'

The web UIs are not reachable from outside: the security group opens port 22
and nothing else. Tunnel instead of widening it --

    ssh -F infra/ssh_config -L 8080:localhost:8080 -L 9870:localhost:9870 master

then http://localhost:8080 (Spark) and http://localhost:9870 (HDFS).

Next: scripts/campaign.sh preflight
EOF
