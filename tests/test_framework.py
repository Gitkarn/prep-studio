import textwrap

import pytest

from prep_studio.engine.safe_expr import ExprError, check_expr
from prep_studio.engine.sqlutil import qi, qs
from prep_studio.engine.timeutil import parse_duration
from prep_studio.skills.registry import Registry


def test_qi_quotes_odd_names():
    assert qi('a"b') == '"a""b"'
    assert qi("my col") == '"my col"'
    assert qs("it's") == "'it''s'"


def test_parse_duration():
    assert parse_duration("100us") == 100_000
    assert parse_duration("1ms") == 1_000_000
    assert parse_duration("5min") == 300_000_000_000
    with pytest.raises(ValueError):
        parse_duration("abc")


@pytest.mark.parametrize("expr,cols", [
    ("(power - 30) / temp", ["power", "temp"]),
    ("round(x, 2)", ["x"]),
    ("x > 3 and y is not null", ["x", "y"]),
    ("case when x > 1 then 1 else 0 end", ["x"]),
    ('"my col" * 2', ["my col"]),
])
def test_check_expr_allows(expr, cols):
    check_expr(expr, cols)


@pytest.mark.parametrize("expr", [
    "(select 1)",
    "read_csv('/etc/passwd')",
    "x; drop table t",
    "zzz + 1",
    "x + (select 1)",
    "",
])
def test_check_expr_rejects(expr):
    with pytest.raises(ExprError):
        check_expr(expr, ["x"])


def test_registry_loads_user_dir_and_isolates_errors(tmp_path):
    (tmp_path / "my_skill.py").write_text(textwrap.dedent("""
        from prep_studio.skills.base import Skill
        class S(Skill):
            id = "my-skill"; name = "x"; category = "c"; kind = "table"; version = 1
        SKILL = S()
    """))
    (tmp_path / "broken.py").write_text("def (:\n")
    reg = Registry([tmp_path])
    assert reg.get("my-skill").name == "x"
    assert "broken.py" in reg.errors
