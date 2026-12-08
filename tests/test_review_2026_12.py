"""2026-12 리뷰에서 나온 버그들의 회귀 테스트."""
import json
import time
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

import prep_studio.skills as _pkg
from prep_studio.app import create_app
from prep_studio.engine.export import export_step
from prep_studio.engine.jobs import JobManager
from prep_studio.engine.pipeline import Pipeline, Step
from prep_studio.engine.runner import run_pipeline
from prep_studio.skills.registry import Registry
from skilltest import apply_table, run_skill, types_of

REAL = Registry([Path(_pkg.__file__).parent])


def go(id, params, rows, schema, tmp_path):
    return apply_table(REAL.get(id), params, rows, schema, tmp_path)


# ---- 내보내기
def test_export_uses_run_time_source_and_survives_missing_source(ws, reg, cfg, mk, write_csv, tmp_path):
    src = write_csv("d.csv", "a\n1\n2\n")
    ds = mk(src, [("noop", {})])
    run_pipeline(ws, reg, ds, "full", cfg)
    size = src.stat().st_size
    src.write_text("a\n1\n2\n3\n")  # 실행 뒤 원본이 바뀜
    r = export_step(ws, ds, "s0", "parquet", tmp_path / "o", "x")
    assert json.loads(Path(r["meta_path"]).read_text())["source"]["size"] == size
    src.unlink()  # 원본이 없어져도 실행 결과는 내보낼 수 있다
    r = export_step(ws, ds, "s0", "parquet", tmp_path / "o", "y")
    assert Path(r["data_path"]).exists() and Path(r["meta_path"]).exists()


def test_parquet_and_csv_with_same_name_keep_separate_meta(ws, reg, cfg, mk, write_csv, tmp_path):
    ds = mk(write_csv("d.csv", "a\n1\n"), [("noop", {})])
    run_pipeline(ws, reg, ds, "full", cfg)
    a = export_step(ws, ds, "s0", "parquet", tmp_path / "o", "x")
    b = export_step(ws, ds, "s0", "csv", tmp_path / "o", "x")
    assert a["meta_path"] != b["meta_path"]
    assert json.loads(Path(a["meta_path"]).read_text())["data_file"] == "x.prep.parquet"


def test_sample_run_after_full_keeps_full_results_exportable(ws, reg, cfg, mk, write_csv, tmp_path):
    ds = mk(write_csv("d.csv", "a\n1\n"), [("noop", {})])
    run_pipeline(ws, reg, ds, "full", cfg)
    run_pipeline(ws, reg, ds, "sample", cfg)
    assert ws.load_outcomes(ds)["mode"] == "sample" and ws.load_outcomes(ds, "full")["mode"] == "full"
    assert Path(export_step(ws, ds, "s0", "parquet", tmp_path / "o", None)["data_path"]).exists()


# ---- 일괄 실행: 실패한 분기가 있어도 성공한 분기는 저장
def test_batch_saves_successful_branch_when_other_fails(ws, reg, mk, write_csv):
    src = mk(write_csv("s.csv", "a\n1\n"), [("noop", {})])
    ws.save_pipeline(src, Pipeline(steps=[Step("s0", "noop", {}), Step("b1", "addcol", {"name": "x"}, True, "s0"),
                                          Step("b2", "needcol", {"col": "zzz"}, True, "s0")]))
    m = JobManager(ws, reg, cores=8, ram_bytes=8 * 2**30)
    try:
        b = m.submit_batch(src, [str(write_csv("t1.csv", "a\n1\n"))], "copy_run")
        t0 = time.time()
        while m.get(b)["status"] == "running" and time.time() - t0 < 60:
            time.sleep(0.1)
        kid = m.get(m.get(b)["children"][0])
        assert kid["status"] == "error" and [Path(p).name for p in kid["outputs"]] == ["t1.b1.prep.parquet"]
        assert m.get(b)["kids"][0]["id"] == kid["id"]
    finally:
        m.shutdown()


def test_new_sample_run_supersedes_previous(ws, reg, mk, write_csv):
    a = mk(write_csv("a.csv", "a\n1\n"), [("slow", {"seconds": 30})])
    b = mk(write_csv("b.csv", "a\n1\n"), [("noop", {})])
    m = JobManager(ws, reg, cores=8, ram_bytes=8 * 2**30)
    try:
        ja = m.submit_run(a, "sample")
        t0 = time.time()
        while m.get(ja)["status"] == "queued" and time.time() - t0 < 30:
            time.sleep(0.05)
        jb = m.submit_run(b, "sample")
        assert m.get(ja)["status"] == "cancelled"
        while m.get(jb)["status"] not in ("done", "error") and time.time() - t0 < 60:
            time.sleep(0.1)
        assert m.get(jb)["status"] == "done"
    finally:
        m.shutdown()


# ---- API: id 검증, 데이터셋 삭제 시 정리
@pytest.fixture
def client(tmp_home):
    with TestClient(create_app(tmp_home), base_url="http://127.0.0.1") as c:
        yield c


def test_ids_are_validated(client, write_csv):
    ds = client.post("/api/datasets", json={"path": str(write_csv("d.csv", "a\n1\n"))}).json()["id"]
    for bad in ("", "../x", "a/b"):
        assert client.put(f"/api/datasets/{ds}/pipeline", json={"steps": [{"id": bad, "skill": "sort"}]}).status_code == 422
    up = client.post("/api/datasets/upload", files={"file": ("..", b"a\n1\n")})
    assert up.status_code == 200 and up.json()["name"] == "upload"


def test_dot_ids_never_resolve_outside(ws, reg):
    for bad in ("..", ".", "../x", ""):
        with pytest.raises(KeyError):
            ws.get_dataset(bad)
    m = JobManager(ws, reg, cores=2, ram_bytes=2**30)
    try:
        with pytest.raises(FileNotFoundError):
            m.get("../x")
    finally:
        m.shutdown()


def test_delete_dataset_removes_only_unshared_cache(client, write_csv):
    src = write_csv("d.csv", "a\n1\n")
    ids = [client.post("/api/datasets", json={"path": str(src)}).json()["id"] for _ in range(2)]
    for i in ids:
        jid = client.post(f"/api/datasets/{i}/run", json={"mode": "full"}).json()["job_id"]
        t0 = time.time()
        while client.get(f"/api/jobs/{jid}").json()["status"] not in ("done", "error") and time.time() - t0 < 60:
            time.sleep(0.1)
    n = client.get("/api/cache").json()["files"]
    client.delete(f"/api/datasets/{ids[0]}")
    assert client.get("/api/cache").json()["files"] == n  # 같은 원본을 쓰는 다른 데이터셋이 캐시를 공유
    client.delete(f"/api/datasets/{ids[1]}")
    assert client.get("/api/cache").json()["files"] == 0


# ---- 스킬
def test_filter_not_equal_keeps_null_and_in_supports_quoted_comma(tmp_path):
    rows = [("a",), (None,), ("b,c",), ("d",)]
    _, data, _ = go("filter-rows", {"conditions": [{"column": "v", "op": "!=", "value": "a"}]}, rows, "v VARCHAR", tmp_path)
    assert data == [(None,), ("b,c",), ("d",)]
    _, data, _ = go("filter-rows", {"conditions": [{"column": "v", "op": "in", "value": '"b,c", d'}]}, rows, "v VARCHAR", tmp_path)
    assert data == [("b,c",), ("d",)]


def test_join_warns_on_duplicates_and_unmatched(tmp_path):
    right = tmp_path / "r.csv"
    right.write_text("k,x\n1,a\n1,b\n")
    _, data, res = go("join", {"right_path": str(right), "left_on": ["k"], "right_on": ["k"], "how": "left"},
                      [(1,), (2,)], "k BIGINT", tmp_path)
    assert len(data) == 3 and res.stats == {"rows_in": 2, "rows_out": 3, "unmatched": 1} and len(res.warnings) == 2


def test_outlier_clip_keeps_integer_type(tmp_path):
    _, data, _ = go("outliers", {"columns": ["v"], "method": "range", "lower": 1.5, "upper": 9.5, "action": "clip"},
                    [(0,), (5,), (20,)], "v BIGINT", tmp_path)
    assert data == [(2,), (5,), (9,)] and all(isinstance(r[0], int) for r in data)


def test_replace_to_null_and_numeric_match(tmp_path):
    _, data, _ = go("replace-values", {"columns": ["v"], "mapping": [{"from": "x", "to_null": True}]}, [("x",), ("y",)], "v VARCHAR", tmp_path)
    assert data == [(None,), ("y",)]
    _, data, _ = go("replace-values", {"columns": ["v"], "mapping": [{"from": "1", "to": "7"}]}, [(1.0,), (2.0,)], "v DOUBLE", tmp_path)
    assert data == [(7.0,), (2.0,)]


def test_group_aggregate_requires_something():
    assert REAL.get("group-aggregate").validate({}, [("a", "BIGINT")])


def test_random_sample_is_repeatable_and_keeps_order(tmp_path, write_csv):
    src = write_csv("d.csv", "i\n" + "".join(f"{i}\n" for i in range(1000)))
    from prep_studio.skills.base import RunCtx
    outs = []
    for k in range(2):
        out = tmp_path / f"o{k}.parquet"
        REAL.get("load-delimited").run({}, RunCtx(src, out, 10, duckdb.connect(), tmp_path, "random"))
        outs.append([r[0] for r in duckdb.connect().execute(f"SELECT i FROM read_parquet('{out}')").fetchall()])
    assert outs[0] == outs[1] and len(outs[0]) == 10 and outs[0] == sorted(outs[0]) and outs[0] != list(range(10))


def test_load_excel(tmp_path):
    con = duckdb.connect()
    try:
        con.execute("LOAD excel")
    except duckdb.Error:
        pytest.skip("excel 확장 없음 (오프라인)")
    x = tmp_path / "t.xlsx"
    con.execute(f"COPY (SELECT 1 AS a, 'x' AS b) TO '{x}' (FORMAT xlsx, HEADER true)")
    _, out = run_skill(REAL.get("load-excel"), {}, x, tmp_path)
    assert list(types_of(out)) == ["a", "b"]
