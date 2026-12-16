import hashlib
import importlib.util
import logging
from pathlib import Path

from .base import Skill

_LOG = logging.getLogger(__name__)
_SKIP = {"base", "registry"}


class Registry:
    def __init__(self, dirs: list[Path]):
        self.dirs = [Path(d) for d in dirs]
        self.errors: dict[str, str] = {}
        self._skills: dict[str, tuple[Skill, str]] = {}
        self.reload()

    def reload(self) -> None:
        skills, errors = {}, {}
        for d in self.dirs:
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.py")):
                if f.stem.startswith("_") or f.stem in _SKIP:
                    continue
                try:
                    spec = importlib.util.spec_from_file_location(f"_prep_skill_{f.stem}", f)
                    mod = importlib.util.module_from_spec(spec)
                    source = f.read_bytes()
                    exec(compile(source, str(f), "exec", dont_inherit=True), mod.__dict__)
                    skill = mod.SKILL
                    if skill.id in skills:
                        _LOG.warning("Skill %s from %s overrides an already registered skill", skill.id, f)
                    identity = hashlib.sha256(str(f.absolute()).encode() + b"\0" + source).hexdigest()
                    skills[skill.id] = (skill, identity)
                except Exception as e:  # 사용자 스킬 하나가 깨져도 나머지는 로드한다
                    errors[f.name] = f"{type(e).__name__}: {e}"

        self._skills, self.errors = skills, errors

    def get(self, id: str) -> Skill:
        return self.get_with_identity(id)[0]

    def get_with_identity(self, id: str) -> tuple[Skill, str]:
        try:
            return self._skills[id]
        except KeyError:
            raise KeyError(f"알 수 없는 스킬: {id}") from None

    def all(self) -> list[Skill]:
        return [skill for skill, _ in self._skills.values()]
