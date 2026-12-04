from prep_studio.engine.sqlutil import qi, qs
from prep_studio.skills._util import check_nonempty
from prep_studio.skills.base import Param, Skill, SkillResult


class S(Skill):
    id = "load-parquet"; name = "Parquet 로드"; category = "파싱"; kind = "load"; version = 1
    description = "Parquet 파일을 읽습니다."
    params = [Param("columns", "columns", "컬럼 선택", [], help="비우면 전체")]

    def run(self, params, ctx):
        check_nonempty(ctx.in_path)
        cols = ", ".join(qi(c) for c in params.get("columns") or []) or "*"
        lim = f" LIMIT {int(ctx.sample_rows)}" if ctx.sample_rows else ""
        ctx.con.execute(f"COPY (SELECT {cols} FROM read_parquet({qs(str(ctx.in_path))}){lim}) "
                        f"TO {qs(str(ctx.out_path))} (FORMAT parquet)")
        return SkillResult()


SKILL = S()
