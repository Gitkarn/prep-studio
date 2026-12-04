IN = "__IN__"  # table 스킬 sql()이 입력 관계로 쓰는 토큰. 러너가 read_parquet('<path>')로 치환한다.


def qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def qs(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"
