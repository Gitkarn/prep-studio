from prep_studio.engine.sqlutil import qi, qs
from prep_studio.skills._util import check_nonempty
from prep_studio.skills.base import Param, Skill, SkillResult


class S(Skill):
    id = "load-json"; name = "JSON 로드"; category = "파싱"; kind = "load"; version = 1
    description = "JSON/NDJSON을 펼쳐서 테이블로 읽습니다. 중첩 필드는 `a.b` 컬럼이 됩니다."
    params = [
        Param("flatten_depth", "int", "중첩 펼침 깊이", 3),
        Param("explode_arrays", "bool", "배열을 행으로 펼치기", False),
    ]

    def run(self, params, ctx):
        check_nonempty(ctx.in_path)
        depth, src = params.get("flatten_depth", 3), qs(str(ctx.in_path))
        rel = ctx.con.sql(f"SELECT * FROM read_json_auto({src})")
        sel, lists = [], []

        def walk(expr, typ, label, d):
            if typ.id == "struct" and d < depth:
                for cn, ct in typ.children:
                    walk(f"struct_extract({expr}, {qs(cn)})", ct, f"{label}.{cn}", d + 1)
            else:
                sel.append(f"{expr} AS {qi(label)}")
                if typ.id == "list":
                    lists.append(label)

        for name, typ in zip(rel.columns, rel.types):
            walk(qi(name), typ, name, 0)
        q = f"SELECT {', '.join(sel)} FROM read_json_auto({src})"
        if ctx.sample_rows:
            q += f" LIMIT {int(ctx.sample_rows)}"
        if params.get("explode_arrays"):
            for c in lists:
                q = f"SELECT * REPLACE (unnest({qi(c)}) AS {qi(c)}) FROM ({q})"
        ctx.con.execute(f"COPY ({q}) TO {qs(str(ctx.out_path))} (FORMAT parquet)")
        return SkillResult()


SKILL = S()
