from prep_studio.engine.safe_expr import ExprError, check_expr
from prep_studio.engine.sqlutil import IN, qi
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "derive-column"; name = "파생 컬럼"; category = "변환"; kind = "table"; version = 1
    description = "수식으로 새 컬럼을 만듭니다 (같은 이름이 있으면 덮어씀). 컬럼명은 큰따옴표로 감쌀 수 있습니다."
    params = [
        Param("name", "str", "새 컬럼 이름", "", required=True),
        Param("expr", "expr", "수식", "", required=True, help='예: (power - 30) / "my col"'),
    ]

    def validate(self, p, schema):
        errs = super().validate(p, schema)
        if schema is not None and p.get("expr"):
            try:
                check_expr(p["expr"], [c for c, _ in schema])
            except ExprError as e:
                errs.append(str(e))
        return errs

    def sql(self, p, schema):
        name, e = p["name"], f"({p['expr']})"
        if name in {c for c, _ in schema}:
            return f"SELECT * REPLACE ({e} AS {qi(name)}) FROM {IN}"
        return f"SELECT *, {e} AS {qi(name)} FROM {IN}"


SKILL = S()
