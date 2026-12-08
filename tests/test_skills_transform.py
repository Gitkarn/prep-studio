import datetime
import math
from pathlib import Path

import pytest

import prep_studio.skills as _pkg
from prep_studio.skills.registry import Registry
from skilltest import apply_table

REG = Registry([Path(_pkg.__file__).parent])


def go(id, params, rows, schema, tmp_path):
    return apply_table(REG.get(id), params, rows, schema, tmp_path)


def col(data, i=-1):
    return [r[i] for r in data]


A = [(10.0,), (20.0,), (40.0,)]


def test_normalize_methods(tmp_path):
    def n(method, **kw):
        return col(go("normalize", {"columns": ["v"], "method": method, **kw}, A, "v DOUBLE", tmp_path)[1])
    assert n("shift_zero_first") == [0.0, 10.0, 30.0]
    assert n("shift_zero_min") == [0.0, 10.0, 30.0]
    assert n("minmax") == pytest.approx([0, 1 / 3, 1])
    assert n("minmax", feature_min=-1, feature_max=1) == pytest.approx([-1, -1 / 3, 1])
    z = n("zscore")
    assert sum(z) == pytest.approx(0, abs=1e-9) and math.sqrt(sum(x * x for x in z) / 3) == pytest.approx(1)
    assert n("robust") == pytest.approx([-10 / 15, 0, 20 / 15])
    cols, data, _ = go("normalize", {"columns": ["v"], "method": "minmax", "suffix": "_n"}, A, "v DOUBLE", tmp_path)
    assert cols == ["v", "v_n"] and col(data, 0) == [10.0, 20.0, 40.0] and col(data) == pytest.approx([0, 1 / 3, 1])


def test_normalize_suffix_partition_fitted(tmp_path):
    rows = [("a", 10.0), ("a", 20.0), ("b", 5.0), ("b", 15.0)]
    cols, data, _ = go("normalize", {"columns": ["v"], "method": "shift_zero_first", "partition_by": ["g"], "suffix": "_z"}, rows, "g VARCHAR, v DOUBLE", tmp_path)
    assert cols == ["g", "v", "v_z"] and col(data) == [0.0, 10.0, 0.0, 10.0] and col(data, 1) == [10.0, 20.0, 5.0, 15.0]
    _, _, res = go("normalize", {"columns": ["v"], "method": "minmax"}, A, "v DOUBLE", tmp_path)
    assert res.stats["fitted"]["v"]["min"] == 10.0 and res.stats["fitted"]["v"]["max"] == 40.0


def test_derive_column_expr_and_unsafe(tmp_path):
    cols, data, _ = go("derive-column", {"name": "r", "expr": '("my col" - 30) / b'}, [(40.0, 5.0)], '"my col" DOUBLE, b DOUBLE', tmp_path)
    assert cols == ["my col", "b", "r"] and data == [(40.0, 5.0, 2.0)]
    sk = REG.get("derive-column")
    assert sk.validate({"name": "r", "expr": "(select 1)"}, [("a", "BIGINT")])
    assert sk.validate({"name": "r", "expr": "read_csv('x')"}, [("a", "BIGINT")])
    assert sk.validate({"name": "", "expr": "a"}, [("a", "BIGINT")])


DR = [("a", 1, 1.0), ("a", 2, 3.0), ("a", 3, 6.0), ("b", 1, 10.0), ("b", 2, 20.0)]
DS = "g VARCHAR, t BIGINT, v DOUBLE"


def test_diff_roll_ops_with_partition(tmp_path):
    def d(op, **kw):
        cols, data, _ = go("diff-roll", {"columns": ["v"], "op": op, "order_by": "t", "partition_by": ["g"], **kw}, DR, DS, tmp_path)
        assert cols[-1] == f"v_{op}"
        return col(data)
    assert d("diff") == [None, 2.0, 3.0, None, 10.0]
    assert d("pct_change") == [None, 2.0, 1.0, None, 1.0]
    assert d("shift") == [None, 1.0, 3.0, None, 10.0]
    assert d("cumsum") == [1.0, 4.0, 10.0, 10.0, 30.0]
    assert d("roll_mean", window=2) == [None, 2.0, 4.5, None, 15.0]
    assert d("roll_sum", window=2) == [None, 4.0, 9.0, None, 30.0]
    assert d("roll_std", window=2)[1:3] == pytest.approx([math.sqrt(2), math.sqrt(4.5)])


GS = "g VARCHAR, ts BIGINT, v DOUBLE"
GR = [("a", 0, 1.0), ("a", 50, 3.0), ("a", 100, 5.0), ("b", 150, 7.0), ("a", 260, 9.0)]


def test_group_aggregate_time_bucket(tmp_path):
    p = {"time_column": "ts", "time_unit": "ms", "interval": "100ms",
         "aggs": [{"column": "v", "func": "avg", "as": "v_avg"}, {"column": "v", "func": "count", "as": "n"}]}
    cols, data, _ = go("group-aggregate", p, GR, GS, tmp_path)
    assert cols == ["ts", "v_avg", "n"] and data == [(0, 2.0, 2), (100, 6.0, 2), (200, 9.0, 1)]
    _, d2, _ = go("group-aggregate", {**p, "keys": ["g"]}, GR, GS, tmp_path)
    assert d2 == [("a", 0, 2.0, 2), ("a", 100, 5.0, 1), ("a", 200, 9.0, 1), ("b", 100, 7.0, 1)]


def test_group_aggregate_first_last_and_odd_identifiers(tmp_path):
    p = {"keys": ["my col"], "time_column": "ts", "time_unit": "ms", "interval": "100ms",
         "aggs": [{"column": "v", "func": "first", "as": "f"}, {"column": "v", "func": "last", "as": "l"}]}
    _, data, _ = go("group-aggregate", p, [("a", 0, 1.0), ("a", 50, 3.0)], '"my col" VARCHAR, ts BIGINT, v DOUBLE', tmp_path)
    assert data == [("a", 0, 1.0, 3.0)]


def test_group_aggregate_timestamp_and_no_time(tmp_path):
    rows = [(datetime.datetime(2024, 1, 1, 0, 0, 0), 1.0), (datetime.datetime(2024, 1, 1, 0, 0, 30), 3.0), (datetime.datetime(2024, 1, 1, 0, 1, 10), 5.0)]
    _, data, _ = go("group-aggregate", {"time_column": "ts", "time_unit": "timestamp", "interval": "1min", "aggs": [{"column": "v", "func": "sum", "as": "s"}]}, rows, "ts TIMESTAMP, v DOUBLE", tmp_path)
    assert data == [(datetime.datetime(2024, 1, 1, 0, 0), 4.0), (datetime.datetime(2024, 1, 1, 0, 1), 5.0)]
    _, d2, _ = go("group-aggregate", {"keys": ["g"], "aggs": [{"column": "v", "func": "max", "as": "m"}]}, GR, GS, tmp_path)
    assert d2 == [("a", 9.0), ("b", 7.0)]


RP = {"time_column": "ts", "time_unit": "ms", "target_step": "100us", "source_step": "1ms"}


def test_resample_spread_even(tmp_path):
    rows = [(0, 10), (1, 20), (2, 30)]
    cols, data, _ = go("resample", {**RP, "fills": [{"column": "cnt", "mode": "spread_even"}]}, rows, "ts BIGINT, cnt BIGINT", tmp_path)
    assert len(data) == 30 and col(data) == [1.0] * 10 + [2.0] * 10 + [3.0] * 10
    assert isinstance(data[0][1], float) and sum(col(data)) == pytest.approx(60)
    assert col(data, 0)[:3] == pytest.approx([0.0, 0.1, 0.2])


def test_resample_repeat_and_linear(tmp_path):
    rows, s = [(0, 5.0), (1, 7.0)], "ts BIGINT, lvl DOUBLE"
    rep = go("resample", {**RP, "fills": [{"column": "lvl", "mode": "repeat"}]}, rows, s, tmp_path)[1]
    assert col(rep) == [5.0] * 10 + [7.0] * 10
    lin = go("resample", {**RP, "fills": [{"column": "lvl", "mode": "linear"}]}, rows, s, tmp_path)[1]
    assert col(lin)[:10] == pytest.approx([5.0, 5.2, 5.4, 5.6, 5.8, 6.0, 6.2, 6.4, 6.6, 6.8]) and col(lin)[10:] == [7.0] * 10


def test_resample_linear_partition_no_bleed(tmp_path):
    rows = [("x", 0, 5.0), ("x", 1, 7.0), ("y", 0, 100.0)]
    p = {**RP, "fills": [{"column": "lvl", "mode": "linear"}], "partition_by": ["g"]}
    data = go("resample", p, rows, "g VARCHAR, ts BIGINT, lvl DOUBLE", tmp_path)[1]
    assert [r[2] for r in data if r[0] == "x"][10:] == [7.0] * 10 and [r[2] for r in data if r[0] == "y"] == [100.0] * 10


def test_resample_warnings(tmp_path):
    _, _, res = go("resample", RP, [(0, 5.0), (1, 7.0)], "ts BIGINT, lvl DOUBLE", tmp_path)
    assert any("lvl" in w for w in res.warnings)
    _, _, res2 = go("resample", {**RP, "fills": [{"column": "lvl", "mode": "repeat"}]}, [(0, 5.0), (1, 7.0), (3, 9.0)], "ts BIGINT, lvl DOUBLE", tmp_path)
    assert res2.stats["irregular_gaps"] == 1 and res2.warnings


def test_resample_down_and_auto_and_timestamp(tmp_path):
    rows, s = [(0, 1.0), (1, 3.0), (2, 5.0), (3, 7.0)], "ts BIGINT, v DOUBLE"
    base = {"time_column": "ts", "time_unit": "ms", "target_step": "2ms", "source_step": "1ms"}
    assert go("resample", {**base, "down_agg": "avg"}, rows, s, tmp_path)[1] == [(0, 2.0), (2, 6.0)]
    assert col(go("resample", {**base, "down_agg": "sum"}, rows, s, tmp_path)[1]) == [4.0, 12.0]
    assert col(go("resample", {**base, "down_agg": "last"}, rows, s, tmp_path)[1]) == [3.0, 7.0]
    auto = go("resample", {"time_column": "ts", "time_unit": "ms", "target_step": "500us", "fills": [{"column": "v", "mode": "repeat"}]}, rows, s, tmp_path)[1]
    assert len(auto) == 8
    ts = [(datetime.datetime(2024, 1, 1, 0, 0, 0), 1.0), (datetime.datetime(2024, 1, 1, 0, 0, 1), 2.0)]
    t = go("resample", {"time_column": "ts", "time_unit": "timestamp", "target_step": "500ms", "source_step": "1s", "fills": [{"column": "v", "mode": "repeat"}]}, ts, "ts TIMESTAMP, v DOUBLE", tmp_path)[1]
    assert len(t) == 4 and t[1][0] == datetime.datetime(2024, 1, 1, 0, 0, 0, 500000)


def test_resample_k_not_integer_invalid():
    errs = REG.get("resample").validate({**RP, "target_step": "300us"}, [("ts", "BIGINT"), ("v", "DOUBLE")])
    assert errs


def test_sort_multi(tmp_path):
    rows = [(2, "a"), (1, "b"), (2, "c")]
    _, data, _ = go("sort", {"by": [{"column": "k"}, {"column": "v", "desc": True}]}, rows, "k BIGINT, v VARCHAR", tmp_path)
    assert data == [(1, "b"), (2, "c"), (2, "a")]


def test_sort_order_asc_desc(tmp_path):
    rows = [(2, "a"), (1, "b"), (2, "c")]
    by = [{"column": "k", "order": "desc"}, {"column": "v", "order": "asc"}]
    _, data, _ = go("sort", {"by": by}, rows, "k BIGINT, v VARCHAR", tmp_path)
    assert data == [(2, "a"), (2, "c"), (1, "b")]
    assert REG.get("sort").validate({"by": [{"column": "k", "order": "up"}]}, [("k", "BIGINT")])  # 허용되지 않은 방향
