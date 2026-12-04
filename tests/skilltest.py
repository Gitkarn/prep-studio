"""스킬 테스트 공용 도우미."""
import duckdb

from prep_studio.engine.sqlutil import IN, qs
from prep_studio.skills.base import RunCtx


def run_skill(skill, params, in_path, tmp_path, sample_rows=None):
    """text/load 스킬 실행 → (SkillResult, out_path)."""
    out = tmp_path / ("out.parquet" if skill.kind == "load" else "out.txt")
    res = skill.run(params, RunCtx(in_path, out, sample_rows, duckdb.connect(), tmp_path))
    return res, out


def table_of(parquet, order=None):
    con = duckdb.connect()
    q = f"SELECT * FROM read_parquet({qs(str(parquet))})" + (f" ORDER BY {order}" if order else "")
    cur = con.execute(q)
    return [d[0] for d in cur.description], cur.fetchall()


def types_of(parquet):
    rows = duckdb.connect().execute(f"DESCRIBE SELECT * FROM read_parquet({qs(str(parquet))})").fetchall()
    return {r[0]: r[1] for r in rows}


def apply_table(skill, params, rows, schema_sql, tmp_path):
    """table 스킬 실행: rows를 `schema_sql`(예: "a BIGINT, b VARCHAR")로 만든 표에 적용 → (컬럼명, 행, report결과)."""
    con = duckdb.connect()
    src = tmp_path / "in.parquet"
    con.execute(f"CREATE TABLE t ({schema_sql})")
    for r in rows:
        con.execute("INSERT INTO t VALUES (" + ",".join("?" * len(r)) + ")", list(r))
    con.execute(f"COPY t TO {qs(str(src))} (FORMAT parquet)")
    schema = [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({qs(str(src))})").fetchall()]
    params = skill.resolve(params, con, src)
    errs = skill.validate(params, schema)
    assert not errs, errs
    out = tmp_path / "out.parquet"
    sql = skill.sql(params, schema).replace(IN, f"read_parquet({qs(str(src))})")
    con.execute(f"COPY (SELECT * FROM ({sql})) TO {qs(str(out))} (FORMAT parquet)")
    res = skill.report(params, con, src, out)
    cols, data = table_of(out)
    return cols, data, res
