from prep_studio.engine.sqlutil import IN, qi
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "sort"; name = "정렬"; category = "시간/집계"; kind = "table"; version = 1
    description = "컬럼 순서대로 정렬합니다 (컬럼마다 오름차순/내림차순). 이후 단계의 '행 순서'가 이 정렬을 따릅니다."
    params = [Param("by", "list", "정렬 기준", [], required=True, item=[
        Param("column", "column", "컬럼"),
        Param("order", "enum", "방향", "asc", options=["asc", "desc"], labels={"asc": "오름차순", "desc": "내림차순"})])]

    @staticmethod
    def _desc(b) -> bool:
        return b["order"] == "desc" if "order" in b else bool(b.get("desc"))  # desc: 예전 파이프라인의 체크박스 값

    def sql(self, p, schema):
        order = ", ".join(qi(b["column"]) + (" DESC" if self._desc(b) else "") for b in p["by"])
        return f"SELECT * FROM {IN} ORDER BY {order}"


SKILL = S()
