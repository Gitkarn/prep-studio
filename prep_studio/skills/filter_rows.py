import csv

from prep_studio.engine.safe_expr import ExprError, check_expr
from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.skills._util import lit_for
from prep_studio.skills.base import Param, Skill

OPS = ["=", "!=", ">", ">=", "<", "<=", "contains", "startswith", "endswith", "in", "is_null", "not_null"]


class S(Skill):
    id = "filter-rows"; name = "행 필터"; category = "정리"; kind = "table"; version = 2
    description = "조건을 만족하는 행만 남깁니다. 조건 목록 또는 안전한 수식을 쓸 수 있습니다."
    params = [
        Param("mode", "enum", "방식", "conditions", options=["conditions", "expr"]),
        Param("conditions", "list", "조건", [], visible_if={"mode": "conditions"}, item=[
            Param("column", "column", "컬럼"), Param("op", "enum", "연산", "=", options=OPS), Param("value", "str", "값")],
              help="!= 는 NULL 행을 남깁니다. in 은 쉼표로 구분하고, 쉼표가 든 값은 \"큰따옴표\"로 감쌉니다"),
        Param("combine", "enum", "조건 결합", "and", options=["and", "or"], visible_if={"mode": "conditions"}),
        Param("expr", "expr", "수식", "", visible_if={"mode": "expr"}, help="예: value > 3 and group = 'a'"),
    ]

    def validate(self, p, schema):
        errs = super().validate(p, schema)
        if p.get("mode") == "expr" and schema is not None:
            try:
                check_expr(p.get("expr", ""), [c for c, _ in schema])
            except ExprError as e:
                errs.append(str(e))
        return errs

    def sql(self, p, schema):
        if p.get("mode") == "expr":
            where = f"({p['expr']})"
        else:
            types, parts = dict(schema), []
            for c in p.get("conditions") or []:
                col, op, v = qi(c["column"]), c.get("op", "="), c.get("value", "")
                t = types[c["column"]]
                if op in ("is_null", "not_null"):
                    parts.append(f"{col} IS {'NOT ' if op == 'not_null' else ''}NULL")
                elif op == "contains":
                    parts.append(f"contains(CAST({col} AS VARCHAR), {qs(v)})")
                elif op == "startswith":
                    parts.append(f"starts_with(CAST({col} AS VARCHAR), {qs(v)})")
                elif op == "endswith":
                    parts.append(f"ends_with(CAST({col} AS VARCHAR), {qs(v)})")
                elif op == "in":
                    vals = next(csv.reader([v], skipinitialspace=True), [])
                    parts.append(f"{col} IN ({', '.join(lit_for(x.strip(), t) for x in vals) or 'NULL'})")
                elif op == "!=":  # NULL은 '그 값이 아님'이므로 남긴다
                    parts.append(f"{col} IS DISTINCT FROM {lit_for(v, t)}")
                elif op in ("=", ">", ">=", "<", "<="):
                    parts.append(f"{col} {op} {lit_for(v, t)}")
                else:
                    raise ValueError(f"알 수 없는 연산: {op}")
            where = f"({(' OR ' if p.get('combine') == 'or' else ' AND ').join(parts)})" if parts else "true"
        return f"SELECT * FROM {IN} WHERE {where}"


SKILL = S()
