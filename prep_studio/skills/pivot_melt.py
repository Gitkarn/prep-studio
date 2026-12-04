from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.skills._util import RN, qi_list, with_rn
from prep_studio.skills.base import Param, Skill

AGGS = ["first", "sum", "avg", "min", "max", "count"]
MAX_NAMES = 1000


class S(Skill):
    id = "pivot-melt"; name = "형태 변환 (pivot/melt)"; category = "구조"; kind = "table"; version = 1
    description = "melt: 여러 값 컬럼을 (이름, 값) 두 컬럼의 긴 형태로. pivot: 긴 형태를 넓은 형태로 (이름 컬럼의 고유 값 1000개까지)."
    params = [
        Param("mode", "enum", "방향", "melt", options=["melt", "pivot"]),
        Param("id_columns", "columns", "유지할 컬럼", [], visible_if={"mode": "melt"}),
        Param("value_columns", "columns", "값 컬럼", [], visible_if={"mode": "melt"}),
        Param("var_name", "str", "이름 컬럼", "variable", visible_if={"mode": "melt"}),
        Param("value_name", "str", "값 컬럼 이름", "value", visible_if={"mode": "melt"}),
        Param("index", "columns", "행 기준", [], visible_if={"mode": "pivot"}),
        Param("names_from", "column", "새 컬럼 이름이 될 컬럼", None, visible_if={"mode": "pivot"}),
        Param("values_from", "column", "값 컬럼", None, visible_if={"mode": "pivot"}),
        Param("agg", "enum", "중복 시 집계", "first", options=AGGS, visible_if={"mode": "pivot"}),
    ]

    def resolve(self, p, con, in_path):
        if p.get("mode") != "pivot":
            return p
        q = f"SELECT DISTINCT CAST({qi(p['names_from'])} AS VARCHAR) v FROM read_parquet({qs(str(in_path))}) WHERE {qi(p['names_from'])} IS NOT NULL ORDER BY 1 LIMIT {MAX_NAMES + 1}"
        names = [r[0] for r in con.execute(q).fetchall()]
        if len(names) > MAX_NAMES:
            raise ValueError(f"'{p['names_from']}'의 고유 값이 {MAX_NAMES}개를 넘어 pivot할 수 없습니다")
        return {**p, "_names": names}

    def validate(self, p, schema):
        errs = super().validate(p, schema)
        if p.get("mode", "melt") == "melt" and not p.get("value_columns"):
            errs.append("값 컬럼을 하나 이상 고르세요")
        if p.get("mode") == "pivot" and not (p.get("names_from") and p.get("values_from")):
            errs.append("이름 컬럼과 값 컬럼을 고르세요")
        return errs

    def sql(self, p, schema):
        if p.get("mode", "melt") == "melt":
            ids, vals = p.get("id_columns") or [], p["value_columns"]
            sel = qi_list(ids + vals)
            return (f"SELECT {qi_list(ids) + ', ' if ids else ''}{qi(p.get('var_name', 'variable'))}, {qi(p.get('value_name', 'value'))} "
                    f"FROM (SELECT {sel} FROM {IN}) UNPIVOT ({qi(p.get('value_name', 'value'))} FOR {qi(p.get('var_name', 'variable'))} IN ({qi_list(vals)}))")
        names, idx, agg = p["_names"], p.get("index") or [], p.get("agg", "first")
        n, v = f"CAST({qi(p['names_from'])} AS VARCHAR)", qi(p["values_from"])
        f = f"first({v} ORDER BY {RN})" if agg == "first" else f"{agg}({v})"
        cols = ", ".join(f"{f} FILTER (WHERE {n} = {qs(x)}) AS {qi(x)}" for x in names)
        group = f" GROUP BY {qi_list(idx)} ORDER BY min({RN})" if idx else ""
        return f"SELECT {qi_list(idx) + ', ' if idx else ''}{cols} FROM {with_rn(IN)}{group}"


SKILL = S()
