from prep_studio.engine.sqlutil import IN, qi
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "columns"; name = "컬럼 선택·이름·순서"; category = "정리"; kind = "table"; version = 1
    description = "컬럼을 고르거나 삭제하고, 순서를 바꾸고, 이름을 바꿉니다 (순서: 선택 → 삭제 → 순서 → 이름 변경)."
    params = [
        Param("select", "columns", "남길 컬럼", [], help="비우면 전체"),
        Param("drop", "columns", "삭제할 컬럼", []),
        Param("order", "columns", "앞에 둘 컬럼 순서", []),
        Param("rename", "list", "이름 변경", [], item=[Param("from", "column", "기존 이름"), Param("to", "str", "새 이름")]),
    ]

    def _plan(self, p, names):
        cols = [c for c in (p.get("select") or names) if c not in set(p.get("drop") or [])]
        order = [c for c in (p.get("order") or []) if c in cols]
        cols = order + [c for c in cols if c not in order]
        ren = {r["from"]: r["to"] for r in p.get("rename") or [] if r.get("to")}
        return [(c, ren.get(c, c)) for c in cols]

    def validate(self, p, schema):
        errs = super().validate(p, schema)
        if schema is not None and not errs:
            out = [new for _, new in self._plan(p, [c for c, _ in schema])]
            errs += [f"중복된 컬럼 이름: {n}" for n in dict.fromkeys(n for n in out if out.count(n) > 1)]
        return errs

    def sql(self, p, schema):
        plan = self._plan(p, [c for c, _ in schema])
        return f"SELECT {', '.join(qi(c) if c == n else f'{qi(c)} AS {qi(n)}' for c, n in plan)} FROM {IN}"


SKILL = S()
