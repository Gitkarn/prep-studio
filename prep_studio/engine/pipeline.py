import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_LOAD = {".csv": "load-delimited", ".tsv": "load-delimited", ".txt": "load-delimited",
                ".parquet": "load-parquet", ".pq": "load-parquet", ".json": "load-json",
                ".ndjson": "load-json", ".log": "load-log",
                ".xlsx": "load-excel"}


@dataclass
class Step:
    id: str
    skill: str
    params: dict = field(default_factory=dict)
    enabled: bool = True
    parent: str | None = None  # None = 목록에서 바로 앞 단계. 다른 단계 id를 주면 거기서 갈라진 분기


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


def resolve_parents(steps: list[Step], errs: list[str] | None = None) -> list[str | None]:
    """각 단계의 실제 부모 id (맨 앞은 None=원본 파일). 부모는 목록에서 앞에 있어야 한다."""
    seen: set[str] = set()
    out: list[str | None] = []
    for i, s in enumerate(steps):
        par = s.parent or None
        if par is None or par not in seen:
            if par is not None and errs is not None:
                errs.append(f"{i + 1}번째 단계({s.skill}): 부모 단계 '{par}'가 없거나 뒤에 있습니다")
            par = steps[i - 1].id if i else None
        out.append(par)
        seen.add(s.id)
    return out


def check_order(p: Pipeline, reg, source: Path | None = None) -> list[str]:
    """각 경로(원본→단계→…)가 text* → load(≤1) → table* 이고 분기는 load 이후에서만. 위반 사유 목록.
    source를 주면 기본 load를 끼운 뒤 검사한다 (분기가 load-auto를 부모로 가리킬 수 있다)."""
    errs: list[str] = []
    kinds: dict[str, str] = {}
    for s in p.steps:
        try:
            kinds[s.id] = reg.get(s.skill).kind
        except KeyError as e:
            errs.append(str(e.args[0]))
    if errs:
        return errs
    if source is not None:
        p = with_default_load(p, source, reg)
        kinds = {s.id: reg.get(s.skill).kind for s in p.steps}
    if len({s.id for s in p.steps}) != len(p.steps):
        return ["단계 id가 중복되었습니다"]
    parents = resolve_parents(p.steps, errs)
    top: dict[str, tuple[int, int]] = {}  # id -> (경로의 최대 rank, 경로의 load 수)
    nkids: dict[str | None, int] = {}
    for i, (s, par) in enumerate(zip(p.steps, parents), 1):
        kind = kinds[s.id]
        last, loads = top.get(par, (0, 0))
        if _RANK[kind] < last:
            errs.append(f"{i}번째 단계({s.skill}): {kind} 스킬은 이전 종류의 스킬 앞에 올 수 없습니다 (순서: text → load → table)")
        loads += kind == "load"
        if loads > 1 and "load 스킬은 하나만 쓸 수 있습니다" not in errs:
            errs.append("load 스킬은 하나만 쓸 수 있습니다")
        top[s.id] = (max(last, _RANK[kind]), loads)
        nkids[par] = nkids.get(par, 0) + 1
    for s in p.steps:
        if nkids.get(s.id, 0) > 1 and kinds[s.id] == "text":
            errs.append(f"단계 '{s.id}'({s.skill}): text 스킬 뒤에서는 분기할 수 없습니다 (load 이후부터 분기 가능)")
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
