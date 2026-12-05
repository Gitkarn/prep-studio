import json
import time
from pathlib import Path

import pytest

from prep_studio.engine.jobs import JobManager

TERMINAL = {"done", "error", "cancelled"}


@pytest.fixture
def jm(ws, reg):
    m = JobManager(ws, reg, cores=8, ram_bytes=8 * 2**30)
    yield m
    m.shutdown()


def wait(jm, jid, states=TERMINAL, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = jm.get(jid)
        if j["status"] in states:
            return j
        time.sleep(0.1)
    raise AssertionError(f"timeout: {jm.get(jid)}")


def test_run_job_completes_and_reports_steps(jm, mk, write_csv):
    ds = mk(write_csv("d.csv", "a\n1\n2\n"), [("addcol", {})])
    j = wait(jm, jm.submit_run(ds, "sample"))
    assert j["status"] == "done" and [s["status"] for s in j["steps"]] == ["ok", "ok"] and j["steps"][-1]["rows"] == 2


def test_cancel_running_job(jm, mk, write_csv):
    ds = mk(write_csv("d.csv", "a\n1\n"), [("slow", {"seconds": 60})])
    jid = jm.submit_run(ds, "sample")
    wait(jm, jid, {"running"})
    jm.cancel(jid)
    assert wait(jm, jid)["status"] == "cancelled"
    assert not jm._running


def _targets(write_csv):
    return [str(write_csv("t1.csv", "a,b\n1,2\n")), str(write_csv("t2.csv", "a\n5\n")), str(write_csv("t3.csv", "z\n9\n"))]


def test_batch_one_bad_file_others_finish(jm, ws, mk, write_csv):
    src = mk(write_csv("s.csv", "a\n1\n"), [("needcol", {"col": "a"})])
    b = wait(jm, jm.submit_batch(src, _targets(write_csv), "copy_run"))
    kids = [jm.get(c) for c in b["children"]]
    assert b["status"] == "done" and sorted(k["status"] for k in kids) == ["done", "done", "error"]
    bad = next(k for k in kids if k["status"] == "error")
    assert "a" in bad["error"]
    assert len([p for k in kids for p in k["outputs"]]) == 2 and all(Path(p).exists() for k in kids for p in k["outputs"])


def test_batch_exports_every_branch_leaf(jm, ws, mk, write_csv):
    from prep_studio.engine.pipeline import Pipeline, Step
    src = mk(write_csv("s.csv", "a\n1\n"), [("addcol", {"name": "c"})])
    ws.save_pipeline(src, Pipeline(steps=[Step("s0", "addcol", {"name": "c"}), Step("b1", "addcol", {"name": "x"}, True, "s0"),
                                          Step("b2", "noop", {}, True, "s0")]))
    b = wait(jm, jm.submit_batch(src, [str(write_csv("t1.csv", "a\n1\n2\n"))], "copy_run"))
    outs = [p for c in b["children"] for p in jm.get(c)["outputs"]]
    assert b["status"] == "done" and sorted(Path(p).name for p in outs) == ["t1.b1.prep.parquet", "t1.b2.prep.parquet"]
    import json
    meta = json.loads(Path(outs[0]).with_suffix(".json").read_text(encoding="utf-8"))
    assert [s["id"] for s in meta["steps"]][:2] == ["load-auto", "s0"] and len(meta["steps"]) == 3  # 다른 분기는 제외


def test_preflight_reports_schema_mismatch(jm, mk, write_csv):
    src = mk(write_csv("s.csv", "a\n1\n"), [("needcol", {"col": "a"})])
    res = jm.preflight(src, _targets(write_csv))
    assert [r["ok"] for r in res] == [True, True, False] and "a" in res[2]["error"]


def test_batch_copy_only_creates_datasets_no_outputs(jm, ws, mk, write_csv):
    src = mk(write_csv("s.csv", "a\n1\n"), [("noop", {})])
    b = wait(jm, jm.submit_batch(src, _targets(write_csv), "copy"))
    assert b["status"] == "done" and b["children"] == [] and len(ws.list_datasets()) == 4
    assert not any(ws.outputs_dir.rglob("*.parquet"))
    assert all(len(ws.load_pipeline(d["id"]).steps) == 1 for d in ws.list_datasets())


def test_batch_output_name_collision(jm, ws, mk, write_csv, tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    (tmp_path / "a" / "x.csv").write_text("v\n1\n"); (tmp_path / "b" / "x.csv").write_text("v\n2\n")
    src = mk(write_csv("s.csv", "v\n1\n"), [("noop", {})])
    b = wait(jm, jm.submit_batch(src, [str(tmp_path / "a" / "x.csv"), str(tmp_path / "b" / "x.csv")], "copy_run"))
    names = sorted(p.name for k in b["children"] for p in map(Path, jm.get(k)["outputs"]))
    assert names == ["x.prep.parquet", "x.prep_2.parquet"]


def test_stale_running_job_marked_error_on_restart(ws, reg):
    (ws.jobs_dir / "old.json").write_text(json.dumps({"id": "old", "kind": "run", "status": "running", "steps": [], "children": [], "created_at": 1}))
    m = JobManager(ws, reg, cores=4, ram_bytes=2**32)
    try:
        assert m.get("old")["status"] == "error"
    finally:
        m.shutdown()


def test_max_workers_setting_applies_without_restart(jm, ws):
    ws.save_settings(max_workers=3)
    assert jm.cap["batch"] == 3 and jm.cap["interactive"] == 1
