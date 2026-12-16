import fcntl
import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

import duckdb

from .pipeline import Pipeline, resolve_parents, with_default_load
from .resources import DuckConfig, connect
from .sqlutil import qs
from .workspace import Workspace


def unique_path(path: Path, claim: bool = False) -> Path:
    """x.prep.parquet 이 있으면 x.prep_2.parquet, x.prep_3.parquet …
    claim=True면 빈 파일을 O_EXCL로 만들어 이름을 예약한다 (동시 실행이 같은 이름을 고르지 않도록)."""
    i = 1
    while True:
        cand = path if i == 1 else path.with_name(f"{path.stem}_{i}{path.suffix}")
        try:
            if claim:
                os.close(os.open(cand, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            elif cand.exists():
                raise FileExistsError
            return cand
        except FileExistsError:
            i += 1


def lineage(steps: list[dict], step_id: str) -> list[dict]:
    """내보내는 단계까지의 경로(원본 쪽부터). 다른 분기의 단계는 포함하지 않는다. 옛 결과(parent 없음)는 목록 순서를 따른다."""
    if not any("parent" in s for s in steps):
        i = next(i for i, s in enumerate(steps) if s["step_id"] == step_id)
        return steps[:i + 1]
    by_id, out, cur = {s["step_id"]: s for s in steps}, [], step_id
    seen = set()
    while cur in by_id:
        if cur in seen:
            raise ValueError(f"단계 '{cur}'의 내보내기 경로에 순환이 있습니다")
        seen.add(cur)
        out.append(by_id[cur])
        cur = by_id[cur].get("parent")
    return out[::-1]


def meta_path(data: Path) -> Path:
    """x.prep.parquet -> x.prep.parquet.json (같은 이름의 parquet·csv가 메타를 서로 덮어쓰지 않게)"""
    return data.with_name(data.name + ".json")


def _pipeline_lineage(pipeline, src, registry, step_id):
    steps = with_default_load(pipeline, src, registry).steps
    return lineage([{**asdict(s), "step_id": s.id, "parent": parent}
                    for s, parent in zip(steps, resolve_parents(steps))], step_id)


def _check_fresh(ws, dataset_id, src, res, step_id, registry, expected_finished_at):
    stale = "전체 실행 뒤 설정·원본이 바뀌었거나 새 결과가 있습니다. 다시 전체 실행하거나 내보내기 창을 다시 여세요"
    if expected_finished_at is not None and res.get("finished_at") != expected_finished_at:
        raise ValueError(stale)
    try:
        st = src.stat()
        current = ws.load_pipeline(dataset_id)
        previous = Pipeline.from_json(json.dumps(res["pipeline"]))
        before = _pipeline_lineage(previous, src, registry, step_id)
        after = _pipeline_lineage(current, src, registry, step_id)
    except (OSError, KeyError) as e:
        raise ValueError(stale) from e
    source = {"path": str(src), "size": st.st_size, "mtime_ns": st.st_mtime_ns, "ctime_ns": st.st_ctime_ns}
    recorded = lineage(res["steps"], step_id) if any(s["step_id"] == step_id for s in res["steps"]) else []
    if (res.get("source") != source or current.version != previous.version or not after or before != after
            or [s["step_id"] for s in after] != [s["step_id"] for s in recorded]):
        raise ValueError(stale)


def export_step(ws: Workspace, dataset_id: str, step_id: str, fmt: str, dir: Path | None, name: str | None,
                overwrite: bool = False, *, unique: bool = False, registry=None,
                expected_finished_at: float | None = None, res: dict | None = None, cfg: DuckConfig | None = None) -> dict:
    ds = ws.get_dataset(dataset_id)
    src = Path(ds["source_path"] if res is None else res["source"]["path"])
    if res is None:
        res = ws.load_outcomes(dataset_id, "full")
    if res.get("mode") != "full":
        raise ValueError("전체 실행 결과가 없습니다. 먼저 '전체 실행'을 하세요 (샘플 결과는 내보낼 수 없습니다)")
    if registry is not None:
        _check_fresh(ws, dataset_id, src, res, step_id, registry, expected_finished_at)
    step = next((s for s in res["steps"] if s["step_id"] == step_id), None)
    if not step or step["status"] not in ("ok", "disabled") or not step["out_path"] or not step["out_path"].endswith(".parquet"):
        raise ValueError(f"단계 '{step_id}'의 표 결과가 없습니다")
    if not Path(step["out_path"]).exists():
        raise ValueError("캐시가 삭제되었습니다. 다시 실행하세요")
    if name is not None and (name in ("", ".", "..") or re.search(r"[\\/]", name)):
        raise ValueError("내보내기 이름에는 경로 구분자나 '..'를 쓸 수 없습니다 (폴더는 '폴더' 칸에 입력)")
    if fmt not in ("parquet", "csv"):
        raise ValueError("형식은 parquet 또는 csv입니다")
    out_dir = Path(dir) if dir else ws.outputs_dir / re.sub(r"[\\/]", "_", ds["name"])
    if out_dir.resolve() == src.resolve().parent:
        raise ValueError("원본 파일이 있는 폴더에는 내보낼 수 없습니다")
    source = res.get("source")  # 실행 당시 원본 (내보내는 지금 원본이 바뀌었거나 없어도 실제로 쓴 데이터를 기록)
    if not source:  # 실행 때 서명을 남기지 않던 예전 결과
        st = src.stat() if src.exists() else None
        source = {"path": str(src), "size": st and st.st_size, "mtime_ns": st and st.st_mtime_ns, "ctime_ns": st and st.st_ctime_ns}
    out_dir.mkdir(parents=True, exist_ok=True)
    data = out_dir / f"{name or src.stem}.prep.{fmt}"
    info = {
        "dataset": ds["name"], "step_id": step_id,
        "pipeline": res.get("pipeline") or json.loads(ws.load_pipeline(dataset_id).to_json()),
        "source": source,
        "steps": [{"id": s["step_id"], "skill": s.get("skill"), "skill_version": s.get("skill_version"), "status": s["status"],
                   "rows": s["rows"], "columns": len(s["columns"]), "warnings": s["warnings"]} for s in lineage(res["steps"], step_id)],
        "executed_at": res.get("finished_at"), "exported_at": time.time(),
    }
    with tempfile.TemporaryDirectory(prefix=".prep-export-", dir=out_dir) as staging:
        tmp, tmp_meta, backup = (Path(staging) / name for name in ("data", "meta", "previous"))
        with (duckdb.connect() if cfg is None else connect(cfg)) as con:
            con.execute(f"COPY (SELECT * FROM read_parquet({qs(step['out_path'])})) TO {qs(str(tmp))} "
                        f"(FORMAT {'parquet' if fmt == 'parquet' else 'csv, HEADER'})")
        directory = os.open(out_dir, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            if unique:
                data = unique_path(data)
            elif data.exists() and not overwrite:
                raise FileExistsError(f"이미 있는 파일입니다: {data}")
            meta = meta_path(data)
            tmp_meta.write_text(json.dumps({"data_file": data.name, **info}, ensure_ascii=False, indent=2), encoding="utf-8")
            if data.exists():
                try:
                    os.link(data, backup)
                except OSError:
                    shutil.copy2(data, backup)
            os.replace(tmp, data)
            try:
                os.replace(tmp_meta, meta)
            except BaseException:
                if backup.exists():
                    os.rename(backup, data)
                else:
                    data.unlink()
                raise
        finally:
            os.close(directory)
    return {"data_path": str(data), "meta_path": str(meta)}
