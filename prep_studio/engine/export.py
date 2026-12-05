import json
import os
import re
import time
from pathlib import Path

import duckdb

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
    while cur in by_id:
        out.append(by_id[cur])
        cur = by_id[cur].get("parent")
    return out[::-1]


def export_step(ws: Workspace, dataset_id: str, step_id: str, fmt: str, dir: Path | None, name: str | None,
                overwrite: bool = False, *, unique: bool = False) -> dict:
    ds = ws.get_dataset(dataset_id)
    src = Path(ds["source_path"])
    res = ws.load_outcomes(dataset_id)
    if res.get("mode") != "full":
        raise ValueError("전체 실행 결과가 없습니다. 먼저 '전체 실행'을 하세요 (샘플 결과는 내보낼 수 없습니다)")
    step = next((s for s in res["steps"] if s["step_id"] == step_id), None)
    if not step or step["status"] not in ("ok", "disabled") or not step["out_path"] or not step["out_path"].endswith(".parquet"):
        raise ValueError(f"단계 '{step_id}'의 표 결과가 없습니다")
    if not Path(step["out_path"]).exists():
        raise ValueError("캐시가 삭제되었습니다. 다시 실행하세요")
    if name is not None and (name in ("", ".", "..") or re.search(r"[\\/]", name)):
        raise ValueError("내보내기 이름에는 경로 구분자나 '..'를 쓸 수 없습니다 (폴더는 '폴더' 칸에 입력)")
    out_dir = Path(dir) if dir else ws.outputs_dir / re.sub(r"[\\/]", "_", ds["name"])
    if out_dir.resolve() == src.resolve().parent:
        raise ValueError("원본 파일이 있는 폴더에는 내보낼 수 없습니다")
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = {"parquet": "parquet", "csv": "csv"}[fmt]
    data = out_dir / f"{name or src.stem}.prep.{ext}"
    if unique:
        data = unique_path(data, claim=True)
    elif data.exists() and not overwrite:
        raise FileExistsError(f"이미 있는 파일입니다: {data}")
    meta = data.with_suffix(".json")
    tmp = data.with_name(data.name + ".tmp")
    con = duckdb.connect()
    con.execute(f"COPY (SELECT * FROM read_parquet({qs(step['out_path'])})) TO {qs(str(tmp))} "
                f"(FORMAT {'parquet' if fmt == 'parquet' else 'csv, HEADER'})")
    con.close()
    os.replace(tmp, data)
    st = src.stat()
    info = {
        "data_file": data.name, "dataset": ds["name"], "step_id": step_id,
        "pipeline": res.get("pipeline") or json.loads(ws.load_pipeline(dataset_id).to_json()),
        "source": {"path": str(src), "size": st.st_size, "mtime_ns": st.st_mtime_ns},
        "steps": [{"id": s["step_id"], "skill": s.get("skill"), "skill_version": s.get("skill_version"), "status": s["status"],
                   "rows": s["rows"], "columns": len(s["columns"]), "warnings": s["warnings"]} for s in lineage(res["steps"], step_id)],
        "executed_at": res.get("finished_at"), "exported_at": time.time(),
    }
    meta.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"data_path": str(data), "meta_path": str(meta)}
