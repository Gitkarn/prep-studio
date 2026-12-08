from prep_studio.engine.sqlutil import IN, qi
from prep_studio.engine.timeutil import UNIT_NS, parse_duration
from prep_studio.skills._util import RN, is_integer, qi_list, with_rn
from prep_studio.skills.base import Param, Skill

FUNCS = ["avg", "sum", "min", "max", "count", "first", "last", "median", "std"]


class S(Skill):
    id = "group-aggregate"; name = "그룹 집계"; category = "시간/집계"; kind = "table"; version = 1
    description = "키 컬럼 및/또는 시간 버킷(예: 100ms, 1s, 5min)별로 집계합니다."
    params = [
        Param("keys", "columns", "그룹 키", []),
        Param("time_column", "column", "시간 컬럼", None, help="비우면 시간 버킷 없이 키로만 묶음"),
        Param("time_unit", "enum", "시간 단위", "timestamp", options=["timestamp", "s", "ms", "us", "ns"]),
        Param("interval", "str", "버킷 간격", "", help="예: 100ms, 1s, 5min"),
        Param("aggs", "list", "집계", [], item=[
            Param("column", "column", "컬럼"), Param("func", "enum", "함수", "avg", options=FUNCS), Param("as", "str", "출력 이름")]),
    ]

    def validate(self, p, schema):
        errs = super().validate(p, schema)
        if not (p.get("keys") or p.get("time_column") or p.get("aggs")):
            errs.append("그룹 키, 시간 컬럼, 집계 중 하나 이상을 정하세요")
        if any(not a.get("column") for a in p.get("aggs") or []):
            errs.append("집계 목록에 컬럼을 고르지 않은 줄이 있습니다")
        if p.get("time_column"):
            try:
                ns = parse_duration(p.get("interval", ""))
                if p.get("time_unit", "timestamp") == "timestamp" and ns % 1000:
                    errs.append("timestamp 버킷 간격은 1us 단위여야 합니다")
            except ValueError as e:
                errs.append(str(e))
        return errs

    def _bucket(self, p, types):
        t, unit = qi(p["time_column"]), p.get("time_unit", "timestamp")
        ns = parse_duration(p["interval"])
        if unit == "timestamp":
            return f"time_bucket(to_microseconds({ns // 1000}), {t})"
        step = ns / UNIT_NS[unit]
        if step == int(step) and is_integer(types[p["time_column"]]):
            return f"CAST(floor(CAST({t} AS DOUBLE) / {int(step)}) * {int(step)} AS BIGINT)"
        return f"floor({t} / {step!r}) * {step!r}"

    def sql(self, p, schema):
        keys, aggs, types = p.get("keys") or [], p.get("aggs") or [], dict(schema)
        sel = [qi(k) for k in keys]
        if p.get("time_column"):
            sel.append(f"{self._bucket(p, types)} AS {qi(p['time_column'])}")
        for a in aggs:
            c, f = qi(a["column"]), a.get("func", "avg")
            e = {"first": f"first({c} ORDER BY {RN})", "last": f"last({c} ORDER BY {RN})", "std": f"stddev_samp({c})"}.get(f, f"{f}({c})")
            sel.append(f"{e} AS {qi(a.get('as') or a['column'] + '_' + f)}")
        n_group = len(keys) + (1 if p.get("time_column") else 0)
        order = f" ORDER BY {', '.join(str(i + 1) for i in range(n_group))}" if n_group else ""
        return f"SELECT {', '.join(sel)} FROM {with_rn(IN)} GROUP BY ALL{order}"


SKILL = S()
