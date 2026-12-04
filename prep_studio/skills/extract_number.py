from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.skills.base import Param, Skill, SkillResult

RE = r"^\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([A-Za-z%°µ/]*)\s*$"


class S(Skill):
    id = "extract-number"; name = "단위 문자열 → 숫자"; category = "정리"; kind = "table"; version = 1
    description = "`1600KHz` 같은 값에서 숫자를 뽑아 int/float로 바꿉니다. 실패한 값은 NULL 처리하고 개수를 알려줍니다."
    params = [
        Param("columns", "columns", "대상 컬럼", [], required=True),
        Param("unit_mode", "enum", "단위 처리", "strip", options=["strip", "convert"], help="strip = 단위를 버림, convert = 단위별 배율을 곱함"),
        Param("unit_factors", "list", "단위 배율", [], visible_if={"unit_mode": "convert"},
              item=[Param("unit", "str", "단위"), Param("factor", "float", "배율")]),
        Param("out_type", "enum", "결과 타입", "auto", options=["auto", "int", "float"], help="auto = float. 정수 결과는 int를 고르세요 (소수는 실패 처리)"),
        Param("unit_column", "str", "단위 보존 컬럼 접미사", "", help="비우면 단위를 보존하지 않음. 예: unit → `<컬럼>_unit`"),
        Param("keep_raw", "bool", "원본 보존", False, help="`<컬럼>_raw`에 원본 문자열을 남김"),
        Param("on_fail", "enum", "변환 실패 시", "null", options=["null", "error"]),
    ]

    def _parts(self, col, p):
        s = f"trim(CAST({qi(col)} AS VARCHAR))"
        m = f"regexp_matches({s}, {qs(RE)})"
        unit = f"regexp_extract({s}, {qs(RE)}, 2)"
        val = f"TRY_CAST(regexp_extract({s}, {qs(RE)}, 1) AS DOUBLE)"
        if p.get("unit_mode", "strip") == "convert":
            whens = "".join(f" WHEN {unit} = {qs(f['unit'])} THEN {float(f['factor'])!r}" for f in p.get("unit_factors") or [])
            val = f"({val} * CASE WHEN {unit} = '' THEN 1.0{whens} END)"
        val = f"CASE WHEN {m} THEN {val} END"
        if p.get("out_type", "auto") == "int":
            val = f"CASE WHEN ({val}) = round({val}) THEN CAST({val} AS BIGINT) END"
        fail = f"({s} IS NOT NULL AND {s} <> '' AND ({val}) IS NULL)"
        return s, m, unit, val, fail

    def sql(self, p, schema):
        rep, extra = [], []
        for c in p["columns"]:
            _, m, unit, val, fail = self._parts(c, p)
            if p.get("on_fail", "null") == "error":
                val = f"CASE WHEN {fail} THEN error({qs(f'{c}: 숫자로 바꿀 수 없는 값이 있습니다')}) ELSE ({val}) END"
            rep.append(f"({val}) AS {qi(c)}")
            if p.get("unit_column"):
                extra.append(f"CASE WHEN {m} THEN NULLIF({unit}, '') END AS {qi(c + '_' + p['unit_column'])}")
            if p.get("keep_raw"):
                extra.append(f"{qi(c)} AS {qi(c + '_raw')}")
        return f"SELECT * REPLACE ({', '.join(rep)}){''.join(', ' + e for e in extra)} FROM {IN}"

    def report(self, p, con, in_path, out_path):
        res, failed = SkillResult(), {}
        for c in p["columns"]:
            fail = self._parts(c, p)[4]
            n = con.execute(f"SELECT count(*) FROM read_parquet({qs(str(in_path))}) WHERE {fail}").fetchone()[0]
            failed[c] = n
            if n:
                res.warnings.append(f"'{c}': {n}개 값을 숫자로 바꾸지 못해 NULL 처리했습니다")
        res.stats["failed"] = failed
        return res


SKILL = S()
