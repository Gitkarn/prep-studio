from pathlib import Path


def check_nonempty(p: Path) -> None:
    if Path(p).stat().st_size == 0:
        raise ValueError("빈 파일입니다")


DELIMS = ["auto", ",", "\t", ";", "|"]

RN = "__rn"  # 행 순서 보존용 임시 컬럼


def qi_list(cols) -> str:
    from prep_studio.engine.sqlutil import qi
    return ", ".join(qi(c) for c in cols)


def with_rn(IN: str) -> str:
    return f"(SELECT *, row_number() OVER () AS {RN} FROM {IN})"


def is_time_type(t: str) -> bool:
    return t.upper().startswith(("TIMESTAMP", "DATE"))


def lit_for(value, type_: str) -> str:
    """사용자 입력 값을 컬럼 타입에 맞는 SQL 리터럴로."""
    from prep_studio.engine.sqlutil import qs
    s = qs(str(value))
    return s if type_.upper() == "VARCHAR" else f"CAST({s} AS {type_})"

_NUM = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT",
        "UHUGEINT", "FLOAT", "DOUBLE", "REAL", "DECIMAL"}
_INT = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT"}


def is_numeric(t: str) -> bool:
    return t.upper().split("(")[0] in _NUM


def is_integer(t: str) -> bool:
    return t.upper() in _INT


def partition_sql(cols) -> str:
    return f"PARTITION BY {qi_list(cols)} " if cols else ""


def reader(path: str) -> str:
    """확장자에 맞는 DuckDB reader 식 (와일드카드 가능)."""
    from prep_studio.engine.sqlutil import qs
    ext = Path(path).suffix.lower()
    if ext in (".parquet", ".pq"):
        return f"read_parquet({qs(path)}, union_by_name=true)"
    if ext in (".json", ".ndjson"):
        return f"read_json_auto({qs(path)}, union_by_name=true)"
    return f"read_csv({qs(path)}, header=true, union_by_name=true)"


def file_sigs(patterns: list[str]) -> list:
    import glob
    out = []
    for pat in patterns:
        for f in sorted(glob.glob(pat)):
            st = Path(f).stat()
            out.append([f, st.st_size, st.st_mtime_ns, st.st_ctime_ns])
    return out


def sample_sql(sql: str, ctx) -> str:
    """로드 스킬의 샘플링: 앞 N행 또는 재현 가능한 무작위 N행(원래 행 순서 유지)."""
    if not ctx.sample_rows:
        return sql
    n = int(ctx.sample_rows)
    if getattr(ctx, "sample_method", "head") == "random":
        return (f"SELECT * EXCLUDE (__srn) FROM (SELECT * FROM (SELECT *, row_number() OVER () AS __srn FROM ({sql})) "
                f"USING SAMPLE reservoir({n} ROWS) REPEATABLE (42)) ORDER BY __srn")
    return f"SELECT * FROM ({sql}) LIMIT {n}"


def check_files(path: str) -> str | None:
    import glob
    return None if glob.glob(path) else f"파일이 없습니다: {path}"
