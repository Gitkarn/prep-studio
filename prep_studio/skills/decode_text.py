import codecs

from prep_studio.skills.base import Param, Skill, SkillResult

CANDIDATES = ["utf-8-sig", "cp949", "latin-1"]


def _detect(path) -> str:
    with open(path, "rb") as f:
        chunk = f.read(1 << 20)
    for enc in CANDIDATES:
        try:
            codecs.getincrementaldecoder(enc)().decode(chunk, final=False)  # 청크 끝의 잘린 글자는 허용
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


class S(Skill):
    id = "decode-text"; name = "인코딩·주석 정리"; category = "파싱"; kind = "text"; version = 1
    description = "인코딩을 utf-8로 바꾸고 앞부분·주석·빈 행을 정리합니다."
    params = [
        Param("encoding", "str", "인코딩", "auto", help="auto = utf-8 → cp949 → latin-1 순으로 시도"),
        Param("skip_lines", "int", "건너뛸 앞 줄 수", 0),
        Param("comment_prefix", "str", "주석 접두사", ""),
        Param("drop_blank", "bool", "빈 행 제거", False),
    ]

    def run(self, params, ctx):
        enc = params.get("encoding", "auto")
        if enc == "auto":
            enc = _detect(ctx.in_path)
        skip, prefix, blank = params.get("skip_lines", 0), params.get("comment_prefix", ""), params.get("drop_blank", False)
        written = 0
        with open(ctx.in_path, "r", encoding=enc, newline="") as f, open(ctx.out_path, "w", encoding="utf-8", newline="") as o:
            for i, line in enumerate(f):
                if i < skip or (prefix and line.startswith(prefix)) or (blank and not line.strip()):
                    continue
                if ctx.sample_rows is not None and written > ctx.sample_rows:
                    break
                o.write(line)
                written += 1
        return SkillResult(stats={"encoding": enc})


SKILL = S()
