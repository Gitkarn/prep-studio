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

    @staticmethod
    def _warn_skipped_lines(ctx, params, res):
        """DuckDB는 머리글이 데이터보다 필드가 적으면 그 줄을 설명줄로 보고 건너뛴다. 조용히 사라지지 않게 알린다."""
        if not params.get("header", True):
            return
        try:
            skip = ctx.con.execute(f"SELECT SkipRows FROM sniff_csv({qs(str(ctx.in_path))})").fetchone()[0]
        except duckdb.Error:
            return
        if skip:
            with open(ctx.in_path, "rb") as f:
                first = f.readline(300).decode("utf-8-sig", errors="replace").rstrip("\r\n")
            res.warnings.append(f"앞 {skip}줄을 건너뛰었습니다 (필드 수가 달라 설명줄로 판단): '{first}'. "
                                "머리글이 데이터보다 필드가 적다면 '구분자·헤더 정리'를 먼저 쓰세요.")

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

        self._warn_skipped_lines(ctx, params, res)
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
