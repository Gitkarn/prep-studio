from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.skills._util import is_integer
from prep_studio.skills.base import Param, Skill, SkillResult

ACTION_KO = {"null": "NULL로 바꿨습니다", "clip": "경계값으로 잘랐습니다", "drop": "삭제했습니다"}


class S(Skill):
    id = "outliers"; name = "이상치 처리"; category = "정리"; kind = "table"; version = 2
    description = "IQR / z-score / 범위 기준으로 이상치를 NULL 처리, 경계값으로 자르기, 행 삭제합니다."
    params = [
        Param("columns", "columns", "대상 컬럼", [], required=True),
        Param("method", "enum", "방법", "iqr", options=["iqr", "zscore", "range"]),
        Param("threshold", "float", "배수", None, help="iqr 기본 1.5, zscore 기본 3"),
        Param("lower", "float", "하한", None, visible_if={"method": "range"}),
        Param("upper", "float", "상한", None, visible_if={"method": "range"}),
        Param("action", "enum", "처리", "null", options=["null", "clip", "drop"]),
    ]

    def _plan(self, p):
        """(CTE sql 또는 None, [(컬럼, x식, lo식, hi식)])"""
        method = p.get("method", "iqr")
        k = p.get("threshold") or (1.5 if method == "iqr" else 3.0)
        stats, items = [], []
        for i, c in enumerate(p["columns"]):
            x = f"CAST({qi(c)} AS DOUBLE)"
            if method == "range":
                lo = repr(float(p["lower"])) if p.get("lower") is not None else "-1e308"
                hi = repr(float(p["upper"])) if p.get("upper") is not None else "1e308"
            elif method == "iqr":
                q1, q3 = f"quantile_cont({x}, 0.25)", f"quantile_cont({x}, 0.75)"
                stats += [f"{q1} - {k!r} * ({q3} - {q1}) AS __lo{i}", f"{q3} + {k!r} * ({q3} - {q1}) AS __hi{i}"]
                lo, hi = f"__lo{i}", f"__hi{i}"
            else:
                stats += [f"avg({x}) - {k!r} * stddev_samp({x}) AS __lo{i}", f"avg({x}) + {k!r} * stddev_samp({x}) AS __hi{i}"]
                lo, hi = f"__lo{i}", f"__hi{i}"
            items.append((c, x, lo, hi))
        cte = f"WITH b AS (SELECT {', '.join(stats)} FROM {IN}) " if stats else ""
        return cte, items, ", b" if stats else ""

    def sql(self, p, schema):
        cte, items, join = self._plan(p)
        action = p.get("action", "null")
        outl = [f"coalesce({x} < {lo} OR {x} > {hi}, false)" for _, x, lo, hi in items]
        excl = f" EXCLUDE ({', '.join(f'__lo{i}, __hi{i}' for i in range(len(items)))})" if join else ""
        if action == "drop":
            return f"{cte}SELECT *{excl} FROM {IN}{join} WHERE NOT ({' OR '.join(outl)})"
        rep, types = [], dict(schema)
        for (c, x, lo, hi), o in zip(items, outl):
            if action == "null":
                rep.append(f"CASE WHEN {o} THEN NULL ELSE {qi(c)} END AS {qi(c)}")
            elif is_integer(types[c]):  # 정수 컬럼은 경계 안쪽의 정수로 잘라 타입을 유지한다
                rep.append(f"CAST(CASE WHEN {x} < {lo} THEN ceil({lo}) WHEN {x} > {hi} THEN floor({hi}) ELSE {x} END AS {types[c]}) AS {qi(c)}")
            else:
                rep.append(f"CASE WHEN {x} < {lo} THEN {lo} WHEN {x} > {hi} THEN {hi} ELSE {x} END AS {qi(c)}")
        return f"{cte}SELECT *{excl} REPLACE ({', '.join(rep)}) FROM {IN}{join}"

    def report(self, p, con, in_path, out_path):
        cte, items, join = self._plan(p)
        src = f"read_parquet({qs(str(in_path))})"
        cnt = ", ".join(f"count(*) FILTER (WHERE coalesce({x} < {lo} OR {x} > {hi}, false))" for _, x, lo, hi in items)
        row = con.execute(f"{cte.replace(IN, src)}SELECT {cnt} FROM {src}{join}").fetchone()
        res = SkillResult(stats={"affected": {c: n for (c, *_), n in zip(items, row)}})
        for (c, *_), n in zip(items, row):
            if n:
                res.warnings.append(f"'{c}': 이상치 {n}개를 {ACTION_KO[p.get('action', 'null')]}")
        return res


SKILL = S()
