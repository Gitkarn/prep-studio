# 테스트 전용 가짜 load 스킬 (실제 스킬은 prep_studio/skills/)
from prep_studio.engine.sqlutil import qs
from prep_studio.skills.base import Skill, SkillResult


class S(Skill):
    id = "load-delimited"; name = "load"; category = "파싱"; kind = "load"; version = 1

    def run(self, params, ctx):
        if ctx.in_path.stat().st_size == 0:
            raise ValueError('빈 파일입니다')
        lim = f" LIMIT {ctx.sample_rows}" if ctx.sample_rows else ""
        ctx.con.execute(f"COPY (SELECT * FROM read_csv({qs(str(ctx.in_path))}, header=true){lim}) "
                        f"TO {qs(str(ctx.out_path))} (FORMAT parquet)")
        return SkillResult()


SKILL = S()
