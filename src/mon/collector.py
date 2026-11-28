"""Per-node system monitor: one row per sample into sysmetrics.csv."""

from __future__ import annotations

import argparse
import os
import re
import signal
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "src"))

from common import schema  # noqa: E402

SECTOR_BYTES = 512

DISK_EXCLUDE = re.compile(r"^(loop|ram|zram|dm-|md|sr|fd)")
NET_EXCLUDE = re.compile(r"^(lo|veth|docker|br-|virbr|tun|tap|cni|flannel|dummy)")


def read_cpu() -> dict:
    """Cumulative jiffies from /proc/stat, aggregated over all cores."""
    with open("/proc/stat", encoding="ascii") as fh:
        for line in fh:
            if line.startswith("cpu "):
                v = [int(x) for x in line.split()[1:]]
                v += [0] * (8 - len(v))
                return {
                    "usr": v[0] + v[1],
                    "sys": v[2] + v[5] + v[6],
                    "idle": v[3],
                    "iowait": v[4],
                    "steal": v[7],
                }
    raise RuntimeError("/proc/stat has no aggregate 'cpu ' line")


def read_disk(include: re.Pattern | None) -> dict:
    """Cumulative bytes read/written over the real block devices."""
    read_b = write_b = 0
    with open("/proc/diskstats", encoding="ascii") as fh:
        for line in fh:
            f = line.split()
            if len(f) < 10:
                continue
            name = f[2]
            if include is not None:
                if not include.search(name):
                    continue
            else:
                if DISK_EXCLUDE.match(name):
                    continue
                if not os.path.exists(f"/sys/block/{name}"):
                    continue
            read_b += int(f[5]) * SECTOR_BYTES
            write_b += int(f[9]) * SECTOR_BYTES
    return {"disk_read": read_b, "disk_write": write_b}


def read_net(include: re.Pattern | None) -> dict:
    """Cumulative bytes received/transmitted over the real interfaces."""
    rx = tx = 0
    with open("/proc/net/dev", encoding="ascii") as fh:
        for line in fh:
            if ":" not in line:
                continue
            name, rest = line.split(":", 1)
            name = name.strip()
            if include is not None:
                if not include.search(name):
                    continue
            elif NET_EXCLUDE.match(name):
                continue
            f = rest.split()
            rx += int(f[0])
            tx += int(f[8])
    return {"net_rx": rx, "net_tx": tx}


def read_mem() -> int:
    """Bytes in use, defined as MemTotal - MemAvailable."""
    total = avail = 0
    with open("/proc/meminfo", encoding="ascii") as fh:
        for line in fh:
            if line.startswith("MemTotal:"):
                total = int(line.split()[1]) * 1024
            elif line.startswith("MemAvailable:"):
                avail = int(line.split()[1]) * 1024
            if total and avail:
                break
    return max(total - avail, 0)


def snapshot(disk_re, net_re) -> dict:
    s = {"t": time.time()}
    s.update(read_cpu())
    s.update(read_disk(disk_re))
    s.update(read_net(net_re))
    s["mem"] = read_mem()
    return s


def _rate(now: dict, prev: dict, key: str, dt: float) -> float:
    """Per-second rate, clamped at zero."""
    return max(now[key] - prev[key], 0) / dt


def sample_row(now: dict, prev: dict, host: str, cores: int) -> dict:
    dt = now["t"] - prev["t"]
    jiffies = sum(max(now[k] - prev[k], 0)
                  for k in ("usr", "sys", "idle", "iowait", "steal"))
    pct = (lambda k: 100.0 * max(now[k] - prev[k], 0) / jiffies) if jiffies \
        else (lambda k: "")

    return {
        "ts_utc": schema.utc_now(),
        "host": host,
        "cpu_cores": cores,
        "cpu_usr_pct": pct("usr"),
        "cpu_sys_pct": pct("sys"),
        "cpu_iowait_pct": pct("iowait"),
        "cpu_steal_pct": pct("steal"),
        "cpu_idle_pct": pct("idle"),
        "disk_read_bytes_s": _rate(now, prev, "disk_read", dt),
        "disk_write_bytes_s": _rate(now, prev, "disk_write", dt),
        "net_rx_bytes_s": _rate(now, prev, "net_rx", dt),
        "net_tx_bytes_s": _rate(now, prev, "net_tx", dt),
        "mem_used_bytes": now["mem"],
    }

_STOP = False


def _on_signal(signum, frame):  # noqa: ARG001
    global _STOP
    _STOP = True


def check_clock() -> str:
    """Warn if this node's clock is not disciplined."""
    try:
        import subprocess
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized",
                              "--value"], capture_output=True, text=True,
                             timeout=5)
        value = out.stdout.strip()
        if value == "yes":
            return ""
        if value:
            return ("clock is not NTP-synchronised on this host, run "
                    "`sudo timedatectl set-ntp true` before the campaign")
    except Exception:
        pass
    return "could not verify clock synchronisation (timedatectl unavailable)"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="CSV to append to; include the host name in "
                                  "the filename when collecting per node")
    ap.add_argument("--interval", type=float, default=1.0,
                    help="seconds between samples (default 1.0)")
    ap.add_argument("--duration", type=float, default=0.0,
                    help="stop after N seconds; 0 = run until SIGINT/SIGTERM")
    ap.add_argument("--disk-include", help="regex of block devices to count; "
                                           "default: whole disks only")
    ap.add_argument("--net-include", help="regex of interfaces to count; "
                                          "default: all physical ones, e.g. ens5")
    ap.add_argument("--self-test", action="store_true",
                    help="print 3 samples to stdout and exit, touching no file")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if args.interval < 1.0 and not args.self_test:
        print("error: --interval below 1.0s is not supported; sysmetrics "
              "timestamps have second resolution (see schema.py)",
              file=sys.stderr)
        return 2

    if not Path("/proc/stat").exists():
        print("error: /proc is not available: this collector needs Linux "
              "(on Windows, run it inside WSL or on the cluster nodes)",
              file=sys.stderr)
        return 2

    disk_re = re.compile(args.disk_include) if args.disk_include else None
    net_re = re.compile(args.net_include) if args.net_include else None
    host = schema.hostname()
    cores = os.cpu_count() or 1

    if args.self_test:
        prev = snapshot(disk_re, net_re)
        for _ in range(3):
            time.sleep(args.interval)
            now = snapshot(disk_re, net_re)
            row = sample_row(now, prev, host, cores)
            print("  ".join(f"{k}={v if isinstance(v, (str, int)) else f'{v:.1f}'}"
                            for k, v in row.items()))
            prev = now
        warn = check_clock()
        print(f"\nclock: {warn or 'NTP-synchronised'}")
        return 0

    if not args.out:
        ap.error("--out is required (or use --self-test)")

    writer = schema.CsvWriter(args.out, schema.SYSMETRIC_COLUMNS)
    warn = check_clock()
    if warn and not args.quiet:
        print(f"WARNING: {warn}", file=sys.stderr)
    if not args.quiet:
        print(f"collecting on {host} ({cores} cores) every {args.interval}s "
              f"-> {args.out}", flush=True)

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    t0 = time.time()
    prev = snapshot(disk_re, net_re)
    n = 0
    i = 1
    while not _STOP:
        due = t0 + i * args.interval
        delay = due - time.time()
        if delay > 0:
            time.sleep(delay)
        elif delay < -args.interval:
            i = int((time.time() - t0) / args.interval) + 1
            continue
        i += 1

        now = snapshot(disk_re, net_re)
        writer.append(sample_row(now, prev, host, cores))
        prev = now
        n += 1

        if args.duration and (time.time() - t0) >= args.duration:
            break

    if not args.quiet:
        print(f"\nstopped after {n} samples ({time.time() - t0:.0f}s)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
