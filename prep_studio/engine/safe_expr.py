"""사용자 수식 검사: DuckDB가 파싱한 AST만 보고 허용 목록으로 걸러낸다."""
import json

import duckdb


class ExprError(ValueError):
    pass


_CLASSES = {"CONSTANT", "COLUMN_REF", "COMPARISON", "CONJUNCTION", "OPERATOR", "CASE", "BETWEEN", "CAST", "TYPE", "FUNCTION"}
_FUNCS = {
    "+", "-", "*", "/", "%", "//", "**", "^", "||", "~~", "!~~",
    "abs", "round", "floor", "ceil", "ceiling", "ln", "log", "log10", "exp", "sqrt", "power", "pow",
    "coalesce", "nullif", "ifnull", "least", "greatest", "strftime", "lower", "upper", "length",
}
_EMPTY_CLAUSES = ("where_clause", "having", "qualify", "sample")


def check_expr(expr: str, columns: list[str]) -> None:
    if not expr or not expr.strip():
        raise ExprError("수식이 비어 있습니다")
    if ";" in expr or "--" in expr or "/*" in expr:
        raise ExprError("수식에 ';', '--', '/*'는 쓸 수 없습니다")
    con = duckdb.connect()
    try:
        raw = con.execute("SELECT json_serialize_sql(?)", [f"SELECT {expr} FROM t"]).fetchone()[0]
    except duckdb.Error as e:
        raise ExprError(f"수식을 해석할 수 없습니다: {e}") from None
    finally:
        con.close()
    ast = json.loads(raw)
    if ast.get("error"):
        raise ExprError(f"수식을 해석할 수 없습니다: {ast.get('error_message', '')}")
    stmts = ast["statements"]
    node = stmts[0]["node"] if len(stmts) == 1 else None
    if (node is None or node["type"] != "SELECT_NODE" or len(node["select_list"]) != 1
            or node["cte_map"]["map"] or node["group_expressions"] or node["modifiers"]
            or any(node.get(k) for k in _EMPTY_CLAUSES)
            or node["from_table"].get("table_name") != "t"):
        raise ExprError("하나의 수식만 쓸 수 있습니다")
    _walk(node["select_list"][0], set(columns))


def _walk(n, cols: set) -> None:
    if isinstance(n, list):
        for v in n:
            _walk(v, cols)
        return
    if not isinstance(n, dict):
        return
    cls = n.get("class")
    if cls is not None:
        if cls not in _CLASSES:
            raise ExprError(f"허용되지 않는 구문입니다: {cls}")
        if cls == "FUNCTION" and n.get("function_name", "").lower() not in _FUNCS:
            raise ExprError(f"허용되지 않는 함수입니다: {n.get('function_name')}")
        if cls == "COLUMN_REF":
            names = n.get("column_names", [])
            if len(names) != 1 or names[0] not in cols:
                raise ExprError(f"이 데이터에 없는 컬럼입니다: {'.'.join(names)}")
    for v in n.values():
        _walk(v, cols)
