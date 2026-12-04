from prep_studio.skills._util import check_files, file_sigs, reader
from prep_studio.engine.sqlutil import IN
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "append-files"; name = "파일 이어붙이기"; category = "구조"; kind = "table"; version = 1
    description = "다른 파일(와일드카드 가능)의 행을 아래에 이어붙입니다. 이름 기준으로 합치고 없는 컬럼은 NULL."
    params = [
        Param("paths", "list", "파일 경로", [], required=True, item=[Param("path", "path", "경로/와일드카드")]),
        Param("union_by_name", "bool", "컬럼 이름 기준", True),
    ]

    def validate(self, p, schema):
        errs = super().validate(p, schema)
        errs += [e for x in p.get("paths") or [] if (e := check_files(x["path"]))]
        return errs

    def cache_extra(self, p):
        return file_sigs([x["path"] for x in p.get("paths") or []])

    def sql(self, p, schema):
        op = "UNION ALL BY NAME" if p.get("union_by_name", True) else "UNION ALL"
        return f" {op} ".join([f"SELECT * FROM {IN}"] + [f"SELECT * FROM {reader(x['path'])}" for x in p["paths"]])


SKILL = S()
