import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_LOAD = {".csv": "load-delimited", ".tsv": "load-delimited", ".txt": "load-delimited",
                ".parquet": "load-parquet", ".pq": "load-parquet", ".json": "load-json",
                ".ndjson": "load-json", ".log": "load-log"}


@dataclass
class Step:
    id: str
    skill: str
    params: dict = field(default_factory=dict)
    enabled: bool = True


@dataclass
class Pipeline:
    version: int = 1
    steps: list[Step] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)

    @staticmethod
    def from_json(s: str) -> "Pipeline":
        d = json.loads(s)
        return Pipeline(version=d.get("version", 1), steps=[Step(**x) for x in d.get("steps", [])])


_RANK = {"text": 0, "load": 1, "table": 2}


def check_order(p: Pipeline, reg) -> list[str]:
    """text* → load(≤1) → table*. 위반 사유 목록."""
    errs, last, loads = [], 0, 0
    for i, s in enumerate(p.steps, 1):
        try:
            kind = reg.get(s.skill).kind
        except KeyError as e:
            errs.append(str(e.args[0]))
            continue
        if _RANK[kind] < last:
            errs.append(f"{i}번째 단계({s.skill}): {kind} 스킬은 이전 종류의 스킬 앞에 올 수 없습니다 (순서: text → load → table)")
        last = max(last, _RANK[kind])
        loads += kind == "load"
    if loads > 1:
        errs.append("load 스킬은 하나만 쓸 수 있습니다")
    return errs


def with_default_load(p: Pipeline, source: Path, reg) -> Pipeline:
    steps = list(p.steps)
    kinds = [reg.get(s.skill).kind for s in steps]
    if "load" in kinds:
        return Pipeline(p.version, steps)
    default = DEFAULT_LOAD.get(Path(source).suffix.lower(), "load-delimited")
    pos = next((i for i, k in enumerate(kinds) if k == "table"), len(steps))
    steps.insert(pos, Step(id="load-auto", skill=default))
    return Pipeline(p.version, steps)
