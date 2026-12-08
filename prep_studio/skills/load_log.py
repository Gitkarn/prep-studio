import re

from prep_studio.engine.sqlutil import qi, qs
from prep_studio.skills._util import check_nonempty, sample_sql
from prep_studio.skills.base import Param, Skill, SkillResult

TS_NAMES = {"ts", "timestamp", "time"}


class S(Skill):
    id = "load-log"; name = "로그 정규식 로드"; category = "파싱"; kind = "load"; version = 1
    description = "줄마다 정규식(이름 있는 그룹)을 적용해 컬럼으로 나눕니다."
    params = [
        Param("pattern", "regex", "패턴", "", required=True, help=r"예: (?P<ts>\S+) (?P<lvl>\w+) (?P<msg>.*)"),
        Param("unparsed", "enum", "패턴에 안 맞는 행", "skip", options=["skip", "keep"], help="keep = `_unparsed` 컬럼에 원문 보존"),
        Param("timestamp_format", "str", "타임스탬프 형식", "", help="ts/timestamp/time 그룹에 strptime 형식 적용 (예: %Y-%m-%d %H:%M:%S)"),
    ]

    def run(self, params, ctx):
        check_nonempty(ctx.in_path)
        pat = params["pattern"]
        names = [n for n, _ in sorted(re.compile(pat).groupindex.items(), key=lambda kv: kv[1])]
        if not names:
            raise ValueError("패턴에 이름 있는 그룹 (?P<이름>...) 이 필요합니다")
        fmt, keep = params.get("timestamp_format", ""), params.get("unparsed", "skip") == "keep"
        lines = (f"read_csv({qs(str(ctx.in_path))}, columns={{'line': 'VARCHAR'}}, delim='\\x01', quote='', "
                 f"escape='', header=false, auto_detect=false)")
        if ctx.sample_rows:
            lines = f"({sample_sql(f'SELECT * FROM {lines}', ctx)})"
        cols = []
        for n in names:
            e = f"CASE WHEN m THEN s.{qi(n)} END"
            if fmt and n.lower() in TS_NAMES:
                e = f"try_strptime({e}, {qs(fmt)})"
            cols.append(f"{e} AS {qi(n)}")
        if keep:
            cols.append("CASE WHEN m THEN NULL ELSE line END AS _unparsed")
        names_sql = "[" + ", ".join(qs(n) for n in names) + "]"
        inner = f"SELECT line, regexp_matches(line, {qs(pat)}) AS m, regexp_extract(line, {qs(pat)}, {names_sql}) AS s FROM {lines}"
        bad = ctx.con.execute(f"SELECT count(*) FROM ({inner}) WHERE NOT m").fetchone()[0]
        q = f"SELECT {', '.join(cols)} FROM ({inner})" + ("" if keep else " WHERE m")
        ctx.con.execute(f"COPY ({q}) TO {qs(str(ctx.out_path))} (FORMAT parquet)")
        res = SkillResult(stats={"unparsed": bad})
        if bad:
            res.warnings.append(f"패턴에 맞지 않는 행 {bad}개를 {'`_unparsed`에 보존' if keep else '제외'}했습니다")
        return res


SKILL = S()
