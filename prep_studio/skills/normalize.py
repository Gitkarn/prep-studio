from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.skills._util import RN, partition_sql, with_rn
from prep_studio.skills.base import Param, Skill, SkillResult

METHODS = ["shift_zero_first", "shift_zero_min", "minmax", "zscore", "robust"]


class S(Skill):
    id = "normalize"; name = "정규화"; category = "변환"; kind = "table"; version = 1
    description = ("시작을 0으로(첫 값/최솟값 기준), 0~1 min-max, z-score(모집단 표준편차), robust(중앙값·IQR). "
                   "그룹(partition_by)마다 따로 계산할 수 있습니다.")
    params = [
        Param("columns", "columns", "대상 컬럼", [], required=True),
        Param("method", "enum", "방법", "minmax", options=METHODS),
        Param("feature_min", "float", "범위 최소", 0.0, visible_if={"method": "minmax"}),
        Param("feature_max", "float", "범위 최대", 1.0, visible_if={"method": "minmax"}),
        Param("suffix", "str", "새 컬럼 접미사", "", help="비우면 원본을 덮어씀"),
        Param("partition_by", "columns", "그룹 기준", []),
        Param("order_by", "column", "정렬 기준", None, visible_if={"method": "shift_zero_first"}),
    ]

    def sql(self, p, schema):
        method, suffix = p.get("method", "minmax"), p.get("suffix", "")
        part = partition_sql(p.get("partition_by"))
        win = f"OVER ({part.strip()})"
        ordr = (qi(p["order_by"]) + ", " if p.get("order_by") else "") + RN
        fmin, fmax = float(p.get("feature_min", 0.0)), float(p.get("feature_max", 1.0))
        exprs = []
        for c in p["columns"]:
            x = f"CAST({qi(c)} AS DOUBLE)"
            if method == "shift_zero_first":
                e = f"{x} - first_value({x} IGNORE NULLS) OVER ({part}ORDER BY {ordr} ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)"
            elif method == "shift_zero_min":
                e = f"{x} - min({x}) {win}"
            elif method == "minmax":
                lo, hi = f"min({x}) {win}", f"max({x}) {win}"
                e = f"CASE WHEN {hi} = {lo} THEN {fmin!r} ELSE {fmin!r} + ({x} - {lo}) / ({hi} - {lo}) * ({fmax!r} - {fmin!r}) END"
            elif method == "zscore":
                sd = f"stddev_pop({x}) {win}"
                e = f"CASE WHEN {sd} = 0 THEN 0.0 ELSE ({x} - avg({x}) {win}) / {sd} END"
            else:
                iqr = f"(quantile_cont({x}, 0.75) {win} - quantile_cont({x}, 0.25) {win})"
                e = f"CASE WHEN {iqr} = 0 THEN 0.0 ELSE ({x} - median({x}) {win}) / {iqr} END"
            exprs.append((c, e))
        if suffix:
            tail = "".join(f", {e} AS {qi(c + suffix)}" for c, e in exprs)
            return f"SELECT * EXCLUDE ({RN}){tail} FROM {with_rn(IN)} ORDER BY {RN}"
        rep = ", ".join(f"{e} AS {qi(c)}" for c, e in exprs)
        return f"SELECT * EXCLUDE ({RN}) REPLACE ({rep}) FROM {with_rn(IN)} ORDER BY {RN}"

    def report(self, p, con, in_path, out_path):
        if p.get("partition_by"):  # shortcut: 그룹별 통계는 기록하지 않음, 필요해지면 그룹 키별 dict로 확장
            return SkillResult(stats={"fitted": None, "partitioned": True})
        fitted = {}
        for c in p["columns"]:
            x = f"CAST({qi(c)} AS DOUBLE)"
            r = con.execute(f"SELECT min({x}), max({x}), avg({x}), stddev_pop({x}), median({x}), quantile_cont({x}, 0.25), "
                            f"quantile_cont({x}, 0.75) FROM read_parquet({qs(str(in_path))})").fetchone()
            fitted[c] = dict(zip(["min", "max", "mean", "std", "median", "q1", "q3"], r))
        return SkillResult(stats={"fitted": fitted})


SKILL = S()
