import time

from prep_studio.engine.sqlutil import IN
from prep_studio.skills.base import Param, Skill


class S(Skill):
    id = "slow"; name = "slow"; category = "t"; kind = "table"; version = 1
    params = [Param("seconds", "float", default=30)]

    def resolve(self, params, con, in_path):
        time.sleep(float(params.get("seconds", 30)))
        return params

    def sql(self, params, schema):
        return f"SELECT * FROM {IN}"


SKILL = S()
