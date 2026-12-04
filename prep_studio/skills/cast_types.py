from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.skills.base import Param, Skill, SkillResult

TYPES = {"int": "BIGINT", "float": "DOUBLE", "str": "VARCHAR", "bool": "BOOLEAN", "date": "DATE", "timestamp": "TIMESTAMP"}


class S(Skill):
    id = "cast-types"; name = "타입 변환"; category = "정리"; kind = "table"; version = 1
    description = "컬럼 타입을 바꿉니다. 날짜/시각은 형식(예: %Y/%m/%d)을 지정할 수 있습니다."
    params = [
        Param("casts", "list", "변환 목록", [], required=True, item=[
            Param("column", "column", "컬럼"), Param("type", "enum", "타입", "float", options=list(TYPES)),
            Param("format", "str", "형식 (날짜/시각)")]),
        Param("on_fail", "enum", "변환 실패 시", "null", options=["null", "error"]),
    ]

    def _expr(self, c, p, strict):
        t, fmt = TYPES[c["type"]], c.get("format")
        col = qi(c["column"])
        if fmt and t in ("DATE", "TIMESTAMP"):
            e = f"{'strptime' if strict else 'try_strptime'}(CAST({col} AS VARCHAR), {qs(fmt)})"
            return e if t == "TIMESTAMP" else f"CAST({e} AS DATE)"
        return f"{'CAST' if strict else 'TRY_CAST'}({col} AS {t})"

    def sql(self, p, schema):
        strict = p.get("on_fail", "null") == "error"
        rep = ", ".join(f"{self._expr(c, p, strict)} AS {qi(c['column'])}" for c in p["casts"])
        return f"SELECT * REPLACE ({rep}) FROM {IN}"

    def report(self, p, con, in_path, out_path):
        res, failed = SkillResult(), {}
        for c in p["casts"]:
            n = con.execute(f"SELECT count(*) FROM read_parquet({qs(str(in_path))}) "
                            f"WHERE {qi(c['column'])} IS NOT NULL AND {self._expr(c, p, False)} IS NULL").fetchone()[0]
            failed[c["column"]] = n
            if n:
                res.warnings.append(f"'{c['column']}': {n}개 값을 {c['type']}으로 바꾸지 못해 NULL 처리했습니다")
        res.stats["failed"] = failed
        return res


SKILL = S()
