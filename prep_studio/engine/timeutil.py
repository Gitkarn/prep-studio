import re

UNIT_NS = {"ns": 1, "us": 1_000, "ms": 1_000_000, "s": 1_000_000_000}
_DUR = {**UNIT_NS, "min": 60_000_000_000, "h": 3_600_000_000_000}
_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(ns|us|ms|s|min|h)\s*$")


def parse_duration(s: str) -> int:
    """'100us' -> 100000 (ns)."""
    m = _RE.match(s or "")
    if not m:
        raise ValueError(f"잘못된 시간 간격: {s!r} (예: 100us, 1ms, 5min)")
    return round(float(m.group(1)) * _DUR[m.group(2)])
