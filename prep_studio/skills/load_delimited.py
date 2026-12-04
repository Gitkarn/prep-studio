import duckdb

from prep_studio.engine.sqlutil import qs
from prep_studio.skills._util import DELIMS, check_nonempty
from prep_studio.skills.base import Param, Skill, SkillResult


class S(Skill):
    id = "load-delimited"; name = "구분 텍스트 로드"; category = "파싱"; kind = "load"; version = 1
    description = "csv/tsv/txt를 테이블로 읽습니다."
    params = [
        Param("delimiter", "enum", "구분자", "auto", options=DELIMS),
        Param("header", "bool", "헤더 행 있음", True),
        Param("infer_types", "bool", "타입 추론", True),
    ]

    def run(self, params, ctx):
        check_nonempty(ctx.in_path)
        res = SkillResult()
        lim = f" LIMIT {int(ctx.sample_rows)}" if ctx.sample_rows else ""

        def go(all_varchar: bool):
            opts = f"header={bool(params.get('header', True))}, all_varchar={all_varchar}"
            if params.get("delimiter", "auto") != "auto":
                opts += f", delim={qs(params['delimiter'])}"
            ctx.con.execute(f"COPY (SELECT * FROM read_csv({qs(str(ctx.in_path))}, {opts}){lim}) "
                            f"TO {qs(str(ctx.out_path))} (FORMAT parquet)")

        if not params.get("infer_types", True):
            go(True)
            return res
        try:
            go(False)
        except duckdb.Error:  # 앞쪽 행으로 추론한 타입이 뒤쪽 행(예: 단위 붙은 값)과 충돌
            go(True)
            res.warnings.append("타입 추론에 실패해 모든 컬럼을 문자열로 읽었습니다. 필요하면 단위 제거·타입 변환 스킬을 쓰세요.")
        return res


SKILL = S()
