from prep_studio.engine.sqlutil import IN
from prep_studio.skills.base import Skill


class S(Skill):
    id = "noop"; name = "noop"; category = "t"; kind = "table"; version = 1

    def sql(self, params, schema):
        return f"SELECT * FROM {IN}"


SKILL = S()
