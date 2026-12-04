from prep_studio.engine.sqlutil import IN, qi
from prep_studio.skills._util import RN, partition_sql, with_rn
from prep_studio.skills.base import Param, Skill

OPS = ["diff", "pct_change", "shift", "cumsum", "roll_mean", "roll_std", "roll_sum"]


class S(Skill):
    id = "diff-roll"; name = "차분·이동 통계"; category = "변환"; kind = "table"; version = 1
    description = "차분, 변화율, shift, 누적합, 이동 평균/표준편차/합을 새 컬럼(`<컬럼>_<연산>`)으로 만듭니다."
    params = [
        Param("columns", "columns", "대상 컬럼", [], required=True),
        Param("op", "enum", "연산", "diff", options=OPS),
        Param("periods", "int", "간격(행)", 1, visible_if={"op": ["diff", "pct_change", "shift"]}),
        Param("window", "int", "윈도우(행)", 3, visible_if={"op": ["roll_mean", "roll_std", "roll_sum"]}),
        Param("order_by", "column", "정렬 기준"),
        Param("partition_by", "columns", "그룹 기준", []),
        Param("suffix", "str", "접미사", "", help="비우면 `_<연산>`"),
    ]

    def sql(self, p, schema):
        op, n, w = p.get("op", "diff"), int(p.get("periods", 1)), int(p.get("window", 3))
        part = partition_sql(p.get("partition_by"))
        ordr = (qi(p["order_by"]) + ", " if p.get("order_by") else "") + RN
        over = f"{part}ORDER BY {ordr}"
        frame = f"ROWS BETWEEN {max(w - 1, 0)} PRECEDING AND CURRENT ROW"
        sh = (lambda x: f"lag({x}, {n}) OVER ({over})") if n >= 0 else (lambda x: f"lead({x}, {-n}) OVER ({over})")
        out = []
        for c in p["columns"]:
            x = f"CAST({qi(c)} AS DOUBLE)"
            if op == "diff":
                e = f"{x} - {sh(x)}"
            elif op == "pct_change":
                e = f"{x} / NULLIF({sh(x)}, 0) - 1"
            elif op == "shift":
                e = sh(x)
            elif op == "cumsum":
                e = f"sum({x}) OVER ({over} ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)"
            else:
                agg = {"roll_mean": "avg", "roll_std": "stddev_samp", "roll_sum": "sum"}[op]
                e = f"CASE WHEN count(*) OVER ({over} {frame}) = {w} THEN {agg}({x}) OVER ({over} {frame}) END"
            out.append(f"{e} AS {qi(c + (p.get('suffix') or '_' + op))}")
        return f"SELECT * EXCLUDE ({RN}), {', '.join(out)} FROM {with_rn(IN)} ORDER BY {RN}"


SKILL = S()
