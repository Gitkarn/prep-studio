from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Schema = list[tuple[str, str]]  # (컬럼명, DuckDB 타입)


@dataclass
class Param:
    name: str
    type: str  # str,int,float,bool,enum,column,columns,strs,regex,expr,path,list
    label: str = ""
    default: Any = None
    help: str = ""
    options: list | None = None
    required: bool = False
    item: list["Param"] | None = None  # type == "list"일 때 객체의 필드들
    visible_if: dict | None = None

    def describe(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "item"}
        d["label"] = self.label or self.name
        d["item"] = [p.describe() for p in self.item] if self.item else None
        return d


@dataclass
class SkillResult:
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)


@dataclass
class RunCtx:
    in_path: Path
    out_path: Path
    sample_rows: int | None
    con: Any  # duckdb connection
    tmp_dir: Path


def _col_refs(p: "Param", v):
    """파라미터 값이 가리키는 컬럼 이름들 (list 항목 안의 컬럼 포함)."""
    if p.type == "column":
        return [v] if isinstance(v, str) else []
    if p.type == "columns":
        return list(v) if isinstance(v, list) else []
    if p.type == "list" and p.item and isinstance(v, list):
        return [c for d in v if isinstance(d, dict) for ip in p.item if ip.name in d for c in _col_refs(ip, d[ip.name])]
    return []


class Skill:
    id = ""
    name = ""
    category = ""
    kind = "table"  # text | load | table
    version = 1
    description = ""
    params: list[Param] = []

    def validate(self, params: dict, schema: Schema | None) -> list[str]:
        errs = []
        names = {c for c, _ in schema} if schema is not None else None
        for p in self.params:
            v = params.get(p.name, p.default)
            if p.required and v in (None, "", []):
                errs.append(f"'{p.label or p.name}' 값이 필요합니다")
            if names is None or v in (None, "", []):
                continue
            errs += [f"컬럼 '{c}'이(가) 없습니다" for c in _col_refs(p, v) if c not in names]
        return errs

    def resolve(self, params: dict, con, in_path: Path) -> dict:
        """실행 직전에 데이터를 보고 파라미터를 확정한다 (예: resample의 source_step=auto). 기본은 그대로."""
        return params

    def sql(self, params: dict, schema: Schema) -> str:
        raise NotImplementedError

    def run(self, params: dict, ctx: RunCtx) -> SkillResult:
        raise NotImplementedError

    def report(self, params: dict, con, in_path: Path, out_path: Path) -> SkillResult:
        return SkillResult()

    def describe(self) -> dict:
        return {"id": self.id, "name": self.name, "category": self.category, "kind": self.kind,
                "version": self.version, "description": self.description,
                "params": [p.describe() for p in self.params]}
