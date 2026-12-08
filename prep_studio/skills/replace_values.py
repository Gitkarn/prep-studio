from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "replace-values"; name = "값 치환"; category = "정리"; kind = "table"; version = 2
    description = "컬럼 값을 다른 값으로 바꿉니다. 정규식 모드는 `\\1` 같은 역참조를 쓸 수 있습니다."
    params = [
        Param("columns", "columns", "대상 컬럼", [], required=True),
        Param("mapping", "list", "치환 목록", [], required=True, item=[Param("from", "str", "찾을 값"), Param("to", "str", "바꿀 값"),
                                                                Param("to_null", "bool", "NULL로", False)]),
        Param("regex", "bool", "정규식", False),
    ]

    def sql(self, p, schema):
        types, maps, rep = dict(schema), p.get("mapping") or [], []
        for c in p["columns"]:
            q, t = qi(c), types[c]
            s = f"CAST({q} AS VARCHAR)"
            if p.get("regex"):
                e = s
                for m in maps:
                    e = (f"CASE WHEN regexp_matches({e}, {qs(m['from'])}) THEN NULL ELSE {e} END" if m.get("to_null")
                         else f"regexp_replace({e}, {qs(m['from'])}, {qs(m.get('to') or '')}, 'g')")
                e = e if t == "VARCHAR" else f"TRY_CAST({e} AS {t})"
            else:
                to = lambda m: ("NULL" if m.get("to_null") or m.get("to") is None
                                else qs(m["to"]) if t == "VARCHAR" else f"TRY_CAST({qs(m['to'])} AS {t})")
                # 숫자·날짜 컬럼은 값으로도 비교한다 ("1"이 1.0과 맞도록)
                hit = lambda m: f"{s} = {qs(m['from'])}" if t == "VARCHAR" else f"({s} = {qs(m['from'])} OR {q} = TRY_CAST({qs(m['from'])} AS {t}))"
                e = "CASE " + "".join(f"WHEN {hit(m)} THEN {to(m)} " for m in maps) + f"ELSE {q} END"
            rep.append(f"{e} AS {q}")
        return f"SELECT * REPLACE ({', '.join(rep)}) FROM {IN}"


SKILL = S()
