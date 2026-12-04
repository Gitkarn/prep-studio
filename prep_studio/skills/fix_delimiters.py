import re

from prep_studio.skills._util import DELIMS
from prep_studio.skills.base import Param, Skill, SkillResult

BOM = b"\xef\xbb\xbf"


def _collapse(line: bytes, d: bytes) -> bytes:
    """따옴표 밖의 연속 구분자를 하나로 줄인다."""
    if b'"' not in line:
        return re.sub(re.escape(d) + b"{2,}", d, line)
    out, inq, prev = bytearray(), False, False
    for b in line:
        if b == 0x22:
            inq = not inq
        if b == d[0] and not inq:
            if prev:
                continue
            prev = True
        else:
            prev = False
        out.append(b)
    return bytes(out)


def _split_eol(line: bytes) -> tuple[bytes, bytes]:
    for eol in (b"\r\n", b"\n", b"\r"):
        if line.endswith(eol):
            return line[: -len(eol)], eol
    return line, b""


class S(Skill):
    id = "fix-delimiters"; name = "구분자·헤더 정리"; category = "파싱"; kind = "text"; version = 1
    description = "연속된 구분자(,,)를 하나로 줄입니다. 기본은 헤더 행만 고칩니다."
    params = [
        Param("scope", "enum", "범위", "header", options=["header", "all"], help="all이면 데이터 행의 빈 필드도 사라집니다"),
        Param("delimiter", "enum", "구분자", "auto", options=DELIMS),
        Param("collapse", "bool", "연속 구분자 압축", True),
    ]

    def run(self, params, ctx):
        scope, delim, collapse = params.get("scope", "header"), params.get("delimiter", "auto"), params.get("collapse", True)
        res = SkillResult()
        with open(ctx.in_path, "rb") as f, open(ctx.out_path, "wb") as o:
            first = f.readline()
            bom = BOM if first.startswith(BOM) else b""
            body, eol = _split_eol(first[len(bom):])
            d = delim.encode() if delim != "auto" else max([b",", b"\t", b";", b"|"], key=lambda c: (body.count(c), c == b","))
            fixed = _collapse(body, d) if collapse else body
            o.write(bom + fixed + eol)
            res.stats["header_changed"] = fixed != body
            n = 0
            for line in f:
                if ctx.sample_rows is not None and n >= ctx.sample_rows:
                    break
                if scope == "all" and collapse:
                    b, e = _split_eol(line)
                    line = _collapse(b, d) + e
                o.write(line)
                n += 1
        if scope == "all" and collapse:
            res.warnings.append("데이터 행에서도 연속 구분자를 줄였습니다. 빈 필드가 사라져 열이 밀릴 수 있습니다.")
        return res


SKILL = S()
