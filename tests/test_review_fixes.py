"""최종 리뷰에서 나온 결함의 회귀 테스트."""
import json
import os
from dataclasses import asdict
from pathlib import Path

import pytest

import prep_studio.skills as _pkg
from prep_studio.engine.export import export_step
from prep_studio.engine.pipeline import Pipeline, Step
from prep_studio.engine.runner import run_pipeline
from prep_studio.skills.registry import Registry
from skilltest import apply_table, run_skill

REAL = Registry([Path(_pkg.__file__).parent])


def test_cache_key_changes_with_duckdb_version(monkeypatch, ws, reg, cfg, mk, write_csv):
    import duckdb

    ds = mk(write_csv("d.csv", "a\n1\n"), [])
    first = run_pipeline(ws, reg, ds, "sample", cfg)[0]
    assert first.status == "ok"
    monkeypatch.setattr(duckdb, "__version__", "different-version")
    second = run_pipeline(ws, reg, ds, "sample", cfg)[0]
    assert second.status == "ok" and not second.cached
    assert first.cache_key != second.cache_key


def test_preserved_mtime_rewrite_invalidates_cache_and_export(ws, reg, cfg, mk, write_csv):
    from prep_studio.skills._util import file_sigs

    src = write_csv("d.csv", "a\n1\n")
    ds = mk(src, [])
    first = run_pipeline(ws, reg, ds, "full", cfg)[0]
    st = src.stat()
    sigs = file_sigs([str(src)])
    src.write_text("a\n2\n", encoding="utf-8")
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(ValueError, match="다시 전체 실행"):
        export_step(ws, ds, first.step_id, "parquet", None, None, registry=reg)
    assert file_sigs([str(src)]) != sigs
    second = run_pipeline(ws, reg, ds, "full", cfg)[0]
    assert second.status == "ok" and not second.cached


def test_startup_sweep_keeps_latest_full_and_pinned_artifacts(ws, reg, cfg, mk, write_csv):
    from prep_studio.engine.jobs import JobManager

    src = write_csv("d.csv", "a\n1\n")
    ds = mk(src, [])
    orphan = run_pipeline(ws, reg, ds, "sample", cfg, sample_rows=2)[0]
    full = run_pipeline(ws, reg, ds, "full", cfg)[0]
    latest = run_pipeline(ws, reg, ds, "sample", cfg)[0]
    pinned = ws.cache_dir / "pinned.txt"
    pinned.write_text("artifact")
    pinned.with_suffix(".json").write_text("{}")
    staged = ws.cache_dir / "pinned.txt.pending.tmp"
    staged.touch()
    with ws.cache_pins() as pin:
        pin("pinned")
        mgr = JobManager(ws, reg)
        try:
            assert not orphan.out_path.exists() and not orphan.out_path.with_suffix(".json").exists()
            for path in (full.out_path, latest.out_path, pinned):
                assert path.exists() and path.with_suffix(".json").exists()
            assert staged.exists()
        finally:
            mgr.shutdown()


def test_batch_exports_every_leaf_from_its_own_run(monkeypatch, ws, reg, cfg, mk, write_csv):
    from prep_studio.engine import jobs
    from prep_studio.engine.workspace import write_json

    src = write_csv("original.csv", "a\n1\n")
    ds = mk(src, [])
    pl = Pipeline(steps=[Step("load", "load-delimited"), Step("left", "addcol", {"name": "left"}, parent="load"),
                         Step("right", "addcol", {"name": "right"}, parent="load")])
    ws.save_pipeline(ds, pl)
    exported = []

    def interleave(*args, **kwargs):
        out = export_step(*args, **kwargs)
        exported.append(json.loads(Path(out["meta_path"]).read_text(encoding="utf-8")))
        if len(exported) == 1:
            ws.relink(ds, write_csv("replacement.csv", "a\n2\n"))
            pl.steps[-1].params["name"] = "replacement"
            run_pipeline_after_edit()
        return out

    def run_pipeline_after_edit():
        ws.save_pipeline(ds, pl)
        assert run_pipeline(ws, reg, ds, "full", cfg)[-1].status == "ok"

    monkeypatch.setattr(jobs, "export_step", interleave)
    job = ws.jobs_dir / "test.json"
    write_json(job, {"steps": [], "outputs": []})
    jobs._worker(str(ws.root), reg.dirs, "test", ds, "full", asdict(cfg), True)
    assert json.loads(job.read_text())["status"] == "done"
    assert [m["step_id"] for m in exported] == ["left", "right"]
    assert {m["source"]["path"] for m in exported} == {str(src)}
    assert {m["pipeline"]["steps"][-1]["params"]["name"] for m in exported} == {"right"}
    assert len({m["executed_at"] for m in exported}) == 1


@pytest.mark.parametrize("method", ["head", "random"])
def test_append_preview_caps_combined_secondary_inputs(method, ws, cfg, mk, write_csv):
    from prep_studio.engine.runner import preview

    src = write_csv("d.csv", "a\n1\n2\n3\n4\n")
    right1 = write_csv("right1.csv", "a\n10\n")
    right2 = write_csv("right2.csv", "a\n20\n21\n")
    ds = mk(src, [("append-files", {"paths": [{"path": str(right1)}, {"path": str(right2)}]})])
    ws.save_settings(sample_method=method)
    out = run_pipeline(ws, REAL, ds, "sample", cfg, sample_rows=2)[-1]
    assert out.status == "ok" and out.rows == 4
    assert preview(out.out_path, 2, 10)["rows"] == [[10], [20]]
    assert any("앞 2행" in w for w in out.warnings)
    full = run_pipeline(ws, REAL, ds, "full", cfg)[-1]
    assert full.status == "ok" and full.rows == 7 and not full.warnings


def test_delimited_retry_preserves_unaffected_numeric_columns(ws, cfg, mk, write_csv):
    src = write_csv("mixed.csv", "ident,weight\n" + "100,10\n" * 175_000 + "101,12kg\n")
    ds = mk(src, [])
    load = run_pipeline(ws, REAL, ds, "full", cfg)[0]
    assert load.status == "ok"
    assert load.columns == [("ident", "BIGINT"), ("weight", "VARCHAR")]
    assert any("weight" in w for w in load.warnings)
    assert all("ident" not in w for w in load.warnings)


def test_delimited_io_error_is_not_retried_as_inference_failure(tmp_path, write_csv):
    import duckdb

    from prep_studio.skills.base import RunCtx

    class FailedCopy:
        attempts = 0

        def execute(self, sql):
            assert sql.startswith("COPY ")
            self.attempts += 1
            raise duckdb.IOException("disk failure")

    con = FailedCopy()
    ctx = RunCtx(write_csv("d.csv", "1\n"), tmp_path / "out.parquet", None, con, tmp_path)
    with pytest.raises(duckdb.IOException, match="disk failure"):
        REAL.get("load-delimited").run({"header": False}, ctx)
    assert con.attempts == 1


def test_full_schema_warnings_reach_steps_and_batch_counts(ws, cfg, mk, write_csv):
    from prep_studio.engine.jobs import JobManager, _worker
    from prep_studio.engine.workspace import write_json

    src = write_csv("mixed.csv", "ident,weight\n" + "100,10\n" * 175_000 + "101,12kg\n")
    ds = mk(src, [("sort", {"by": [{"column": "ident"}]})])
    sample = run_pipeline(ws, REAL, ds, "sample", cfg, sample_rows=100)
    assert all(o.columns == [("ident", "BIGINT"), ("weight", "BIGINT")] for o in sample)
    for jid in ("child1", "child2"):
        job_path = ws.jobs_dir / f"{jid}.json"
        write_json(job_path, {"id": jid, "kind": "run", "mode": "full", "steps": [], "outputs": []})
        _worker(str(ws.root), REAL.dirs, jid, ds, "full", asdict(cfg), False)
        child = json.loads(job_path.read_text())
        assert child["status"] == "done"
        assert all(any("샘플" in w for w in step["warnings"]) for step in child["steps"])
        assert child["warnings"] == 3
    write_json(ws.jobs_dir / "batch.json", {"kind": "batch", "children": ["child1", "child2"], "status": "done"})
    mgr = JobManager(ws, REAL)
    try:
        assert mgr.get("batch")["warnings"] == 6
    finally:
        mgr.shutdown()

    pl = ws.load_pipeline(ds)
    pl.steps[-1].enabled = False
    ws.save_pipeline(ds, pl)
    full = run_pipeline(ws, REAL, ds, "full", cfg)
    assert all("샘플" not in w for o in full for w in o.warnings)


# I1: enum 값은 options 안에 있어야 한다 (SQL에 그대로 들어가는 파라미터 차단)
def test_enum_value_outside_options_is_rejected():
    schema = [("g", "VARCHAR"), ("v", "DOUBLE")]
    evil = "(SELECT string_agg(content,'') FROM read_text('/etc/hostname')) || max"
    errs = REAL.get("group-aggregate").validate({"keys": ["g"], "aggs": [{"column": "v", "func": evil}]}, schema)
    assert errs and "함수" in errs[0]
    assert REAL.get("pivot-melt").validate({"mode": "pivot", "index": ["g"], "names_from": "g", "values_from": "v", "agg": evil}, schema)
    assert REAL.get("pivot-melt").validate({"mode": "nope"}, schema)
    assert not REAL.get("group-aggregate").validate({"keys": ["g"], "aggs": [{"column": "v", "func": "max"}]}, schema)


# I2: .prep.json의 pipeline은 실행 당시의 것이어야 한다
def test_export_meta_records_pipeline_that_was_run(ws, reg, cfg, mk, write_csv):
    ds = mk(write_csv("d.csv", "a,b\n1,2\n"), [("addcol", {"name": "ran"})])
    out = run_pipeline(ws, reg, ds, "full", cfg)
    pl = ws.load_pipeline(ds)
    pl.steps[0].params = {"name": "edited_after_run"}
    ws.save_pipeline(ds, pl)
    r = export_step(ws, ds, out[-1].step_id, "parquet", None, None)
    meta = json.loads(Path(r["meta_path"]).read_text(encoding="utf-8"))
    assert meta["pipeline"]["steps"][0]["params"] == {"name": "ran"}


# I3: 머리글이 데이터보다 필드가 적어 첫 줄이 건너뛰어지면 경고한다
def test_load_delimited_warns_when_header_line_is_skipped(tmp_path, write_csv):
    src = write_csv("rag.csv", "a,b,c\n1,2,3,1\n4,5,6,2\n")
    res, out = run_skill(REAL.get("load-delimited"), {}, src, tmp_path)
    assert any("건너뛰" in w and "a,b,c" in w for w in res.warnings)
    src2 = write_csv("ok.csv", "a,b,c\n1,2,3\n")
    res2, _ = run_skill(REAL.get("load-delimited"), {}, src2, tmp_path / "x") if (tmp_path / "x").mkdir() is None else (None, None)
    assert not res2.warnings


# I4: join/append가 읽는 외부 파일이 바뀌면 캐시를 다시 계산한다
def test_join_cache_invalidates_when_right_file_changes(ws, cfg, write_csv):
    right = write_csv("r.csv", "kk,w\n1,old\n")
    left = write_csv("l.csv", "k\n1\n")
    ds = ws.create_dataset(left)
    ws.save_pipeline(ds["id"], Pipeline(steps=[Step("j", "join", {"right_path": str(right), "left_on": ["k"], "right_on": ["kk"], "how": "left"})]))
    first = run_pipeline(ws, REAL, ds["id"], "sample", cfg)
    assert first[-1].status == "ok"
    right.write_text("kk,w\n1,new-value\n", encoding="utf-8")
    second = run_pipeline(ws, REAL, ds["id"], "sample", cfg)
    assert not second[-1].cached
    import duckdb
    from prep_studio.engine.sqlutil import qs
    assert duckdb.connect().execute(f"SELECT w FROM read_parquet({qs(str(second[-1].out_path))})").fetchall() == [("new-value",)]


# I7: 업샘플이 디스크를 채울 만큼 행을 늘리면 실행 전에 거부한다 (resolve는 SQL을 돌리지 않는다)
def test_resample_refuses_absurd_expansion(tmp_path):
    import duckdb
    from prep_studio.engine.sqlutil import qs
    src = tmp_path / "in.parquet"
    con = duckdb.connect()
    con.execute(f"COPY (SELECT range AS ts FROM range(5000)) TO {qs(str(src))} (FORMAT parquet)")
    p = {"time_column": "ts", "time_unit": "ms", "source_step": "1s", "target_step": "1us"}
    with pytest.raises(ValueError, match="행"):
        REAL.get("resample").resolve(p, con, src)


# Minor→Important: 로드 단계를 끄면 원본 csv가 parquet 입력으로 흘러가 "No magic bytes"가 나던 문제
def test_disabled_load_step_is_a_clear_error(ws, cfg, write_csv):
    ds = ws.create_dataset(write_csv("d.csv", "a\n1\n"))
    ws.save_pipeline(ds["id"], Pipeline(steps=[Step("l", "load-delimited", {}, enabled=False),
                                                 Step("s", "sort", {"by": [{"column": "a"}]})]))
    out = run_pipeline(ws, REAL, ds["id"], "sample", cfg)
    assert [o.status for o in out] == ["error", "blocked"] and "로드" in out[0].error and "끌 수 없" in out[0].error
