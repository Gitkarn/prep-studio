import importlib.util
from pathlib import Path

from .base import Skill

_SKIP = {"base", "registry"}


class Registry:
    def __init__(self, dirs: list[Path]):
        self.dirs = [Path(d) for d in dirs]
        self.errors: dict[str, str] = {}
        self._skills: dict[str, Skill] = {}
        self.reload()

    def reload(self) -> None:
        self._skills, self.errors = {}, {}
        for d in self.dirs:
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.py")):
                if f.stem.startswith("_") or f.stem in _SKIP:
                    continue
                try:
                    spec = importlib.util.spec_from_file_location(f"_prep_skill_{f.stem}", f)
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    skill = mod.SKILL
                    self._skills[skill.id] = skill
                except Exception as e:  # 사용자 스킬 하나가 깨져도 나머지는 로드한다
                    self.errors[f.name] = f"{type(e).__name__}: {e}"

    def get(self, id: str) -> Skill:
        try:
            return self._skills[id]
        except KeyError:
            raise KeyError(f"알 수 없는 스킬: {id}") from None

    def all(self) -> list[Skill]:
        return list(self._skills.values())
