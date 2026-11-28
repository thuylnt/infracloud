"""Uniform wrapper over the compression libraries used by the micro-benchmark."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

import cramjam

BACKEND = f"cramjam {cramjam.__version__}"


@dataclass(frozen=True)
class Codec:
    """One compression algorithm, optionally with a quality level."""

    name: str
    compress: Callable[[bytes, Optional[int]], object]
    decompress: Callable[[object], object]
    default_level: Optional[int] = None
    levels: Sequence[int] = field(default_factory=tuple)

    @property
    def has_levels(self) -> bool:
        return bool(self.levels)


def _identity_compress(data: bytes, level: Optional[int] = None) -> bytes:
    """The 'none' baseline."""
    return data


def _identity_decompress(data: bytes) -> bytes:
    return data


def _mk(mod, supports_level: bool):
    if supports_level:
        def compress(data: bytes, level: Optional[int] = None):
            return mod.compress(data, level=level) if level is not None \
                else mod.compress(data)
    else:
        def compress(data: bytes, level: Optional[int] = None):
            return mod.compress(data)

    def decompress(data):
        return mod.decompress(data)

    return compress, decompress

_snappy_c, _snappy_d = _mk(cramjam.snappy, supports_level=False)
_lz4_c, _lz4_d = _mk(cramjam.lz4, supports_level=True)
_gzip_c, _gzip_d = _mk(cramjam.gzip, supports_level=True)
_zstd_c, _zstd_d = _mk(cramjam.zstd, supports_level=True)

CODECS = {
    "none": Codec("none", _identity_compress, _identity_decompress),
    "snappy": Codec("snappy", _snappy_c, _snappy_d),
    "lz4": Codec("lz4", _lz4_c, _lz4_d, default_level=1, levels=(1, 9, 12)),
    "gzip": Codec("gzip", _gzip_c, _gzip_d, default_level=6, levels=(1, 6, 9)),
    "zstd": Codec("zstd", _zstd_c, _zstd_d, default_level=3, levels=(1, 3, 9, 19)),
}

SHUFFLE_CAPABLE = ("none", "snappy", "lz4", "zstd")


def get(name: str) -> Codec:
    try:
        return CODECS[name]
    except KeyError:
        raise KeyError(
            f"unknown codec {name!r}; expected one of {sorted(CODECS)}"
        ) from None
