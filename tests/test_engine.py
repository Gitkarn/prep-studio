import os
import threading

import duckdb
import pytest

from prep_studio.engine.pipeline import Pipeline, Step, check_order, with_default_load
from prep_studio.engine.runner import preview, run_pipeline, source_key

CSV = "a,b\n1,2\n3,4\n"


def test_cache_reuse_and_partial_rerun(ws, reg, cfg, write_csv, mk):
    ds = mk(write_csv("d.csv", CSV), [("addcol", {"name": "c"}), ("addcol", {"name": "d"}), ("addcol", {"name": "e"})])
    first = run_pipeline(ws, reg, ds, "sample", cfg)
    assert [o.status for o in first] == ["ok"] * 4 and not any(o.cached for o in first)
    assert [o.cached for o in run_pipeline(ws, reg, ds, "sample", cfg)] == [True] * 4
    pl = ws.load_pipeline(ds)
    pl.steps[2].params = {"name": "zz"}
    ws.save_pipeline(ds, pl)
    assert [o.cached for o in run_pipeline(ws, reg, ds, "sample", cfg)] == [True, True, True, False]
    assert [c for c, _ in first[-1].columns] == ["a", "b", "c", "d", "e"]


def test_error_blocks_downstream(ws, reg, cfg, write_csv, mk):
    ds = mk(write_csv("d.csv", CSV), [("noop", {}), ("needcol", {"col": "nope"}), ("noop", {})])
    out = run_pipeline(ws, reg, ds, "sample", cfg)
    assert [o.status for o in out] == ["ok", "ok", "error", "blocked"]
    assert "nope" in out[2].error


def test_disabled_step_passthrough(ws, reg, cfg, write_csv, mk):
    ds = mk(write_csv("d.csv", CSV), [("addcol", {"name": "c"}), ("addcol", {"name": "d"})])
    pl = ws.load_pipeline(ds)
    pl.steps[1].enabled = False
    ws.save_pipeline(ds, pl)
    out = run_pipeline(ws, reg, ds, "sample", cfg)
    assert out[2].status == "disabled" and out[2].out_path == out[1].out_path


def test_sample_vs_full(ws, reg, cfg, write_csv, mk):
    p = write_csv("big.csv", "a\n" + "\n".join(str(i) for i in range(1000)) + "\n")
    ds = mk(p, [("noop", {})])
    assert run_pipeline(ws, reg, ds, "sample", cfg, sample_rows=100)[-1].rows == 100
    assert run_pipeline(ws, reg, ds, "full", cfg)[-1].rows == 1000


def test_source_key_changes_with_mtime(write_csv):
    p = write_csv("d.csv", CSV)
    k = source_key(p)
    os.utime(p, ns=(1, 1))
    assert source_key(p) != k


def test_header_only_and_empty_file(ws, reg, cfg, write_csv, mk):
    ds = mk(write_csv("h.csv", "a,b\n"), [("noop", {})])
    out = run_pipeline(ws, reg, ds, "sample", cfg)
    assert [o.status for o in out] == ["ok", "ok"] and out[-1].rows == 0
    ds2 = mk(write_csv("e.csv", ""), [("noop", {})])
    out2 = run_pipeline(ws, reg, ds2, "sample", cfg)
    assert out2[0].status == "error" and out2[1].status == "blocked"


def test_odd_source_path(ws, reg, cfg, write_csv, mk):
    ds = mk(write_csv("it's 한글 data.csv", CSV), [("noop", {})])
    assert run_pipeline(ws, reg, ds, "sample", cfg)[-1].rows == 2


def test_atomic_cache_write(ws, reg, cfg, write_csv, mk):
    ds = mk(write_csv("d.csv", CSV), [("addcol", {})])
    res = []
    ts = [threading.Thread(target=lambda: res.append(run_pipeline(ws, reg, ds, "sample", cfg))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert all(o.status == "ok" for r in res for o in r)
    assert duckdb.connect().execute(f"select count(*) from read_parquet('{res[0][-1].out_path}')").fetchone()[0] == 2


def test_check_order_and_default_load(reg, tmp_path):
    bad = Pipeline(steps=[Step("a", "noop", {}), Step("b", "load-delimited", {})])
    assert check_order(bad, reg)
    p = with_default_load(Pipeline(steps=[Step("a", "noop", {})]), tmp_path / "x.csv", reg)
    assert [s.skill for s in p.steps] == ["load-delimited", "noop"]


def test_pipeline_json_roundtrip():
    p = Pipeline(steps=[Step("a", "noop", {"x": 1}, enabled=False)])
    assert Pipeline.from_json(p.to_json()) == p


def test_preview_columns_capped(tmp_path):
    cols = ", ".join(f"1 AS c{i}" for i in range(3000))
    pq = tmp_path / "wide.parquet"
    duckdb.connect().execute(f"COPY (SELECT {cols}) TO '{pq}' (FORMAT parquet)")
    r = preview(pq, 0, 10, col_limit=200)
    assert len(r["columns"]) == 200 and r["total_columns"] == 3000 and r["total_rows"] == 1


def test_cache_invalidates_for_skill_override_edit_and_engine_version(ws, cfg, mk, write_csv, monkeypatch, caplog):
    import os
    from pathlib import Path

    from prep_studio.engine import runner
    from prep_studio.skills.registry import Registry

    builtins = Path(runner.__file__).resolve().parents[1] / "skills"
    registry = Registry([builtins, ws.skills_dir])
    ds = mk(write_csv("source.csv", "a\n1\n"), [("sort", {"by": [{"column": "a"}]})])
    original = runner.run_pipeline(ws, registry, ds, "full", cfg)[-1]
    override = ws.skills_dir / "sort.py"
    code = (
        "from prep_studio.skills.base import Skill\n"
        "from prep_studio.engine.sqlutil import IN\n"
        "class S(Skill):\n"
        "    id = 'sort'; name = 'override'; category = 'test'; kind = 'table'; version = 1\n"
        "    def sql(self, params, schema):\n"
        "        return f'SELECT *, 2 AS marker FROM {IN}'\n"
        "SKILL = S()\n"
    )
    override.write_text(code)
    registry.reload()
    custom = runner.run_pipeline(ws, registry, ds, "full", cfg)[-1]
    assert custom.cache_key != original.cache_key and not custom.cached
    assert runner.preview(custom.out_path, 0, 1)["rows"] == [[1, 2]]
    assert "overrides" in caplog.text and str(override) in caplog.text
    st = override.stat()
    override.write_text(code.replace("2 AS marker", "3 AS marker"))
    os.utime(override, ns=(st.st_atime_ns, st.st_mtime_ns))
    registry.reload()
    edited = runner.run_pipeline(ws, registry, ds, "full", cfg)[-1]
    assert runner.preview(edited.out_path, 0, 1)["rows"] == [[1, 3]]
    assert edited.cache_key != custom.cache_key and not edited.cached
    monkeypatch.setattr(runner, "CACHE_ENGINE_VERSION", runner.CACHE_ENGINE_VERSION + 1)
    versioned = runner.run_pipeline(ws, registry, ds, "full", cfg)[-1]
    assert versioned.cache_key != edited.cache_key and not versioned.cached


@pytest.mark.parametrize("text_skill", ["decode-text", "fix-delimiters"])
def test_head_sample_with_text_step_keeps_multiline_csv_record(ws, cfg, mk, write_csv, text_skill):
    from pathlib import Path

    from prep_studio.skills import load_delimited
    from prep_studio.skills.registry import Registry

    registry = Registry([Path(load_delimited.__file__).parent])
    src = write_csv("multiline.csv", 'id,message\n1,"first\nsecond\nthird"\n2,last\n')
    ds = mk(src, [(text_skill, {}), ("load-delimited", {"delimiter": ","})])
    full = run_pipeline(ws, registry, ds, "full", cfg)
    assert full[-1].status == "ok" and full[-1].rows == 2
    sampled = run_pipeline(ws, registry, ds, "sample", cfg, sample_rows=1)
    assert sampled[-1].status == "ok", sampled[-1].error
    assert sampled[-1].rows == 1
    assert preview(sampled[-1].out_path, 0, 1)["rows"] == [[1, "first\nsecond\nthird"]]
