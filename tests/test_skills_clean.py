from pathlib import Path

import duckdb
import pytest

import prep_studio.skills as _pkg
from prep_studio.skills.registry import Registry
from skilltest import apply_table

REG = Registry([Path(_pkg.__file__).parent])


def sk(id):
    return REG.get(id)


def go(id, params, rows, schema, tmp_path):
    return apply_table(sk(id), params, rows, schema, tmp_path)


V = [("1600KHz",), ("2.5 MHz",), ("abc",), ("",), ("-3e2Hz",)]


def test_extract_number_strip(tmp_path):
    cols, data, res = go("extract-number", {"columns": ["v"]}, V, "v VARCHAR", tmp_path)
    assert data == [(1600.0,), (2.5,), (None,), (None,), (-300.0,)]
    assert res.stats["failed"] == {"v": 1} and any("1" in w for w in res.warnings)
    _, d2, _ = go("extract-number", {"columns": ["v"], "out_type": "int"}, [("1600KHz",), ("2.5MHz",)], "v VARCHAR", tmp_path)
    assert d2 == [(1600,), (None,)] and isinstance(d2[0][0], int)


def test_extract_number_convert(tmp_path):
    p = {"columns": ["v"], "unit_mode": "convert",
         "unit_factors": [{"unit": "KHz", "factor": 1000}, {"unit": "MHz", "factor": 1e6}]}
    _, data, res = go("extract-number", p, V + [("5",)], "v VARCHAR", tmp_path)
    assert data == [(1600000.0,), (2500000.0,), (None,), (None,), (None,), (5.0,)]
    assert res.stats["failed"] == {"v": 2}
    with pytest.raises(duckdb.Error):
        go("extract-number", {**p, "on_fail": "error"}, V, "v VARCHAR", tmp_path)


def test_extract_number_unit_column_keep_raw(tmp_path):
    cols, data, _ = go("extract-number", {"columns": ["v"], "unit_column": "unit", "keep_raw": True},
                       [("1600KHz",), ("2.5 MHz",)], "v VARCHAR", tmp_path)
    assert cols == ["v", "v_unit", "v_raw"]
    assert data == [(1600.0, "KHz", "1600KHz"), (2.5, "MHz", "2.5 MHz")]


def test_cast_types_fail_report(tmp_path):
    _, data, res = go("cast-types", {"casts": [{"column": "v", "type": "int"}]}, [("1",), ("x",), (None,)], "v VARCHAR", tmp_path)
    assert data == [(1,), (None,), (None,)] and res.stats["failed"] == {"v": 1}
    with pytest.raises(duckdb.Error):
        go("cast-types", {"casts": [{"column": "v", "type": "int"}], "on_fail": "error"}, [("x",)], "v VARCHAR", tmp_path)
    import datetime
    _, d3, _ = go("cast-types", {"casts": [{"column": "v", "type": "date", "format": "%Y/%m/%d"}]}, [("2024/01/02",)], "v VARCHAR", tmp_path)
    assert d3 == [(datetime.date(2024, 1, 2),)]


MISS = [("a", 1, 1.0), ("a", 2, None), ("a", 3, 3.0), ("b", 1, None), ("b", 2, 10.0)]
MS = "g VARCHAR, t BIGINT, v DOUBLE"


def vs(id, p, tmp_path, rows=MISS, schema=MS):
    _, data, res = go(id, p, rows, schema, tmp_path)
    return [r[-1] for r in data], res


def test_handle_missing_methods(tmp_path):
    assert len(go("handle-missing", {"columns": ["v"], "method": "drop"}, MISS, MS, tmp_path)[1]) == 3
    assert vs("handle-missing", {"columns": ["v"], "method": "const", "value": "0"}, tmp_path)[0] == [1.0, 0.0, 3.0, 0.0, 10.0]
    assert vs("handle-missing", {"columns": ["v"], "method": "ffill"}, tmp_path)[0] == [1.0, 1.0, 3.0, 3.0, 10.0]
    # order_by t: 정렬 순서가 a1, b1, a2, b2, a3 이므로 b1은 a1(1.0)을 이어받는다
    assert vs("handle-missing", {"columns": ["v"], "method": "ffill", "order_by": "t"}, tmp_path)[0] == [1.0, 1.0, 3.0, 1.0, 10.0]
    assert vs("handle-missing", {"columns": ["v"], "method": "bfill"}, tmp_path)[0] == [1.0, 3.0, 3.0, 10.0, 10.0]
    assert vs("handle-missing", {"columns": ["v"], "method": "linear", "order_by": "t", "partition_by": ["g"]}, tmp_path)[0] == [1.0, 2.0, 3.0, None, 10.0]
    assert vs("handle-missing", {"columns": ["v"], "method": "median"}, tmp_path)[0][1] == 3.0
    assert vs("handle-missing", {"columns": ["v"], "method": "mean"}, tmp_path)[0][1] == pytest.approx(14 / 3)


def test_handle_missing_partition_no_bleed(tmp_path):
    out, _ = vs("handle-missing", {"columns": ["v"], "method": "ffill", "partition_by": ["g"]}, tmp_path)
    assert out == [1.0, 1.0, 3.0, None, 10.0]


def test_drop_duplicates_keep(tmp_path):
    rows = [(1, "a"), (1, "b"), (2, "c")]
    s = "k BIGINT, v VARCHAR"
    assert go("drop-duplicates", {"subset": ["k"]}, rows, s, tmp_path)[1] == [(1, "a"), (2, "c")]
    assert go("drop-duplicates", {"subset": ["k"], "keep": "last"}, rows, s, tmp_path)[1] == [(1, "b"), (2, "c")]
    assert go("drop-duplicates", {}, [(1, "a"), (1, "a"), (2, "c")], s, tmp_path)[1] == [(1, "a"), (2, "c")]


OUT = [(float(i),) for i in range(1, 10)] + [(100.0,)]


def test_outliers_iqr_clip_null_drop(tmp_path):
    base = {"columns": ["v"], "method": "iqr"}
    assert go("outliers", {**base, "action": "null"}, OUT, "v DOUBLE", tmp_path)[1][-1] == (None,)
    _, clip, res = go("outliers", {**base, "action": "clip"}, OUT, "v DOUBLE", tmp_path)
    assert clip[-1] == (14.5,) and any("1" in w for w in res.warnings)
    assert len(go("outliers", {**base, "action": "drop"}, OUT, "v DOUBLE", tmp_path)[1]) == 9
    z = go("outliers", {"columns": ["v"], "method": "zscore", "threshold": 2, "action": "drop"}, OUT, "v DOUBLE", tmp_path)[1]
    assert len(z) == 9
    r = go("outliers", {"columns": ["v"], "method": "range", "lower": 2, "upper": 8, "action": "null"}, OUT, "v DOUBLE", tmp_path)[1]
    assert [x[0] for x in r] == [None, 2, 3, 4, 5, 6, 7, 8, None, None]


FR = [(1, "x"), (2, "y"), (3, "x")]
FS = "a BIGINT, b VARCHAR"


def test_filter_rows_conditions_and_expr(tmp_path):
    c = [{"column": "a", "op": ">", "value": "1"}, {"column": "b", "op": "=", "value": "x"}]
    assert go("filter-rows", {"conditions": c}, FR, FS, tmp_path)[1] == [(3, "x")]
    assert len(go("filter-rows", {"conditions": c, "combine": "or"}, FR, FS, tmp_path)[1]) == 3
    assert len(go("filter-rows", {"conditions": [{"column": "b", "op": "contains", "value": "y"}]}, FR, FS, tmp_path)[1]) == 1
    assert go("filter-rows", {"mode": "expr", "expr": "a >= 2 and b = 'y'"}, FR, FS, tmp_path)[1] == [(2, "y")]
    assert len(go("filter-rows", {"conditions": [{"column": "a", "op": "in", "value": "1,3"}]}, FR, FS, tmp_path)[1]) == 2


def test_filter_rows_expr_rejects_subquery(tmp_path):
    assert sk("filter-rows").validate({"mode": "expr", "expr": "(select 1)"}, [("a", "BIGINT")])


def test_filter_zero_rows_ok(tmp_path):
    cols, data, _ = go("filter-rows", {"conditions": [{"column": "a", "op": ">", "value": "100"}]}, FR, FS, tmp_path)
    assert cols == ["a", "b"] and data == []


def test_columns_select_rename_order(tmp_path):
    s = "a BIGINT, b BIGINT, c BIGINT"
    cols, _, _ = go("columns", {"select": ["c", "a", "b"], "drop": ["b"], "rename": [{"from": "a", "to": "x"}]}, [(1, 2, 3)], s, tmp_path)
    assert cols == ["c", "x"]
    assert go("columns", {"order": ["c"]}, [(1, 2, 3)], s, tmp_path)[0] == ["c", "a", "b"]
    assert sk("columns").validate({"rename": [{"from": "a", "to": "b"}]}, [("a", "BIGINT"), ("b", "BIGINT")])


def test_replace_values_exact_and_regex(tmp_path):
    s = "s VARCHAR, n BIGINT"
    rows = [("N/A", 1), ("ok", 99)]
    assert go("replace-values", {"columns": ["s"], "mapping": [{"from": "N/A", "to": "missing"}]}, rows, s, tmp_path)[1] == [("missing", 1), ("ok", 99)]
    assert go("replace-values", {"columns": ["n"], "mapping": [{"from": "99", "to": "0"}]}, rows, s, tmp_path)[1] == [("N/A", 1), ("ok", 0)]
    assert go("replace-values", {"columns": ["s"], "regex": True, "mapping": [{"from": "^o(.)$", "to": "0\\1"}]}, rows, s, tmp_path)[1][1] == ("0k", 99)


ODD = '"order" VARCHAR, "my col" VARCHAR, """q""" VARCHAR, 한글 BIGINT'


def test_odd_identifiers(tmp_path):
    rows = [("o", "1600KHz", "q", 5)]
    cols, _, _ = go("columns", {"rename": [{"from": "order", "to": "select"}]}, rows, ODD, tmp_path)
    assert cols[0] == "select"
    assert go("extract-number", {"columns": ["my col"]}, rows, ODD, tmp_path)[1][0][1] == 1600.0
    assert len(go("filter-rows", {"conditions": [{"column": "order", "op": "=", "value": "o"}, {"column": "한글", "op": ">", "value": "1"}]}, rows, ODD, tmp_path)[1]) == 1
    assert go("replace-values", {"columns": ['"q"'], "mapping": [{"from": "q", "to": "z"}]}, rows, ODD, tmp_path)[1][0][2] == "z"


@pytest.mark.parametrize("id,params", [
    ("extract-number", {"columns": ["zz"]}),
    ("cast-types", {"casts": [{"column": "zz", "type": "int"}]}),
    ("columns", {"select": ["zz"]}),
    ("filter-rows", {"conditions": [{"column": "zz", "op": "=", "value": "1"}]}),
    ("handle-missing", {"columns": ["zz"], "method": "drop"}),
])
def test_validate_missing_column(id, params):
    errs = sk(id).validate(params, [("a", "BIGINT")])
    assert errs and any("zz" in e for e in errs)
