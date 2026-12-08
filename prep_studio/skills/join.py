import duckdb

from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.engine.timeutil import parse_duration
from prep_studio.skills._util import RN, check_files, file_sigs, is_time_type, reader, with_rn
from prep_studio.skills.base import Param, Skill, SkillResult


def _right_cols(path: str):
    with duckdb.connect() as con:
        return [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM {reader(path)}").fetchall()]


class S(Skill):
    id = "join"; name = "조인"; category = "구조"; kind = "table"; version = 1
    description = ("다른 파일과 키로 조인합니다. asof는 마지막 키가 가장 가까운 이전 값(<=)과 맞춰지고 tolerance를 넘으면 NULL. "
                   "오른쪽 키 컬럼은 버리고, 이름이 겹치는 컬럼에는 접미사를 붙입니다.")
    params = [
        Param("right_path", "path", "오른쪽 파일", "", required=True),
        Param("left_on", "columns", "왼쪽 키", [], required=True),
        Param("right_on", "strs", "오른쪽 키", [], required=True, help="왼쪽 키와 같은 개수"),
        Param("how", "enum", "방식", "inner", options=["inner", "left", "asof"]),
        Param("tolerance", "str", "허용 오차 (asof)", "", visible_if={"how": "asof"}, help="숫자 키: 숫자, 시각 키: 100ms 같은 간격"),
        Param("suffix", "str", "겹치는 컬럼 접미사", "_r"),
    ]

    def cache_extra(self, p):
        return file_sigs([p["right_path"]] if p.get("right_path") else [])

    def validate(self, p, schema):
        errs = super().validate(p, schema)
        if p.get("right_path") and (e := check_files(p["right_path"])):
            return errs + [e]
        if len(p.get("left_on") or []) != len(p.get("right_on") or []):
            errs.append("왼쪽 키와 오른쪽 키의 개수가 같아야 합니다")
        elif p.get("right_path") and schema is not None:
            have = {c for c, _ in _right_cols(p["right_path"])}
            errs += [f"오른쪽 파일에 컬럼 '{c}'이(가) 없습니다" for c in p["right_on"] if c not in have]
        return errs

    def sql(self, p, schema):
        lnames, types = {c for c, _ in schema}, dict(schema)
        rcols, rkeys, how = _right_cols(p["right_path"]), p["right_on"], p.get("how", "inner")
        pairs = list(zip(p["left_on"], rkeys))
        conds = [f"l.{qi(a)} = r.{qi(b)}" for a, b in pairs]
        tol = None
        if how == "asof":
            a, b = pairs[-1]
            conds[-1] = f"l.{qi(a)} >= r.{qi(b)}"
            if p.get("tolerance"):
                tol = (f"to_microseconds({parse_duration(p['tolerance']) // 1000})" if is_time_type(types[a])
                       else repr(float(p["tolerance"])))
                diff = f"l.{qi(a)} - r.{qi(b)}"
        sel = []
        for c, _ in rcols:
            if c in rkeys:
                continue
            e = f"r.{qi(c)}" if tol is None else f"CASE WHEN {diff} <= {tol} THEN r.{qi(c)} END"
            sel.append(f"{e} AS {qi(c + p.get('suffix', '_r') if c in lnames else c)}")
        kw = {"inner": "JOIN", "left": "LEFT JOIN", "asof": "ASOF LEFT JOIN"}[how]
        extra = "".join(", " + s for s in sel)
        return (f"SELECT l.* EXCLUDE ({RN}){extra} FROM {with_rn(IN)} l {kw} {reader(p['right_path'])} r "
                f"ON {' AND '.join(conds)} ORDER BY l.{RN}")

    def report(self, p, con, in_path, out_path):
        """행이 늘었는지(오른쪽 키 중복)와 짝이 없는 왼쪽 행 수를 알린다. 조인은 조용히 행을 불리거나 버리기 쉽다."""
        src = f"read_parquet({qs(str(in_path))})"
        n_in = con.execute(f"SELECT count(*) FROM {src}").fetchone()[0]
        n_out = con.execute(f"SELECT count(*) FROM read_parquet({qs(str(out_path))})").fetchone()[0]
        res = SkillResult(stats={"rows_in": n_in, "rows_out": n_out})
        how = p.get("how", "inner")
        if how != "asof":
            on = " AND ".join(f"l.{qi(a)} = r.{qi(b)}" for a, b in zip(p["left_on"], p["right_on"]))
            unmatched = con.execute(f"SELECT count(*) FROM {src} l WHERE NOT EXISTS "
                                    f"(SELECT 1 FROM {reader(p['right_path'])} r WHERE {on})").fetchone()[0]
            res.stats["unmatched"] = unmatched
            if unmatched:
                res.warnings.append(f"오른쪽 파일에 짝이 없는 왼쪽 행이 {unmatched:,}개 있습니다 "
                                    f"({'결과에서 빠졌습니다' if how == 'inner' else '오른쪽 컬럼이 NULL입니다'})")
        if n_out > n_in:
            res.warnings.append(f"조인 후 행이 {n_in:,} → {n_out:,}개로 늘었습니다 (오른쪽 키가 중복되어 한 행이 여러 행과 맞았습니다)")
        return res


SKILL = S()
