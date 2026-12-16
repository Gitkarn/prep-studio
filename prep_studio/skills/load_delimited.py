import duckdb

from prep_studio.engine.sqlutil import qs
from prep_studio.skills._util import DELIMS, check_nonempty, sample_sql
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

        def query(all_varchar: bool, sniff_rows: int | None = None):
            opts = f"header={bool(params.get('header', True))}, all_varchar={all_varchar}"
            if params.get("delimiter", "auto") != "auto":
                opts += f", delim={qs(params['delimiter'])}"
            if sniff_rows is not None:
                opts += f", sample_size={sniff_rows}"
            return f"SELECT * FROM read_csv({qs(str(ctx.in_path))}, {opts})"

        def go(sql):
            ctx.con.execute(f"COPY ({sample_sql(sql, ctx)}) TO {qs(str(ctx.out_path))} (FORMAT parquet)")

        self._warn_skipped_lines(ctx, params, res)
        if not params.get("infer_types", True):
            go(query(True))
            return res
        initial = query(False)
        try:
            go(initial)
        except duckdb.ConversionException:
            before = {r[0]: r[1] for r in ctx.con.execute(f"DESCRIBE {initial}").fetchall()}
            retry = query(False, ctx.sample_rows if ctx.sample_rows is not None else -1)
            try:
                go(retry)
            except duckdb.ConversionException:
                go(query(True))
            after = ctx.con.execute(f"DESCRIBE SELECT * FROM read_parquet({qs(str(ctx.out_path))})").fetchall()
            promoted = [r[0] for r in after if r[1] == "VARCHAR" and before.get(r[0]) != "VARCHAR"]
            if promoted:
                res.warnings.append(f"타입 추론을 다시 실행해 문자열로 읽은 컬럼: {', '.join(promoted)}")
        return res


SKILL = S()
