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
