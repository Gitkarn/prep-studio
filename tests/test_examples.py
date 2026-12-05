import importlib.util
import json
import time
from pathlib import Path

import duckdb
import pytest

from prep_studio.engine.jobs import JobManager
from prep_studio.engine.pipeline import Pipeline, Step
from prep_studio.engine.sqlutil import qs
from prep_studio.engine.workspace import Workspace
from prep_studio.skills.registry import Registry

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"


def load_make():
    spec = importlib.util.spec_from_file_location("make_sample_data", EX / "make_sample_data.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.make


def pipeline(name) -> Pipeline:
    d = json.loads((EX / "pipelines" / f"{name}.json").read_text(encoding="utf-8"))
    return Pipeline(d["version"], [Step(**s) for s in d["steps"]])


def wait(jm, jid, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = jm.get(jid)
        if j["status"] in {"done", "error", "cancelled"}:
            return j
        time.sleep(0.1)
    raise AssertionError(jm.get(jid))


def rows(p):
    return duckdb.connect().execute(f"SELECT * FROM read_parquet({qs(str(p))})").fetchall()


@pytest.fixture
def jm(tmp_path):
    ws = Workspace(tmp_path / "ws")
    m = JobManager(ws, Registry([ROOT / "prep_studio" / "skills"]), cores=8, ram_bytes=8 * 2**30)
    yield ws, m
    m.shutdown()


def test_examples_run_end_to_end(jm, tmp_path):
    ws, m = jm
    f = load_make()(tmp_path / "data")

    # 1) clean_basic를 3개 파일에 일괄 적용: sample_bad만 실패
    src = ws.create_dataset(f["sample_a"])
    ws.save_pipeline(src["id"], pipeline("clean_basic"))
    b = wait(m, m.submit_batch(src["id"], [str(f["sample_a"]), str(f["sample_b"]), str(f["sample_bad"])], "copy_run"))
    kids = [m.get(c) for c in b["children"]]
    by_name = {ws.get_dataset(k["dataset_id"])["name"]: k for k in kids}
    assert {n: k["status"] for n, k in by_name.items()} == {"sample_a.csv": "done", "sample_b.csv": "done", "sample_bad.csv": "error"}
    assert "speed" in by_name["sample_bad.csv"]["error"]
    a = rows(by_name["sample_a.csv"]["outputs"][0])
    assert [r[1] for r in a] == [1_600_000.0, 1_700_000.0, 1_800_000.0] and [r[2] for r in a] == [0.0, 0.5, 1.0]
    assert [r[1] for r in rows(by_name["sample_b.csv"]["outputs"][0])] == [900_000.0, 1_200_000.0]

    # 2) 1ms → 100us 균등 분할: 행은 10배, 합계는 보존
    ds = ws.create_dataset(f["ts_1ms"])
    ws.save_pipeline(ds["id"], pipeline("resample_100us"))
    j = wait(m, m.submit_run(ds["id"], "full", export=True))
    assert j["status"] == "done"
    out = rows(j["outputs"][0])
    assert len(out) == 50 and sum(r[1] for r in out) == pytest.approx(150.0)

    # 3) ndjson: 기본 load(자동)만으로 중첩 필드가 펼쳐진다
    ev = ws.create_dataset(f["events"])
    j = wait(m, m.submit_run(ev["id"], "full", export=True))
    cols = [d[0] for d in duckdb.connect().execute(f"SELECT * FROM read_parquet({qs(j['outputs'][0])})").description]
    assert j["status"] == "done" and len(rows(j["outputs"][0])) == 6 and any("load" in c for c in cols)


def test_branch_example_exports_every_branch(jm, tmp_path):
    """s1(숫자 추출)에서 minmax / zscore 두 갈래로 갈라지고, 갈래마다 결과 파일이 하나씩 나온다."""
    ws, m = jm
    f = load_make()(tmp_path / "data")
    ds = ws.create_dataset(f["sample_a"])
    ws.save_pipeline(ds["id"], pipeline("branch_normalize"))
    j = wait(m, m.submit_run(ds["id"], "full", export=True))
    assert j["status"] == "done" and len(j["outputs"]) == 2
    by = {Path(p).name.split(".")[1]: rows(p) for p in j["outputs"]}
    assert sorted(by) == ["s2", "s3"]
    assert [r[2] for r in by["s2"]] == [0.0, 0.5, 1.0]
    assert [round(r[2], 3) for r in by["s3"]] == [-1.225, 0.0, 1.225]
    assert [r[1] for r in by["s2"]] == [r[1] for r in by["s3"]] == [1_600_000.0, 1_700_000.0, 1_800_000.0]
