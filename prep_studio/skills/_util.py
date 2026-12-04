from pathlib import Path


def check_nonempty(p: Path) -> None:
    if Path(p).stat().st_size == 0:
        raise ValueError("빈 파일입니다")


DELIMS = ["auto", ",", "\t", ";", "|"]
