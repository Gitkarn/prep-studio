from prep_studio.engine.sqlutil import IN
from prep_studio.skills._util import RN, qi_list, with_rn
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "drop-duplicates"; name = "중복 제거"; category = "정리"; kind = "table"; version = 1
    description = "기준 컬럼(비우면 전체)이 같은 행 중 하나만 남깁니다."
    params = [
        Param("subset", "columns", "기준 컬럼", [], help="비우면 모든 컬럼"),
        Param("keep", "enum", "남길 행", "first", options=["first", "last"]),
    ]

    def sql(self, p, schema):
        cols = p.get("subset") or [c for c, _ in schema]
        d = " DESC" if p.get("keep", "first") == "last" else ""
        return (f"SELECT * EXCLUDE ({RN}) FROM {with_rn(IN)} "
                f"QUALIFY row_number() OVER (PARTITION BY {qi_list(cols)} ORDER BY {RN}{d}) = 1 ORDER BY {RN}")


SKILL = S()
