# InfraCloud: Experimental Evaluation of Data Compression in Apache Spark

Measuring when compressing data helps a Spark job and when it only burns CPU,
at two independent levels: data at rest in HDFS (**storage**) and data
exchanged between tasks during a shuffle (**communication**).

Three workloads with different resource profiles, five codecs, four dataset
sizes and four on/off configurations give a matrix of 73 cells, each run at
least three times on a four-node AWS cluster: **243 runs, all successful**.
The raw measurements are in this repository.

Course project, Cloud and Big Data, Master 2, University of Science and
Technology of Hanoi, 2025-2026.

## Students

| Name | Student ID |
|---|---|
| Le Nghiem Thanh Thuy | 2540023 |
| Pham Tien Nhat | 2540090 |
| Lea Antonietti | ES2640026 |
| Vu Ha Vy | 2540112 |

## Directory Structure

| Directory | Contents |
|---|---|
| `config/` | every experimental parameter: sizes, codecs, configurations, repetitions, seed |
| `infra/` | the CloudFormation template that creates the cluster, and the scripts that provision and start the nodes |
| `src/gen/` | the deterministic dataset generator |
| `src/apps/` | the three Spark workloads: I/O-bound, CPU-bound, balanced |
| `src/micro/` | codec benchmark outside Spark |
| `src/mon/`, `src/common/` | per-second system monitor, run planner, CSV schema |
| `scripts/` | campaign driver, validation, figures |
| `results/` | the measurements: 243 runs, the micro-benchmark, the figures |
| `report/` | the technical report |

## The experiment

| Workload | What it does | Profile |
|---|---|---|
| `a1_io` | scans every record, cheap filter, counts per IP | I/O-bound |
| `a2_cpu` | matches every record against 25 regex signatures | CPU-bound |
| `a3_balanced` | parses, sorts the whole dataset, writes it back | balanced |

| Configuration | Storage | Communication |
|---|---|---|
| C0 | off | off |
| C1 | on | off |
| C2 | off | on |
| C3 | on | on |

Codecs: none, snappy, lz4, gzip, zstd. Dataset sizes: 1, 2, 5, 10 GiB.
Cluster: 4 × `m7i-flex.large` (2 vCPU, 8 GiB), Hadoop 3.3.6, Spark 3.5.3.

## How to run

Python 3.10 to 3.12. PySpark 3.5.3 does not work on 3.14.

Redraw every figure from the committed measurements.

```bash
pip install -r requirements.txt
python scripts/plot_results.py --results-dir results/main
python scripts/check_runs.py results/main/runs.csv --summary
```

Run the three Spark applications for real, in local mode, on a small
generated dataset. Needs PySpark and a JDK but no cluster and no AWS
account, and takes a few minutes:

```bash
pip install pyspark==3.5.3
scripts/ci_smoke.sh
```

Run the codec benchmark:

```bash
python src/micro/micro_bench.py
```

Reproduce the whole campaign, which needs an AWS account. The 243 runs
take about twelve hours between them, plus cluster setup and dataset
generation:

```bash
aws cloudformation deploy --template-file infra/cluster.yaml \
    --stack-name ic-cluster --parameter-overrides DataVolumeGiB=100
bash infra/bootstrap.sh          # on each of the four nodes
bash infra/start_cluster.sh      # on the master
scripts/campaign.sh datasets
scripts/campaign.sh run
scripts/campaign.sh analyse
```

The campaign is resumable: run identifiers are hashes of the fields that
identify a run, so re-issuing the same command continues where it stopped.

## Results files

The 20 generated datasets, about 47 GiB, are not included: they are
rebuilt by `scripts/campaign.sh datasets` from the seed and the sizes in
`config/experiment.yaml`. Every number the study uses is in the tables
below.

| File | One row is |
|---|---|
| `results/main/runs.csv` | one Spark run: duration, checksum, Spark counters |
| `results/main/run_metrics.csv` | CPU, disk and network integrated over one run, per node |
| `results/main/datasets.csv` | one generated dataset: stored bytes, files, codec |
| `results/main/shuffle_metrics.csv` | one run's shuffle timings, read back out of the Spark event logs |
| `results/micro/ec2/` | codec ratio and throughput measured on a cluster node |
| `results/main/figures/` | one PNG and one CSV per figure; the CSV holds the exact numbers plotted |
| `report/figs/` | AWS console views of the spread placement group, for the report's appendix on cluster evidence |
