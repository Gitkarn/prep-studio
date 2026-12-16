import json

import pytest

from prep_studio.engine.export import export_step, unique_path
from prep_studio.engine.runner import run_pipeline


def full_run(ws, reg, cfg, mk, write_csv, steps=None):
    src = write_csv("d.csv", "a,b\n1,2\n3,4\n")
    ds = mk(src, steps or [("addcol", {"name": "c"})])
    out = run_pipeline(ws, reg, ds, "full", cfg)
    return ds, src, out


def test_unique_path(tmp_path):
    p = tmp_path / "x.prep.parquet"
    assert unique_path(p) == p
    p.write_text("")
    assert unique_path(p) == tmp_path / "x.prep_2.parquet"
    (tmp_path / "x.prep_2.parquet").write_text("")
    assert unique_path(p) == tmp_path / "x.prep_3.parquet"


def test_export_refuses_overwrite_and_never_writes_source_dir(ws, reg, cfg, mk, write_csv):
    ds, src, out = full_run(ws, reg, cfg, mk, write_csv)
    before = sorted(p.name for p in src.parent.iterdir())
    r = export_step(ws, ds, out[-1].step_id, "parquet", None, None)
    assert r["data_path"].endswith("d.prep.parquet") and r["meta_path"].endswith("d.prep.parquet.json")
    assert ws.outputs_dir in __import__("pathlib").Path(r["data_path"]).parents
    with pytest.raises(FileExistsError):
        export_step(ws, ds, out[-1].step_id, "parquet", None, None)
    assert export_step(ws, ds, out[-1].step_id, "parquet", None, None, overwrite=True)
    with pytest.raises(ValueError, match="원본"):
        export_step(ws, ds, out[-1].step_id, "parquet", src.parent, None)
    assert sorted(p.name for p in src.parent.iterdir()) == before


def test_export_requires_full_run(ws, reg, cfg, mk, write_csv):
    src = write_csv("d.csv", "a\n1\n")
    ds = mk(src, [("noop", {})])
    out = run_pipeline(ws, reg, ds, "sample", cfg)
    with pytest.raises(ValueError, match="전체 실행"):
        export_step(ws, ds, out[-1].step_id, "parquet", None, None)


def test_export_meta_contents_and_csv(ws, reg, cfg, mk, write_csv, tmp_path):
    ds, src, out = full_run(ws, reg, cfg, mk, write_csv)
    dest = tmp_path / "dest"
    r = export_step(ws, ds, out[-1].step_id, "csv", dest, "result")
    assert open(r["data_path"]).read().splitlines()[0] == "a,b,c"
    meta = json.load(open(r["meta_path"]))
    assert meta["source"]["size"] == src.stat().st_size and meta["source"]["path"] == str(src)
    assert meta["pipeline"]["steps"][0]["skill"] == "addcol"
    assert [s["rows"] for s in meta["steps"]] == [2, 2] and meta["steps"][1]["skill_version"] == 1


@pytest.mark.parametrize("bad", ["../x", "a/b", "..\\x", "..", "/abs/x"])
def test_export_name_cannot_escape_output_dir(ws, reg, cfg, mk, write_csv, bad):
    ds, src, out = full_run(ws, reg, cfg, mk, write_csv)
    before = sorted(p.name for p in src.parent.iterdir())
    with pytest.raises(ValueError, match="이름"):
        export_step(ws, ds, out[-1].step_id, "parquet", None, bad)
    assert sorted(p.name for p in src.parent.iterdir()) == before


def test_export_lineage_rejects_cycle():
    from prep_studio.engine.export import lineage

    with pytest.raises(ValueError, match="순환"):
        lineage([{"step_id": "a", "parent": "b"}, {"step_id": "b", "parent": "a"}], "a")


@pytest.mark.parametrize("target", ["data_path", "meta_path"])
def test_failed_overwrite_preserves_export_pair(ws, reg, cfg, mk, write_csv, tmp_path, monkeypatch, target):
    import os
    from pathlib import Path

    ds, src, out = full_run(ws, reg, cfg, mk, write_csv)
    step_id = out[-1].step_id
    dest = tmp_path / "dest"
    result = export_step(ws, ds, step_id, "csv", dest, None)
    before = {p: p.read_bytes() for p in dest.iterdir()}
    src.write_text("a,b\n100,200\n")
    run_pipeline(ws, reg, ds, "full", cfg)
    replace = os.replace

    def fail_publish(old, new):
        if Path(new) == Path(result[target]):
            raise OSError("injected publication failure")
        return replace(old, new)

    monkeypatch.setattr(os, "replace", fail_publish)
    with pytest.raises(OSError, match="injected"):
        export_step(ws, ds, step_id, "csv", dest, None, overwrite=True)
    assert {p: p.read_bytes() for p in dest.iterdir()} == before
