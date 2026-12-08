import duckdb

from prep_studio.engine.sqlutil import qs
from prep_studio.skills._util import check_nonempty, sample_sql
from prep_studio.skills.base import Param, Skill, SkillResult


def load_excel_ext(con) -> None:
    try:
        con.execute("LOAD excel")
    except duckdb.Error:
        try:
            con.execute("INSTALL excel")
            con.execute("LOAD excel")
        except duckdb.Error as e:
            raise ValueError(f"DuckDB excel 확장을 불러오지 못했습니다 (처음 한 번은 인터넷 연결이 필요합니다): {e}") from None


class S(Skill):
    id = "load-excel"; name = "Excel 로드"; category = "파싱"; kind = "load"; version = 1
    description = "xlsx 시트를 테이블로 읽습니다 (.xls는 지원하지 않음 — xlsx나 csv로 저장해 쓰세요)."
    params = [
        Param("sheet", "str", "시트 이름", "", help="비우면 첫 시트"),
        Param("range", "str", "셀 범위", "", help="예: A1:F200. 비우면 사용 중인 범위 전체"),
        Param("header", "bool", "헤더 행 있음", True),
        Param("infer_types", "bool", "타입 추론", True),
    ]

    def run(self, params, ctx):
        check_nonempty(ctx.in_path)
        load_excel_ext(ctx.con)
        opts = f"header={bool(params.get('header', True))}, all_varchar={not params.get('infer_types', True)}"
        if params.get("sheet"):
            opts += f", sheet={qs(params['sheet'])}"
        if params.get("range"):
            opts += f", range={qs(params['range'])}"
        src = f"SELECT * FROM read_xlsx({qs(str(ctx.in_path))}, {opts})"
        ctx.con.execute(f"COPY ({sample_sql(src, ctx)}) TO {qs(str(ctx.out_path))} (FORMAT parquet)")
        return SkillResult()


SKILL = S()
