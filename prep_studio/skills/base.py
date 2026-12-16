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
    labels: dict | None = None  # enum 값 -> 화면에 보일 이름 (저장되는 값은 그대로)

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
    sample_method: str = "head"  # head = 앞 N행, random = 파일 전체에서 N행 무작위 (원래 순서 유지)


def _col_refs(p: "Param", v):
    """파라미터 값이 가리키는 컬럼 이름들 (list 항목 안의 컬럼 포함)."""
    if p.type == "column":
        return [v] if isinstance(v, str) else []
    if p.type == "columns":
        return list(v) if isinstance(v, list) else []
    if p.type == "list" and p.item and isinstance(v, list):
        return [c for d in v if isinstance(d, dict) for ip in p.item if ip.name in d for c in _col_refs(ip, d[ip.name])]
    return []


def _enum_errs(p: "Param", v):
    """enum 값이 options 안에 있는지 (list 항목 안의 enum 포함). 값이 SQL 조각이 되는 스킬이 있어 서버가 막는다."""
    if p.type == "enum" and p.options is not None and v not in (None, "") and v not in p.options:
        return [f"'{p.label or p.name}' 값 '{v}'은(는) 허용되지 않습니다 (가능: {', '.join(map(str, p.options))})"]
    if p.type == "list" and p.item and isinstance(v, list):
        return [e for d in v if isinstance(d, dict) for ip in p.item if ip.name in d for e in _enum_errs(ip, d[ip.name])]
    return []


class Skill:
    id = ""
    name = ""
    category = ""
    kind = "table"  # text | load | table
    version = 1
    description = ""
    sample_note = ""
    params: list[Param] = []

    def validate(self, params: dict, schema: Schema | None) -> list[str]:
        errs = []
        names = {c for c, _ in schema} if schema is not None else None
        for p in self.params:
            v = params.get(p.name, p.default)
            if p.required and v in (None, "", []):
                errs.append(f"'{p.label or p.name}' 값이 필요합니다")
            errs += _enum_errs(p, v)
            if names is None or v in (None, "", []):
                continue
            errs += [f"컬럼 '{c}'이(가) 없습니다" for c in _col_refs(p, v) if c not in names]
        return errs

    def cache_extra(self, params: dict) -> list:
        """파라미터 밖에서 결과에 영향을 주는 입력(예: join이 읽는 다른 파일)의 지문. 캐시 키에 섞인다."""
        return []

    def resolve(self, params: dict, con, in_path: Path) -> dict:
        """실행 직전에 데이터를 보고 파라미터를 확정한다 (예: resample의 source_step=auto). 기본은 그대로."""
        return params

    def sql(self, params: dict, schema: Schema) -> str:
        raise NotImplementedError

    def sql_sample(self, params: dict, schema: Schema, n: int | None) -> str:
        return self.sql(params, schema)

    def run(self, params: dict, ctx: RunCtx) -> SkillResult:
        raise NotImplementedError

    def report(self, params: dict, con, in_path: Path, out_path: Path) -> SkillResult:
        return SkillResult()

    def describe(self) -> dict:
        return {"id": self.id, "name": self.name, "category": self.category, "kind": self.kind,
                "version": self.version, "description": self.description,
                "params": [p.describe() for p in self.params]}
