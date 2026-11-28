"""Synthetic dataset generator, the single source of truth for the study's data."""

from __future__ import annotations

import base64
import random
from datetime import datetime, timezone
from typing import Dict, Iterator, List

POOL_SEED = 20261112
N_IPS = 5000
N_PATHS = 2000

_METHODS = ["GET"] * 70 + ["POST"] * 20 + ["PUT"] * 6 + ["DELETE"] * 4
_STATUSES = [200] * 80 + [404] * 8 + [301] * 6 + [500] * 4 + [403] * 2
_SEGMENTS = [
    "api", "v1", "v2", "users", "products", "orders", "cart", "search",
    "static", "assets", "img", "css", "js", "admin", "report", "health",
    "session", "auth", "token", "catalog", "reviews", "shipping",
]
_BASE_EPOCH = 1_793_000_000


def _build_ip_pool(rng: random.Random, n: int) -> List[str]:
    seen = set()
    out = []
    while len(out) < n:
        ip = f"10.{rng.randrange(256)}.{rng.randrange(256)}.{rng.randrange(1, 255)}"
        if ip not in seen:
            seen.add(ip)
            out.append(ip)
    return out


def _build_path_pool(rng: random.Random, n: int) -> List[str]:
    out = []
    for _ in range(n):
        depth = rng.choice([1, 2, 2, 3, 3, 4])
        parts = [rng.choice(_SEGMENTS) for _ in range(depth)]
        if rng.random() < 0.35:
            parts.append(str(rng.randrange(1000, 99999)))
        out.append("/" + "/".join(parts))
    return out

_pool_rng = random.Random(POOL_SEED)
IP_POOL = _build_ip_pool(_pool_rng, N_IPS)
PATH_POOL = _build_path_pool(_pool_rng, N_PATHS)

BYTES_PER_LINE = {"log": 83, "repetitive": 103, "random": 117}
APPROX_LINE_BYTES = BYTES_PER_LINE["log"]

_TS_CACHE: Dict[int, str] = {}


def _ts(epoch: int) -> str:
    out = _TS_CACHE.get(epoch)
    if out is None:
        out = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if len(_TS_CACHE) > 100_000:
            _TS_CACHE.clear()
        _TS_CACHE[epoch] = out
    return out


def gen_log_lines(
    n: int,
    seed: int = 0,
    start_index: int = 0,
    entropy_hex_chars: int = 12,
) -> Iterator[str]:
    """Yield `n` realistic log lines."""
    rng = random.Random(seed)
    randrange = rng.randrange
    random_ = rng.random
    getrandbits = rng.getrandbits
    ip_pool, path_pool = IP_POOL, PATH_POOL
    methods, statuses = _METHODS, _STATUSES
    bits = 4 * entropy_hex_chars
    width = entropy_hex_chars

    for i in range(n):
        idx = start_index + i
        ts = _ts(_BASE_EPOCH + idx // 10)

        ip = ip_pool[randrange(N_IPS)]
        method = methods[randrange(100)]
        path = path_pool[int(random_() ** 3 * N_PATHS)]
        status = statuses[randrange(100)]
        nbytes = int(200 * (1.0 / (random_() + 0.02)))
        token = format(getrandbits(bits), f"0{width}x") if bits else ""

        yield f"{ts} {ip} {method} {path} {status} {nbytes} sess={token}"


def gen_repetitive_lines(n: int, seed: int = 0, start_index: int = 0) -> Iterator[str]:
    """Near-best case for compression: one template, a tiny varying counter."""
    rng = random.Random(seed)
    for i in range(n):
        yield (
            "2026-11-12T08:00:00Z 10.0.0.1 GET /api/v2/health 200 128 "
            f"sess=000000000000000000000000 seq={(start_index + i) % 1000:04d} "
            f"flag={rng.randrange(2)}"
        )


def gen_random_lines(n: int, seed: int = 0, start_index: int = 0) -> Iterator[str]:
    """Worst case: uniformly random bytes, base64 encoded."""
    rng = random.Random(seed)
    randbytes = rng.randbytes
    b64encode = base64.b64encode
    for _ in range(n):
        yield b64encode(randbytes(87)).decode("ascii")

PROFILES = {
    "log": gen_log_lines,
    "repetitive": gen_repetitive_lines,
    "random": gen_random_lines,
}


def make_sample(profile: str, target_bytes: int, seed: int = 0, **kwargs) -> bytes:
    """Build an in-memory sample of ~`target_bytes` for the micro-benchmark."""
    if profile not in PROFILES:
        raise KeyError(f"unknown profile {profile!r}; expected {sorted(PROFILES)}")
    gen = PROFILES[profile]
    chunks: List[bytes] = []
    total = 0
    index = 0
    batch = 50_000
    while total < target_bytes:
        lines = list(gen(batch, seed=seed + index, start_index=index, **kwargs))
        blob = ("\n".join(lines) + "\n").encode("utf-8")
        chunks.append(blob)
        total += len(blob)
        index += batch
    data = b"".join(chunks)
    if len(data) > target_bytes:
        cut = data.rfind(b"\n", 0, target_bytes)
        data = data[: cut + 1] if cut > 0 else data[:target_bytes]
    return data


def lines_for_bytes(target_bytes: int, profile: str = "log") -> int:
    """How many lines approximate `target_bytes`, used to size HDFS datasets."""
    return max(1, target_bytes // BYTES_PER_LINE[profile])

if __name__ == "__main__":
    for name in PROFILES:
        sample = make_sample(name, 200_000)
        nlines = sample.count(b"\n")
        print(f"--- {name}: {len(sample)} bytes, {nlines} lines, "
              f"{len(sample) / nlines:.1f} bytes/line")
        for line in sample.split(b"\n")[:3]:
            print("   ", line.decode())
