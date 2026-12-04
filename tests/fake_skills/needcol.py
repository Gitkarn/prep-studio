from prep_studio.engine.sqlutil import IN, qi
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "needcol"; name = "needcol"; category = "t"; kind = "table"; version = 1
    params = [Param("col", "column", required=True)]

    def sql(self, params, schema):
        return f"SELECT {qi(params['col'])} FROM {IN}"


SKILL = S()
