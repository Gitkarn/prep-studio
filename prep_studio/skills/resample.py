from prep_studio.engine.sqlutil import IN, qi, qs
from prep_studio.engine.timeutil import UNIT_NS, parse_duration
from prep_studio.skills._util import RN, is_integer, is_numeric, partition_sql, with_rn
from prep_studio.skills.base import Param, Skill, SkillResult

FILLS = ["spread_even", "repeat", "linear"]


class S(Skill):
    id = "resample"; name = "리샘플"; category = "시간/집계"; kind = "table"; version = 1
    description = ("시간 간격을 다시 맞춥니다. 업샘플(예: 1ms → 100us)은 컬럼별로 n등분(합계형)/값 유지(상태형)/선형 보간을, "
                   "다운샘플은 평균/합/마지막 값을 씁니다.")
    params = [
        Param("time_column", "column", "시간 컬럼", None, required=True),
        Param("time_unit", "enum", "시간 단위", "timestamp", options=["timestamp", "s", "ms", "us", "ns"], help="숫자 컬럼의 단위"),
        Param("target_step", "str", "목표 간격", "", required=True, help="예: 100us"),
        Param("source_step", "str", "원본 간격", "auto", help="auto = 간격의 중앙값"),
        Param("fills", "list", "업샘플 채움 방식", [], item=[Param("column", "column", "컬럼"), Param("mode", "enum", "방식", "repeat", options=FILLS)]),
        Param("default_fill", "enum", "기본 채움 방식", "repeat", options=FILLS),
        Param("down_agg", "enum", "다운샘플 집계", "avg", options=["avg", "sum", "last"]),
        Param("partition_by", "columns", "그룹 기준", []),
    ]

    def _tick(self, p):
        t = qi(p["time_column"])
        u = p.get("time_unit", "timestamp")
        return f"epoch_ns({t})" if u == "timestamp" else f"CAST(round(CAST({t} AS DOUBLE) * {UNIT_NS[u]}) AS BIGINT)"

    def _back(self, e, p, orig_type, step_ns):
        u = p.get("time_unit", "timestamp")
        if u == "timestamp":
            return f"CAST(make_timestamp_ns({e}) AS {orig_type})"
        if is_integer(orig_type) and step_ns % UNIT_NS[u] == 0:
            return f"CAST({e} // {UNIT_NS[u]} AS BIGINT)"
        return f"CAST({e} AS DOUBLE) / {UNIT_NS[u]}"

    MAX_OUT_ROWS = 2_000_000_000

    def _check_expansion(self, p, con, in_path):
        try:
            src, tgt = parse_duration(p["source_step"]), parse_duration(p["target_step"])
        except (ValueError, KeyError):
            return
        if src > tgt:
            n = con.execute(f"SELECT count(*) FROM read_parquet({qs(str(in_path))})").fetchone()[0]
            if n * (src // tgt) > self.MAX_OUT_ROWS:
                raise ValueError(f"업샘플 결과가 {n * (src // tgt):,}행이 되어 처리할 수 없습니다 (한도 {self.MAX_OUT_ROWS:,}행). 목표 간격을 키우세요")

    def resolve(self, p, con, in_path):
        if p.get("source_step", "auto") != "auto":
            self._check_expansion(p, con, in_path)
            return p
        part = partition_sql(p.get("partition_by"))
        tick = self._tick(p)
        g = con.execute(f"SELECT median(g) FROM (SELECT {tick} - lag({tick}) OVER ({part}ORDER BY {tick}) AS g "
                        f"FROM read_parquet({qs(str(in_path))})) WHERE g > 0").fetchone()[0]
        if g is None:
            raise ValueError("원본 시간 간격을 알 수 없습니다 (행이 2개 미만이거나 시간 값이 모두 같음)")
        q = {**p, "source_step": f"{round(g)}ns"}
        self._check_expansion(q, con, in_path)
        return q

    def validate(self, p, schema):
        errs = super().validate(p, schema)
        try:
            tgt = parse_duration(p.get("target_step", ""))
            if p.get("source_step", "auto") != "auto":
                src = parse_duration(p["source_step"])
                if src > tgt and src % tgt:
                    errs.append(f"원본 간격({p['source_step']})이 목표 간격({p['target_step']})의 정수배가 아닙니다")
        except ValueError as e:
            errs.append(str(e))
        return errs

    def sql(self, p, schema):
        tgt, src = parse_duration(p["target_step"]), parse_duration(p["source_step"])
        types, tcol = dict(schema), p["time_column"]
        parts = p.get("partition_by") or []
        fills = {f["column"]: f["mode"] for f in p.get("fills") or []}
        default, tick = p.get("default_fill", "repeat"), self._tick(p)
        if src == tgt:
            return f"SELECT * FROM {IN}"
        pby = partition_sql(parts)
        if src > tgt:
            k, helpers, sel = src // tgt, [], []
            for i, (c, t) in enumerate(schema):
                q = qi(c)
                if c == tcol:
                    sel.append(f"{self._back(f'(__tick + __i * {tgt})', p, t, tgt)} AS {q}")
                    continue
                mode = "repeat" if c in parts or not is_numeric(t) else fills.get(c, default)
                if mode == "spread_even":
                    sel.append(f"CAST({q} AS DOUBLE) / {k} AS {q}")
                elif mode == "linear":
                    helpers.append(f"lead({q}) OVER ({pby}ORDER BY __tick) AS __nx{i}")
                    sel.append(f"CAST({q} AS DOUBLE) + (CAST(coalesce(__nx{i}, {q}) AS DOUBLE) - CAST({q} AS DOUBLE)) * __i / {k} AS {q}")
                else:
                    sel.append(q)
            extra = "".join(f", {h}" for h in helpers)
            return (f"WITH b AS (SELECT *, {tick} AS __tick{extra} FROM {with_rn(IN)}) "
                    f"SELECT {', '.join(sel)} FROM b, range({k}) r(__i) ORDER BY b.{RN}, r.__i")
        agg = p.get("down_agg", "avg")
        bucket = f"__tick - ((__tick % {tgt}) + {tgt}) % {tgt}"
        sel = []
        for c, t in schema:
            q = qi(c)
            if c == tcol:
                sel.append(f"{self._back('__bucket', p, t, tgt)} AS {q}")
            elif c in parts:
                sel.append(q)
            elif is_numeric(t) and agg in ("avg", "sum"):
                sel.append(f"{agg}({q}) AS {q}")
            else:
                sel.append(f"last({q} ORDER BY {RN}) AS {q}")
        group = ", ".join([qi(c) for c in parts] + ["__bucket"])
        return (f"SELECT {', '.join(sel)} FROM (SELECT *, {bucket} AS __bucket FROM "
                f"(SELECT *, {tick} AS __tick FROM {with_rn(IN)})) GROUP BY {group} ORDER BY {group}")

    def report(self, p, con, in_path, out_path):
        res = SkillResult()
        tgt, src = parse_duration(p["target_step"]), parse_duration(p["source_step"])
        part = partition_sql(p.get("partition_by"))
        tick = self._tick(p)
        n = con.execute(f"SELECT count(*) FROM (SELECT {tick} - lag({tick}) OVER ({part}ORDER BY {tick}) AS g "
                        f"FROM read_parquet({qs(str(in_path))})) WHERE g IS NOT NULL AND g != {src}").fetchone()[0]
        res.stats["irregular_gaps"] = n
        if n:
            res.warnings.append(f"원본 간격({p['source_step']})과 다른 구간이 {n}곳 있습니다. 그 구간은 비거나 겹칠 수 있습니다.")
        if src > tgt:
            desc = con.execute(f"DESCRIBE SELECT * FROM read_parquet({qs(str(in_path))})").fetchall()
            skip = {p["time_column"], *(p.get("partition_by") or [])} | {f["column"] for f in p.get("fills") or []}
            for c, t, *_ in desc:
                if c not in skip and is_numeric(t):
                    res.warnings.append(f"'{c}': 채움 방식을 지정하지 않아 {p.get('default_fill', 'repeat')}로 처리했습니다")
        return res


SKILL = S()
