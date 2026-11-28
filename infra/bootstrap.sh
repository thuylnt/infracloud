#!/usr/bin/env bash
# Provision one node: JDK 17, Hadoop 3.3.6, Spark 3.5.3, Python venv.
set -euo pipefail

HADOOP_VER=3.3.6
SPARK_VER=3.5.3
HADOOP_URL="https://archive.apache.org/dist/hadoop/common/hadoop-${HADOOP_VER}/hadoop-${HADOOP_VER}.tar.gz"
SPARK_URL="https://archive.apache.org/dist/spark/spark-${SPARK_VER}/spark-${SPARK_VER}-bin-hadoop3.tgz"

OPT=/opt
REPO="${IC_REPO:-$HOME/infracloud}"
VENV="$HOME/ic-venv"
EXEC_CORES="${IC_EXEC_CORES:-2}"
EXEC_MEM="${IC_EXEC_MEM:-5g}"
DRIVER_MEM="${IC_DRIVER_MEM:-2g}"

say() { printf '\n== %s\n' "$*"; }

say "packages"
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
    openjdk-17-jdk-headless python3-venv python3-pip \
    libzstd-dev libsnappy-dev pdsh git rsync unzip

JAVA_HOME=$(dirname "$(dirname "$(readlink -f "$(command -v java)")")")
say "java: $JAVA_HOME"

say "hadoop ${HADOOP_VER}"
fetch_extract() {
    local url="$1" dir="$2" tgz stage
    tgz=$(mktemp /tmp/ic-XXXXXX.tgz); stage=$(sudo mktemp -d "$OPT/.stage-XXXXXX")
    curl -fsSL --retry 3 "$url" -o "$tgz"
    sudo tar -xzf "$tgz" -C "$stage"
    sudo mv "$stage/$dir" "$OPT/$dir"
    sudo rm -rf "$stage" "$tgz"
}
if [ ! -d "$OPT/hadoop-$HADOOP_VER" ]; then
    fetch_extract "$HADOOP_URL" "hadoop-$HADOOP_VER"
    sudo chown -R root:root "$OPT/hadoop-$HADOOP_VER"
fi
sudo ln -sfn "$OPT/hadoop-$HADOOP_VER" "$OPT/hadoop"

say "spark ${SPARK_VER}"
if [ ! -d "$OPT/spark-$SPARK_VER-bin-hadoop3" ]; then
    fetch_extract "$SPARK_URL" "spark-$SPARK_VER-bin-hadoop3"
fi
sudo ln -sfn "$OPT/spark-$SPARK_VER-bin-hadoop3" "$OPT/spark"

say "environment"
PY4J_ZIP=$(ls "$OPT/spark/python/lib"/py4j-*-src.zip 2>/dev/null | head -1)
[ -n "$PY4J_ZIP" ] || echo "   !! py4j zip not found under $OPT/spark/python/lib"
sudo tee /etc/profile.d/infracloud.sh >/dev/null <<EOF
export JAVA_HOME="$JAVA_HOME"
export HADOOP_HOME=$OPT/hadoop
export SPARK_HOME=$OPT/spark
export HADOOP_CONF_DIR=\$HADOOP_HOME/etc/hadoop
export LD_LIBRARY_PATH=\$HADOOP_HOME/lib/native:\${LD_LIBRARY_PATH:-}
export PATH=\$JAVA_HOME/bin:\$HADOOP_HOME/bin:\$HADOOP_HOME/sbin:\$SPARK_HOME/bin:\$SPARK_HOME/sbin:\$PATH
export PYTHONPATH=\$SPARK_HOME/python:$PY4J_ZIP:\${PYTHONPATH:-}
export PYSPARK_PYTHON=$VENV/bin/python
export PYSPARK_DRIVER_PYTHON=$VENV/bin/python
export PDSH_RCMD_TYPE=ssh
EOF
# shellcheck disable=SC1091
source /etc/profile.d/infracloud.sh

say "python venv"
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
if [ -f "$REPO/requirements.txt" ]; then
    "$VENV/bin/pip" install -q -r "$REPO/requirements.txt"
else
    echo "   !! $REPO/requirements.txt not found, copy the repo across first"
fi

say "hadoop configuration"
HC="$OPT/hadoop/etc/hadoop"
sudo tee "$HC/core-site.xml" >/dev/null <<'EOF'
<?xml version="1.0"?>
<configuration>
  <property><name>fs.defaultFS</name><value>hdfs://master:9000</value></property>
  <!-- Deleted files must free space immediately. With a trash interval set,
       `hdfs dfs -rm` only moves a directory to .Trash and the disk fills
       anyway, which looks exactly like the leak the cleanup prevents. -->
  <property><name>fs.trash.interval</name><value>0</value></property>
  <property>
    <name>io.compression.codecs</name>
    <value>org.apache.hadoop.io.compress.GzipCodec,org.apache.hadoop.io.compress.DefaultCodec,org.apache.hadoop.io.compress.SnappyCodec,org.apache.hadoop.io.compress.Lz4Codec,org.apache.hadoop.io.compress.ZStandardCodec</value>
  </property>
</configuration>
EOF

sudo tee "$HC/hdfs-site.xml" >/dev/null <<'EOF'
<?xml version="1.0"?>
<configuration>
  <!-- Held constant across every run: replication changes write I/O and
       network traffic, both of which are measured quantities here. -->
  <property><name>dfs.replication</name><value>2</value></property>
  <property><name>dfs.namenode.name.dir</name><value>file:///var/lib/hdfs/nn</value></property>
  <property><name>dfs.datanode.data.dir</name><value>file:///data/hdfs/dn</value></property>
  <property><name>dfs.blocksize</name><value>134217728</value></property>
  <property><name>dfs.permissions.enabled</name><value>false</value></property>
</configuration>
EOF

sudo tee "$HC/workers" >/dev/null <<'EOF'
worker1
worker2
worker3
EOF
sudo sed -i "s|^# export JAVA_HOME=.*|export JAVA_HOME=$JAVA_HOME|" "$HC/hadoop-env.sh"
grep -q "^export JAVA_HOME=" "$HC/hadoop-env.sh" || \
    echo "export JAVA_HOME=$JAVA_HOME" | sudo tee -a "$HC/hadoop-env.sh" >/dev/null
grep -q "^export HADOOP_LOG_DIR=" "$HC/hadoop-env.sh" || \
    echo "export HADOOP_LOG_DIR=/var/lib/hdfs/logs" | sudo tee -a "$HC/hadoop-env.sh" >/dev/null

sudo mkdir -p /var/lib/hdfs/nn
sudo chown -R "$USER:$USER" /var/lib/hdfs

say "spark configuration"
if mountpoint -q /data 2>/dev/null || [ "$(hostname)" = "master" ]; then
    sudo mkdir -p /data/spark-local
    sudo chown "$USER:$USER" /data /data/spark-local
else
    echo "   !! /data is not a mounted volume on $(hostname), and this is not"
    echo "      the master. Refusing to create it on the root disk. Read"
    echo "      /var/log/cloud-init-output.log, then \`lsblk\`."
fi
sudo tee "$OPT/spark/conf/spark-defaults.conf" >/dev/null <<EOF
spark.master                       spark://master:7077
spark.eventLog.enabled             true
spark.eventLog.dir                 hdfs://master:9000/spark-logs
spark.history.fs.logDirectory      hdfs://master:9000/spark-logs
spark.local.dir                    /data/spark-local
spark.executor.cores               $EXEC_CORES
spark.executor.memory              $EXEC_MEM
spark.driver.memory                $DRIVER_MEM
spark.sql.files.maxPartitionBytes  134217728
spark.shuffle.spill.compress       true
spark.broadcast.compress           true
EOF
sudo tee "$OPT/spark/conf/spark-env.sh" >/dev/null <<EOF
export JAVA_HOME="$JAVA_HOME"
export HADOOP_CONF_DIR=$OPT/hadoop/etc/hadoop
export LD_LIBRARY_PATH=$OPT/hadoop/lib/native:\${LD_LIBRARY_PATH:-}
export SPARK_WORKER_CORES=$EXEC_CORES
export SPARK_WORKER_MEMORY=$EXEC_MEM
export SPARK_LOCAL_DIRS=/data/spark-local
EOF
sudo tee "$OPT/spark/conf/workers" >/dev/null <<'EOF'
worker1
worker2
worker3
EOF

say "verification"
echo "-- hadoop checknative (zstd and snappy must say true) --"
"$OPT/hadoop/bin/hadoop" checknative -a 2>/dev/null | sed 's/^/   /' || true
cat <<'NOTE'

   If zstd says false, stop and fix it before generating any data. zstd is
   one of the four codecs under study; discovering at hour six that it never
   worked costs the campaign, not the afternoon.
NOTE

echo "-- python can import pyspark (needed by campaign.sh datasets/calibrate) --"
if "$VENV/bin/python" -c "import pyspark; print('   pyspark', pyspark.__version__)"; then
    :
else
    cat <<NOTE
   !! The venv cannot import pyspark. PySpark is not pip-installed here by
      design. It comes from the Spark tarball via PYTHONPATH, set in
      /etc/profile.d/infracloud.sh. Either this shell has not sourced that
      file, or the py4j zip was not found. Runs launched through spark-submit
      would still work; dataset generation and preflight would not.
NOTE
fi

echo "-- clock --"
timedatectl show -p NTPSynchronized --value | sed 's/^/   NTPSynchronized=/'
cat <<'NOTE'
   Must be yes. The monitoring joins per-node time series to run windows by
   timestamp; a node whose clock drifts contributes its samples to the wrong
   run, and nothing in the output says so.
NOTE

say "done on $(hostname). Next: infra/start_cluster.sh on the master."
