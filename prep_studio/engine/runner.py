import hashlib
import json
import math
import os
import time
import uuid
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime
from decimal import Decimal
from pathlib import Path

from ..skills.base import RunCtx, SkillResult
from .pipeline import check_order, resolve_parents, with_default_load
from .resources import DuckConfig, connect
from .sqlutil import IN, qs
from .workspace import Workspace, write_json


CACHE_ENGINE_VERSION = 1  # 실행 방식이나 공용 헬퍼가 바뀌어 이전 캐시를 재사용할 수 없으면 올린다


@dataclass
class StepOutcome:
    step_id: str
    status: str  # ok | error | blocked | disabled
    cache_key: str | None = None
    out_path: Path | None = None
    rows: int | None = None
    columns: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    error: str | None = None
    seconds: float = 0.0
    cached: bool = False
    skill: str | None = None
    skill_version: int | None = None
    parent: str | None = None  # 입력을 받은 단계 id (None=원본). 분기 구조를 결과에서 복원하는 데 쓴다

    def to_json(self) -> dict:
        d = dict(self.__dict__)
        d["out_path"] = str(self.out_path) if self.out_path else None
        d["columns"] = [list(c) for c in self.columns]
        return d


def _sha(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:24]


def source_key(path: Path) -> str:
    st = Path(path).stat()
    return _sha("src", str(path), st.st_size, st.st_mtime_ns)


def step_key(parent: str, skill_id: str, version: int, params: dict, mode: str, sample_rows: int | None, extra: list | None = None, *, skill_source: str) -> str:
    return _sha(CACHE_ENGINE_VERSION, parent, skill_id, version, skill_source, params, mode, sample_rows, extra or [])


def _describe(con, path: Path) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({qs(str(path))})").fetchall()]


def _count(con, path: Path) -> int:
    return con.execute(f"SELECT count(*) FROM read_parquet({qs(str(path))})").fetchone()[0]


def _tmp(path: Path) -> Path:
    return path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")


def _execute_step(ws, skill, step, cur: Path, out: Path, sample_rows, con, sample_method="head"):
    """캐시 miss일 때 단계를 실행해 out에 쓰고 SkillResult를 돌려준다."""
    tmp = _tmp(out)
    if skill.kind == "table":
        schema = _describe(con, cur)
        errs = skill.validate(step.params, schema)  # resolve가 데이터를 읽기 전에 파라미터부터 거른다
        if errs:
            raise ValueError("; ".join(errs))
        params = skill.resolve(step.params, con, cur)
        errs = skill.validate(params, schema)
        if errs:
            raise ValueError("; ".join(errs))
        sql = skill.sql(params, schema).replace(IN, f"read_parquet({qs(str(cur))})")
        con.execute(f"COPY (SELECT * FROM ({sql})) TO {qs(str(tmp))} (FORMAT parquet)")
        os.replace(tmp, out)
        return skill.report(params, con, cur, out)
    errs = skill.validate(step.params, None)
    if errs:
        raise ValueError("; ".join(errs))
    res = skill.run(step.params, RunCtx(cur, tmp, sample_rows, con, ws.tmp_dir, sample_method))
    os.replace(tmp, out)
    return res or SkillResult()


def run_pipeline(ws: Workspace, reg, dataset_id: str, mode: str, cfg: DuckConfig, *,
                 on_step=None, sample_rows: int | None = None, pin_cache_key=None) -> list[StepOutcome]:
    ds = ws.get_dataset(dataset_id)
    src = Path(ds["source_path"])
    if not src.exists():
        raise FileNotFoundError(f"source 파일을 찾을 수 없습니다: {src}")
    user_pl = ws.load_pipeline(dataset_id)
    pl = with_default_load(user_pl, src, reg)
    errs = check_order(pl, reg)
    if errs:
        raise ValueError("; ".join(errs))
    n_sample = (sample_rows or ws.settings.sample_rows) if mode == "sample" else None
    method = ws.settings.sample_method if n_sample else "head"
    st = src.stat()  # 실행 당시 원본 서명: 내보내기 메타와 '원본이 바뀌었는지' 판단에 쓴다
    source = {"path": str(src), "size": st.st_size, "mtime_ns": st.st_mtime_ns}
    with (ws.cache_pins() if pin_cache_key is None else nullcontext(pin_cache_key)) as pin:
        con = connect(cfg)
        try:
            outcomes = _run_steps(ws, reg, pl, src, mode, n_sample, method, con, on_step, pin)
        finally:
            con.close()
        ws.save_outcomes(dataset_id, {"mode": mode, "sample_rows": n_sample, "sample_method": method, "finished_at": time.time(),
                                      "source": source,
                                      "pipeline": json.loads(user_pl.to_json()),  # 내보내기 메타는 실행 당시 파이프라인을 기록한다
                                      "steps": [o.to_json() for o in outcomes]})
    return outcomes


def _run_steps(ws, reg, pl, src, mode, n_sample, method, con, on_step, pin_cache_key) -> list[StepOutcome]:
    outcomes: list[StepOutcome] = []
    # 노드별 상태: id -> (결과 경로, 캐시 키, 실패 여부, 샘플링이 이미 적용됐는지). 분기마다 독립이다.
    root = (src, source_key(src), False, False)
    state: dict[str, tuple] = {}

    def emit(o: StepOutcome):
        outcomes.append(o)
        if on_step:
            on_step(o)

    for step, par in zip(pl.steps, resolve_parents(pl.steps)):
        cur, cur_key, failed, sampled = state[par] if par else root
        if failed:
            state[step.id] = (cur, cur_key, True, sampled)
            emit(StepOutcome(step.id, "blocked", parent=par))
            continue
        if not step.enabled and reg.get(step.skill).kind == "load":
            state[step.id] = (cur, cur_key, True, sampled)  # 로드를 끄면 이 분기의 이후 단계가 원본 텍스트를 표로 읽게 된다
            emit(StepOutcome(step.id, "error", error="로드 단계는 끌 수 없습니다 (삭제하거나 다른 로드 스킬로 바꾸세요)", skill=step.skill, parent=par))
            continue
        if not step.enabled:
            o = StepOutcome(step.id, "disabled", cur_key, cur, parent=par)
            if cur.suffix == ".parquet":
                o.rows, o.columns = _count(con, cur), _describe(con, cur)
            state[step.id] = (cur, cur_key, False, sampled)
            emit(o)
            continue
        t0 = time.time()
        try:
            skill, skill_source = reg.get_with_identity(step.skill)
            # 무작위 샘플은 텍스트 단계에서 줄을 자르지 않고 로드 단계에서 뽑는다 (앞부분만 남으면 무작위가 아니다)
            rows_cap = None if sampled or (method == "random" and skill.kind == "text") else n_sample
            cap_key = f"random:{rows_cap}" if rows_cap and method == "random" else rows_cap  # 앞부분 샘플의 캐시 키는 예전과 같다
            key = step_key(cur_key, skill.id, skill.version, step.params, mode, cap_key, skill.cache_extra(step.params),
                           skill_source=skill_source)
            pin_cache_key(key)
            out = ws.cache_dir / f"{key}{'.txt' if skill.kind == 'text' else '.parquet'}"
            meta = ws.cache_dir / f"{key}.json"
            cached = out.exists() and meta.exists()
            if cached:
                res = json.loads(meta.read_text(encoding="utf-8"))
            else:
                r = _execute_step(ws, skill, step, cur, out, rows_cap, con, method)
                res = {"warnings": r.warnings, "stats": r.stats}
                write_json(meta, res)
            o = StepOutcome(step.id, "ok", key, out, warnings=res["warnings"], stats=res["stats"], cached=cached,
                            skill=skill.id, skill_version=skill.version, parent=par)
            if out.suffix == ".parquet":
                o.rows, o.columns = _count(con, out), _describe(con, out)
                if not o.columns:
                    raise ValueError("결과에 컬럼이 없습니다 (빈 파일이거나 모든 컬럼이 제거됨)")
            o.seconds = time.time() - t0
            state[step.id] = (out, key, False, sampled or rows_cap is not None)
            emit(o)
        except Exception as e:  # 한 단계의 실패가 서버/워커를 죽이지 않는다 (같은 분기의 뒤 단계만 건너뜀)
            state[step.id] = (cur, cur_key, True, sampled)
            emit(StepOutcome(step.id, "error", error=(str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}"), seconds=time.time() - t0, skill=step.skill, parent=par))
    return outcomes


def _jsonable(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime, date, dtime)):
        return v.isoformat()
    return str(v)


def preview(path: Path, offset: int, limit: int, col_offset: int = 0, col_limit: int = 200) -> dict:
    import duckdb
    with duckdb.connect() as con:
        p = qs(str(path))
        cols = _describe(con, Path(path))
        shown = cols[col_offset:col_offset + col_limit]
        sel = ", ".join('"' + c.replace('"', '""') + '"' for c, _ in shown) or "NULL"
        rows = con.execute(f"SELECT {sel} FROM read_parquet({p}) LIMIT {max(0, int(limit))} OFFSET {max(0, int(offset))}").fetchall()
        total = _count(con, Path(path))
    return {"columns": [{"name": c, "type": t} for c, t in shown],
            "rows": [[_jsonable(v) for v in r] for r in rows] if shown else [],
            "total_rows": total, "total_columns": len(cols)}
