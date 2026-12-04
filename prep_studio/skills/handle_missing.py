from prep_studio.engine.sqlutil import IN, qi
from prep_studio.skills._util import RN, is_time_type, lit_for, qi_list, with_rn
from prep_studio.skills.base import Param, Skill

METHODS = ["drop", "const", "ffill", "bfill", "linear", "mean", "median"]


class S(Skill):
    id = "handle-missing"; name = "결측 처리"; category = "정리"; kind = "table"; version = 1
    description = "결측값을 삭제하거나 채웁니다. 앞값/뒷값/보간은 정렬 기준(없으면 행 순서)과 그룹(partition_by)을 따릅니다."
    params = [
        Param("columns", "columns", "대상 컬럼", [], required=True),
        Param("method", "enum", "방법", "ffill", options=METHODS),
        Param("value", "str", "채울 값", "", visible_if={"method": "const"}),
        Param("order_by", "column", "정렬 기준"),
        Param("partition_by", "columns", "그룹 기준", []),
    ]

    def sql(self, p, schema):
        cols, method, types = p["columns"], p.get("method", "ffill"), dict(schema)
        if method == "drop":
            return f"SELECT * FROM {IN} WHERE " + " AND ".join(f"{qi(c)} IS NOT NULL" for c in cols)
        part = f"PARTITION BY {qi_list(p['partition_by'])} " if p.get("partition_by") else ""
        order = p.get("order_by")
        ord_sql = (qi(order) + ", " if order else "") + RN
        back = f"({part}ORDER BY {ord_sql} ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)"
        fwd = f"({part}ORDER BY {ord_sql} ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING)"
        base, rep, helpers = with_rn(IN), [], []
        for i, c in enumerate(cols):
            q = qi(c)
            if method == "ffill":
                rep.append(f"last_value({q} IGNORE NULLS) OVER {back} AS {q}")
            elif method == "bfill":
                rep.append(f"first_value({q} IGNORE NULLS) OVER {fwd} AS {q}")
            elif method == "mean":
                rep.append(f"coalesce({q}, avg({q}) OVER ({part.strip()})) AS {q}")
            elif method == "median":
                rep.append(f"coalesce({q}, median({q}) OVER ({part.strip()})) AS {q}")
            elif method == "const":
                rep.append(f"coalesce({q}, {lit_for(p.get('value', ''), types[c])}) AS {q}")
            elif method == "linear":
                x = "CAST(__rn AS DOUBLE)"
                if order:
                    x = f"epoch(CAST({qi(order)} AS TIMESTAMP))" if is_time_type(types[order]) else f"CAST({qi(order)} AS DOUBLE)"
                v = f"CAST({q} AS DOUBLE)"
                xv = f"CASE WHEN {q} IS NOT NULL THEN {x} END"
                helpers += [f"last_value({v} IGNORE NULLS) OVER {back} AS __pv{i}", f"last_value({xv} IGNORE NULLS) OVER {back} AS __px{i}",
                            f"first_value({v} IGNORE NULLS) OVER {fwd} AS __nv{i}", f"first_value({xv} IGNORE NULLS) OVER {fwd} AS __nx{i}"]
                rep.append(f"CASE WHEN {q} IS NOT NULL THEN {v} WHEN __pv{i} IS NULL OR __nv{i} IS NULL THEN NULL "
                           f"ELSE __pv{i} + (__nv{i} - __pv{i}) * ({x} - __px{i}) / NULLIF(__nx{i} - __px{i}, 0) END AS {q}")
        if helpers:
            base = f"(SELECT *, {', '.join(helpers)} FROM {base})"
        excl = ", ".join([RN] + [f"__{k}{i}" for i in range(len(cols)) for k in ("pv", "px", "nv", "nx")] if helpers else [RN])
        return f"SELECT * EXCLUDE ({excl}) REPLACE ({', '.join(rep)}) FROM {base} ORDER BY {RN}"


SKILL = S()
