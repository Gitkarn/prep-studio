from dataclasses import dataclass

import duckdb


@dataclass
class DuckConfig:
    threads: int
    memory_limit: str
    temp_dir: str = ""


def compute_resources(cores: int, ram_bytes: int, n_files: int, memory_limit: str | None = None) -> tuple[int, DuckConfig]:
    """일괄 워커 수와 워커당 DuckDB 설정. 편집용 슬롯 1개를 더해 메모리를 나눈다."""
    workers = min(max(n_files, 1), max(1, cores // 4))
    mem_mib = int(ram_bytes * 0.6 / (workers + 1)) // 2**20
    return workers, DuckConfig(threads=max(1, cores // workers), memory_limit=memory_limit or f"{mem_mib}MiB")


def connect(cfg: DuckConfig) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"SET threads = {int(cfg.threads)}")
    con.execute(f"SET memory_limit = '{cfg.memory_limit}'")
    if cfg.temp_dir:
        con.execute(f"SET temp_directory = '{cfg.temp_dir.replace(chr(39), chr(39) * 2)}'")
    return con
