from pathlib import Path

import pytest

from prep_studio.engine.export import lineage
from prep_studio.engine.pipeline import Pipeline, Step, check_order, resolve_parents
from prep_studio.engine.runner import run_pipeline, source_key, step_key
from prep_studio.skills.registry import Registry

CSV = "a,b\n1,2\n3,4\n5,6\n"
REAL = Registry([Path(__file__).parent.parent / "prep_studio" / "skills"])


def S(id, skill, parent=None, **params):
    return Step(id, skill, params, True, parent)


def test_resolve_parents_defaults_to_previous_step():
    steps = [S("a", "noop"), S("b", "noop"), S("c", "noop", parent="a"), S("d", "noop")]
    assert resolve_parents(steps) == [None, "a", "a", "c"]
    errs = []
    assert resolve_parents([S("a", "noop", parent="zz"), S("b", "noop", parent="c"), S("c", "noop")], errs) == [None, "a", "b"]
    assert len(errs) == 2  # 존재하지 않는 부모 / 뒤에 있는 부모


def test_linear_pipeline_keeps_previous_cache_keys(ws, reg, cfg, write_csv, mk):
    """parent 필드 도입 전과 같은 캐시 키를 만든다 (기존 캐시·내보내기 메타가 그대로 유효)."""
    src = write_csv("d.csv", CSV)
    ds = mk(src, [("addcol", {"name": "c"}), ("noop", {})])
    out = run_pipeline(ws, reg, ds, "sample", cfg)
    k0 = source_key(src)
    k1 = step_key(k0, "load-delimited", 1, {}, "sample", ws.settings.sample_rows, reg.get("load-delimited").cache_extra({}), skill_source=reg.get_with_identity("load-delimited")[1])
    k2 = step_key(k1, "addcol", 1, {"name": "c"}, "sample", None, [], skill_source=reg.get_with_identity("addcol")[1])
    k3 = step_key(k2, "noop", 1, {}, "sample", None, [], skill_source=reg.get_with_identity("noop")[1])
    assert [o.cache_key for o in out] == [k1, k2, k3]
    assert [o.parent for o in out] == [None, "load-auto", "s0"]


def test_branches_run_independently(ws, reg, cfg, write_csv):
    ds = ws.create_dataset(write_csv("d.csv", CSV))["id"]
    ws.save_pipeline(ds, Pipeline(steps=[
        S("s0", "addcol", name="c"),
        S("b1", "addcol", parent="s0", name="x"),
        S("b1b", "noop"),                       # b1의 뒤 (부모 생략 = 바로 앞)
        S("b2", "needcol", parent="s0", col="nope"),   # 실패하는 분기
        S("b2b", "noop"),                       # b2의 뒤 → blocked
        S("b3", "addcol", parent="s0", name="y"),     # 다른 분기는 영향 없음
    ]))
    out = {o.step_id: o for o in run_pipeline(ws, reg, ds, "sample", cfg)}
    assert {k: o.status for k, o in out.items()} == {"load-auto": "ok", "s0": "ok", "b1": "ok", "b1b": "ok", "b2": "error", "b2b": "blocked", "b3": "ok"}
    assert [c for c, _ in out["b1b"].columns] == ["a", "b", "c", "x"]
    assert [c for c, _ in out["b3"].columns] == ["a", "b", "c", "y"]
    assert out["b1"].parent == out["b3"].parent == "s0" and out["b2b"].parent == "b2"
    again = {o.step_id: o for o in run_pipeline(ws, reg, ds, "sample", cfg)}
    assert all(again[k].cached for k in ("load-auto", "s0", "b1", "b3"))  # 공통 부모와 성공한 분기는 캐시 재사용


def test_sample_rows_applied_once_per_path(ws, reg, cfg, write_csv):
    ds = ws.create_dataset(write_csv("d.csv", CSV))["id"]
    ws.save_pipeline(ds, Pipeline(steps=[S("p", "noop"), S("q", "noop", parent="load-auto")]))
    out = {o.step_id: o for o in run_pipeline(ws, reg, ds, "sample", cfg, sample_rows=2)}
    assert out["p"].rows == out["q"].rows == 2  # 두 분기 모두 load에서 한 번만 잘린다


def test_check_order_branch_rules(reg, tmp_path):
    src = tmp_path / "x.csv"
    ok = Pipeline(steps=[S("a", "noop"), S("b", "noop", parent="load-auto")])
    assert check_order(ok, reg, src) == []              # 암시적 load에서 분기
    assert check_order(Pipeline(steps=[S("a", "noop", parent="nope")]), reg, src)          # 없는 부모
    assert check_order(Pipeline(steps=[S("a", "noop", parent="b"), S("b", "noop")]), reg, src)  # 뒤에 있는 부모
    # text 뒤에서 분기 금지
    assert check_order(Pipeline(steps=[S("t", "fix-delimiters"), S("a", "noop"), S("b", "noop", parent="t")]), REAL, src)
    # 분기마다 load는 하나, load 뒤에 text 금지
    assert check_order(Pipeline(steps=[S("l", "load-delimited"), S("a", "noop"), S("t", "fix-delimiters", parent="l")]), REAL, src)
    assert check_order(Pipeline(steps=[S("l", "load-delimited"), S("l2", "load-delimited"), S("a", "noop", parent="l")]), REAL, src)
    # 명시적 load가 있으면 load-auto는 없다
    assert check_order(Pipeline(steps=[S("l", "load-delimited"), S("a", "noop", parent="load-auto")]), REAL, src)


def test_lineage_excludes_other_branches():
    steps = [{"step_id": i, "parent": p} for i, p in [("l", None), ("s0", "l"), ("b1", "s0"), ("b2", "s0"), ("b2b", "b2")]]
    assert [s["step_id"] for s in lineage(steps, "b2b")] == ["l", "s0", "b2", "b2b"]
    old = [{"step_id": i} for i in "abc"]  # parent 기록이 없는 옛 결과는 목록 순서
    assert [s["step_id"] for s in lineage(old, "b")] == ["a", "b"]


@pytest.fixture
def client(tmp_home):
    from fastapi.testclient import TestClient
    from prep_studio.app import create_app
    with TestClient(create_app(tmp_home), base_url="http://127.0.0.1") as c:
        yield c


def test_api_validates_branch_parents(client, write_csv):
    ds = client.post("/api/datasets", json={"path": str(write_csv("d.csv", CSV))}).json()
    ds = ds.get("dataset", ds)["id"]
    put = lambda steps: client.put(f"/api/datasets/{ds}/pipeline", json={"steps": steps})
    sort = lambda id, **kw: {"id": id, "skill": "sort", "params": {}, **kw}
    assert put([sort("a"), sort("b", parent="load-auto")]).status_code == 200
    assert put([sort("a", parent="zz")]).status_code == 422
    assert put([sort("a", parent="b"), sort("b")]).status_code == 422
    assert put([{"id": "t", "skill": "fix-delimiters", "params": {}}, sort("a"), sort("b", parent="t")]).status_code == 422
    assert client.get(f"/api/datasets/{ds}/pipeline").json()["steps"][1]["parent"] == "load-auto"  # 마지막 성공 저장이 남아 있다
