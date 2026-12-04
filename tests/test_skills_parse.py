import json

import pytest

from prep_studio.skills.registry import Registry
from skilltest import run_skill, table_of, types_of

import prep_studio.skills as _pkg
from pathlib import Path

REG = Registry([Path(_pkg.__file__).parent])


def sk(id):
    return REG.get(id)


def text_of(p):
    return p.read_bytes()


def test_fix_delimiters_header_only(tmp_path, write_csv):
    src = write_csv("a.csv", "id,,value\n1,5\n2,\n")
    _, out = run_skill(sk("fix-delimiters"), {}, src, tmp_path)
    assert text_of(out) == b"id,value\n1,5\n2,\n"


def test_fix_delimiters_bom_crlf(tmp_path):
    src = tmp_path / "b.csv"
    src.write_bytes(b"\xef\xbb\xbfid,,value\r\n1,5\r\n")
    _, out = run_skill(sk("fix-delimiters"), {}, src, tmp_path)
    assert text_of(out) == b"\xef\xbb\xbfid,value\r\n1,5\r\n"


def test_fix_delimiters_quotes_and_tab(tmp_path):
    src = tmp_path / "q.csv"
    src.write_bytes(b'"a,,b",,c\n1,2\n')
    _, out = run_skill(sk("fix-delimiters"), {}, src, tmp_path)
    assert text_of(out) == b'"a,,b",c\n1,2\n'
    t = tmp_path / "t.tsv"
    t.write_bytes(b"a\t\tb\n1\t2\n")
    assert text_of(run_skill(sk("fix-delimiters"), {}, t, tmp_path)[1]) == b"a\tb\n1\t2\n"


def test_fix_delimiters_all_warns(tmp_path, write_csv):
    src = write_csv("a.csv", "a,,b\n1,,3\n")
    res, out = run_skill(sk("fix-delimiters"), {"scope": "all"}, src, tmp_path)
    assert text_of(out) == b"a,b\n1,3\n"
    assert any("빈 필드" in w for w in res.warnings)


def test_fix_delimiters_sample(tmp_path, write_csv):
    src = write_csv("a.csv", "a,b\n1,2\n3,4\n5,6\n")
    _, out = run_skill(sk("fix-delimiters"), {}, src, tmp_path, sample_rows=1)
    assert text_of(out) == b"a,b\n1,2\n"


def test_decode_text_cp949_comments_blank_skip(tmp_path):
    src = tmp_path / "k.csv"
    src.write_bytes("이름,값\n가,1\n".encode("cp949"))
    _, out = run_skill(sk("decode-text"), {}, src, tmp_path)
    assert text_of(out).decode("utf-8") == "이름,값\n가,1\n"
    s2 = tmp_path / "c.csv"
    s2.write_bytes(b"# c\n\na,b\n#x\n1,2\n")
    _, o2 = run_skill(sk("decode-text"), {"comment_prefix": "#", "drop_blank": True}, s2, tmp_path)
    assert text_of(o2) == b"a,b\n1,2\n"
    s3 = tmp_path / "s.csv"
    s3.write_bytes(b"junk1\njunk2\na,b\n1,2\n")
    _, o3 = run_skill(sk("decode-text"), {"skip_lines": 2}, s3, tmp_path)
    assert text_of(o3) == b"a,b\n1,2\n"


def test_load_delimited_auto_and_flags(tmp_path, write_csv):
    src = write_csv("t.tsv", "a\tb\n1\t2\n")
    _, out = run_skill(sk("load-delimited"), {}, src, tmp_path)
    assert table_of(out) == (["a", "b"], [(1, 2)])
    assert types_of(out)["a"] == "BIGINT"
    _, o2 = run_skill(sk("load-delimited"), {"header": False}, src, tmp_path)
    assert table_of(o2)[0] == ["column0", "column1"]
    _, o3 = run_skill(sk("load-delimited"), {"infer_types": False}, src, tmp_path)
    assert table_of(o3)[1] == [("1", "2")]


def test_load_delimited_inference_fallback(tmp_path, write_csv):
    body = "v\n" + "\n".join(str(i) for i in range(25000)) + "\n1600KHz\n"
    res, out = run_skill(sk("load-delimited"), {}, write_csv("f.csv", body), tmp_path)
    assert types_of(out)["v"] == "VARCHAR" and table_of(out)[1][-1] == ("1600KHz",)
    assert res.warnings


def test_load_sample_rows_and_empty_and_odd_path(tmp_path, write_csv):
    src = write_csv("it's 한글.csv", "a\n" + "\n".join(str(i) for i in range(50)) + "\n")
    _, out = run_skill(sk("load-delimited"), {}, src, tmp_path, sample_rows=10)
    assert len(table_of(out)[1]) == 10
    with pytest.raises(ValueError, match="빈 파일"):
        run_skill(sk("load-delimited"), {}, write_csv("e.csv", ""), tmp_path)


def test_load_parquet_columns(tmp_path):
    import duckdb
    pq = tmp_path / "x.parquet"
    duckdb.connect().execute(f"COPY (SELECT 1 a, 2 b) TO '{pq}' (FORMAT parquet)")
    _, out = run_skill(sk("load-parquet"), {"columns": ["a"]}, pq, tmp_path)
    assert table_of(out) == (["a"], [(1,)])
    assert table_of(run_skill(sk("load-parquet"), {}, pq, tmp_path)[1])[0] == ["a", "b"]


def test_load_json_ndjson_flatten_explode(tmp_path):
    src = tmp_path / "j.ndjson"
    src.write_text('{"a":{"b":1},"x":[1,2]}\n{"a":{"b":3},"x":[4]}\n')
    _, out = run_skill(sk("load-json"), {}, src, tmp_path)
    cols, rows = table_of(out)
    assert cols == ["a.b", "x"] and [r[0] for r in rows] == [1, 3]
    _, o2 = run_skill(sk("load-json"), {"explode_arrays": True}, src, tmp_path)
    assert sorted(r[1] for r in table_of(o2)[1]) == [1, 2, 4]
    arr = tmp_path / "arr.json"
    arr.write_text(json.dumps([{"k": 1}, {"k": 2}]))
    assert table_of(run_skill(sk("load-json"), {}, arr, tmp_path)[1])[1] == [(1,), (2,)]


def test_load_log_regex(tmp_path):
    src = tmp_path / "l.log"
    src.write_text("t1 INFO hello world\nbad line\nt2 WARN x\n")
    pat = r"(?P<ts>\S+) (?P<lvl>[A-Z]+) (?P<msg>.*)"
    res, out = run_skill(sk("load-log"), {"pattern": pat}, src, tmp_path)
    assert table_of(out) == (["ts", "lvl", "msg"], [("t1", "INFO", "hello world"), ("t2", "WARN", "x")])
    assert any("1" in w for w in res.warnings)
    _, o2 = run_skill(sk("load-log"), {"pattern": pat, "unparsed": "keep"}, src, tmp_path)
    cols, rows = table_of(o2)
    assert cols[-1] == "_unparsed" and rows[1] == (None, None, None, "bad line")
