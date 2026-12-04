from pathlib import Path

import pytest

import prep_studio.skills as _pkg
from prep_studio.skills.registry import Registry
from skilltest import apply_table

REG = Registry([Path(_pkg.__file__).parent])


def go(id, params, rows, schema, tmp_path):
    return apply_table(REG.get(id), params, rows, schema, tmp_path)


def norm(rows):
    return sorted(rows, key=lambda r: [str(x) for x in r])


def test_append_files_union_by_name_and_glob(tmp_path, write_csv):
    write_csv("part_1.csv", "k,w\n2,x\n")
    write_csv("part_2.csv", "k,v\n3,c\n")
    p = {"paths": [{"path": str(tmp_path / "part_*.csv")}]}
    cols, data, _ = go("append-files", p, [(1, "a")], "k BIGINT, v VARCHAR", tmp_path)
    assert set(cols) == {"k", "v", "w"} and len(data) == 3
    idx = {c: i for i, c in enumerate(cols)}
    assert norm([(r[idx["k"]], r[idx["v"]], r[idx["w"]]) for r in data]) == norm([(1, "a", None), (2, None, "x"), (3, "c", None)])


def test_append_files_validate_missing(tmp_path):
    errs = REG.get("append-files").validate({"paths": [{"path": str(tmp_path / "none_*.csv")}]}, [("k", "BIGINT")])
    assert errs and "none_" in errs[0]


L = [(1, "a"), (2, "b"), (3, "c")]
LS = "k BIGINT, v VARCHAR"


def test_join_inner_left_suffix_and_key_names(tmp_path, write_csv):
    r = write_csv("r.csv", "kk,w,v\n1,x,rv\n3,y,rv2\n3,z,rv3\n")
    p = {"right_path": str(r), "left_on": ["k"], "right_on": ["kk"], "how": "inner"}
    cols, data, _ = go("join", p, L, LS, tmp_path)
    assert cols == ["k", "v", "w", "v_r"]
    assert norm(data) == norm([(1, "a", "x", "rv"), (3, "c", "y", "rv2"), (3, "c", "z", "rv3")])
    _, left, _ = go("join", {**p, "how": "left"}, L, LS, tmp_path)
    assert (2, "b", None, None) in left and len(left) == 4
    assert [r[0] for r in left][:2] == [1, 2]  # 왼쪽 행 순서 유지


def test_join_asof_tolerance(tmp_path, write_csv):
    r = write_csv("r.csv", "t,x\n0,100\n4,200\n")
    rows = [(1, "a"), (5, "b"), (10, "c")]
    p = {"right_path": str(r), "left_on": ["t"], "right_on": ["t"], "how": "asof"}
    _, data, _ = go("join", p, rows, "t BIGINT, v VARCHAR", tmp_path)
    assert [d[2] for d in data] == [100, 200, 200]
    _, tol, _ = go("join", {**p, "tolerance": "2"}, rows, "t BIGINT, v VARCHAR", tmp_path)
    assert [d[2] for d in tol] == [100, 200, None]


def test_join_odd_identifiers_and_path(tmp_path, write_csv):
    r = write_csv("it's x.csv", '"my col",y\n1,5\n')
    p = {"right_path": str(r), "left_on": ["my col"], "right_on": ["my col"], "how": "inner"}
    cols, data, _ = go("join", p, [(1, "a")], '"my col" BIGINT, v VARCHAR', tmp_path)
    assert cols == ["my col", "v", "y"] and data == [(1, "a", 5)]


def test_join_validate(tmp_path):
    sk = REG.get("join")
    assert sk.validate({"right_path": str(tmp_path / "nope.csv"), "left_on": ["k"], "right_on": ["k"]}, [("k", "BIGINT")])
    assert sk.validate({"right_path": __file__, "left_on": ["k", "j"], "right_on": ["k"]}, [("k", "BIGINT")])


def test_melt_then_pivot_roundtrip(tmp_path):
    wide = [(1, 10.0, 20.0), (2, 30.0, 40.0)]
    cols, long, _ = go("pivot-melt", {"mode": "melt", "id_columns": ["id"], "value_columns": ["a", "b"], "var_name": "k", "value_name": "v"},
                       wide, "id BIGINT, a DOUBLE, b DOUBLE", tmp_path)
    assert cols == ["id", "k", "v"] and norm(long) == norm([(1, "a", 10.0), (1, "b", 20.0), (2, "a", 30.0), (2, "b", 40.0)])
    cols2, back, _ = go("pivot-melt", {"mode": "pivot", "index": ["id"], "names_from": "k", "values_from": "v", "agg": "first"},
                        long, "id BIGINT, k VARCHAR, v DOUBLE", tmp_path)
    assert cols2 == ["id", "a", "b"] and back == wide
