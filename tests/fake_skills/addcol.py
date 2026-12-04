from prep_studio.engine.sqlutil import IN, qi
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "addcol"; name = "addcol"; category = "t"; kind = "table"; version = 1
    params = [Param("name", "str", default="c")]

    def sql(self, params, schema):
        return f"SELECT *, 1 AS {qi(params.get('name', 'c'))} FROM {IN}"


SKILL = S()
