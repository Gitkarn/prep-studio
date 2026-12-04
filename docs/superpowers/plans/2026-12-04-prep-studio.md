# prep-studio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 스킬을 쌓아 raw 파일을 전처리된 tabular data로 바꾸는 로컬 웹 앱(prep-studio)을 만들고 `Gitkarn/prep-studio`(public, MIT)에 push한다.

**Architecture:** FastAPI(127.0.0.1) + DuckDB. 스킬 = 파일 하나(text/load/table 3종), 단계 결과는 Parquet 캐시, 실행은 워커 프로세스. 프론트는 바닐라 JS(ES modules) + SVG 그래프, 빌드 없음.

**Tech Stack:** Python 3.13, fastapi, uvicorn[standard], duckdb≥1.1, python-multipart, pytest (dev), Playwright(node, UI 스모크; 없으면 설치하지 말고 건너뛰고 보고).

**Spec:** `docs/superpowers/specs/2026-12-04-prep-studio-design.md` (이하 "spec"). 실행자는 spec을 같이 읽는다.

## Global Constraints

- 서버는 `127.0.0.1`에만 바인딩. host 옵션을 만들지 않는다.
- CDN·외부 네트워크 호출 금지. 새 런타임 의존성 금지(pandas, numpy, chardet 등). 의존성은 `requirements.txt`(런타임)와 `requirements-dev.txt`(pytest).
- 코드·문서·예제·샘플 데이터에 특정 도메인(CPU 등)의 컬럼명 금지. 일반 이름(`value`, `ts`, `group`, `id`)만 쓴다.
- source 파일은 수정하지 않고 source 폴더에 아무것도 쓰지 않는다. 출력은 `workspace/outputs/<데이터셋>/` 또는 사용자가 고른 폴더. 덮어쓰기 금지(API는 409).
- 전역 키보드 단축키 금지. UI 문구는 한국어.
- 모든 SQL 식별자는 `sqlutil.qi()`로 인용, 문자열 리터럴·경로는 `sqlutil.qs()`로 이스케이프한다.
- 사용자 입력 수식은 `safe_expr`를 통과해야 한다. 파이프라인 JSON에는 코드가 없다(스킬 id + params).
- 자원 공식: 일괄 워커 수 = `min(파일 수, max(1, 코어//4))`, 워커당 `threads = 코어//워커수`, `memory_limit = 총RAM×0.6 ÷ (워커수+1)`. 편집용 슬롯 1개 별도.
- 라이선스 MIT. 각 커밋 메시지는 `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`로 끝낸다.

## Review Focus

spec이 암시하지만 어떤 테스트도 직접 다루지 않는 입력 (가능성 높은 순). 각 줄은 괄호의 task에서 테스트로 고정한다.

1. BOM(`﻿`)과 CRLF가 있는 csv의 헤더 정리: 줄바꿈·BOM을 보존하고 헤더만 고친다. (Task 4)
2. 공백·따옴표·예약어(`order`, `select`)·한글이 든 컬럼명: 모든 SQL에서 인용돼야 한다. (Task 5, 6, 7)
3. 빈 파일·헤더만 있는 파일·필터 후 0행: 실행이 죽지 않고 빈 표를 보여준다. (Task 3, 5, 9)
4. 경로에 작은따옴표·공백·한글이 있는 source: 로드가 된다. (Task 3, 4)
5. 같은 캐시 키를 동시에 쓰거나 배치 출력 이름이 충돌(서로 다른 폴더의 `x.csv` 2개): 캐시는 임시 파일 후 원자적 rename, 출력은 `_2`, `_3` 접미사. (Task 3, 8)

---

## 파일 구조

```
prep-studio/
  requirements.txt  requirements-dev.txt  pytest.ini  LICENSE  README.md  .gitignore
  prep_studio/
    __init__.py  __main__.py (python -m prep_studio [--home DIR] [--port N])  app.py (FastAPI)
    engine/  sqlutil.py  timeutil.py  safe_expr.py  workspace.py  pipeline.py
             runner.py  resources.py  jobs.py  export.py
    skills/  base.py  registry.py  + 스킬당 파일 1개 (모듈명은 id의 `-`→`_`, 모듈에 SKILL 인스턴스)
    static/  index.html  style.css  js/{app,api,panel,graph,cards,form,table,dialogs}.js
  tests/     conftest.py  test_*.py  ui_smoke.js
  examples/  make_sample_data.py  pipelines/*.json
```

---

### Task 1: 저장소 골격

**Files:** Create 위 루트 파일들, `prep_studio/__init__.py`(`__version__ = "0.1.0"`), `tests/conftest.py`.

**Interfaces:** Produces: `conftest.py` 픽스처 `tmp_home(tmp_path) -> Path`(빈 workspace 루트), `write_csv(tmp_path)(name, text, encoding="utf-8") -> Path`.

- [ ] **Step 1:** `git init -b main`, `.gitignore`(`.venv/ __pycache__/ workspace/ .env .omc/ *:Zone.Identifier node_modules/`), MIT `LICENSE`(2026, Gitkarn), `requirements*.txt`, `pytest.ini`(`testpaths = tests`), 빈 README 제목만.
- [ ] **Step 2:** `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt`, `.venv/bin/pytest` → 수집된 테스트 0개로 종료(exit 5 허용).
- [ ] **Step 3: Commit** — 설계 문서·이 계획 파일 포함 `chore: scaffold repo with design spec and plan`.

---

### Task 2: 스킬 프레임워크와 안전한 수식

**Files:** Create `engine/{sqlutil,timeutil,safe_expr}.py`, `skills/{base,registry}.py`; Test `tests/test_framework.py`.

**Interfaces — Produces:**
```python
# engine/sqlutil.py
def qi(name: str) -> str            # "x y" -> '"x y"', 내부 " 는 ""
def qs(value: str) -> str           # 'it''s'
IN = "__IN__"                       # table 스킬 sql()이 입력 관계로 쓰는 토큰
# engine/timeutil.py
def parse_duration(s: str) -> int   # "100us" -> 100_000 (ns). 단위 ns us ms s min h. 잘못되면 ValueError
UNIT_NS = {"ns":1,"us":1_000,"ms":1_000_000,"s":1_000_000_000}
# engine/safe_expr.py
class ExprError(ValueError): ...
def check_expr(expr: str, columns: list[str]) -> None   # 허용 안 되면 ExprError(한국어 사유)
# skills/base.py
Schema = list[tuple[str, str]]      # (컬럼명, DuckDB 타입)
@dataclass class Param: name; type; label=""; default=None; help=""; options=None; required=False; item=None; visible_if=None
  # type ∈ str,int,float,bool,enum,column,columns,regex,expr,path,list  (list는 item: list[Param]의 객체 목록)
@dataclass class SkillResult: warnings: list[str] = []; stats: dict = {}
@dataclass class RunCtx: in_path: Path; out_path: Path; sample_rows: int | None; con: duckdb.DuckDBPyConnection; tmp_dir: Path
class Skill:  # id name category kind("text"|"load"|"table") version description params: list[Param]
    def validate(self, params: dict, schema: Schema | None) -> list[str]   # 기본: required 파라미터 누락 + column/columns 존재 검사
    def sql(self, params: dict, schema: Schema) -> str                     # table: SELECT, 입력은 IN 토큰
    def run(self, params: dict, ctx: RunCtx) -> SkillResult                # text/load
    def report(self, params: dict, con, in_path: Path, out_path: Path) -> SkillResult  # table 후처리(기본: 빈 결과)
    def describe(self) -> dict                                             # id,name,category,kind,version,description,params(직렬화)
# skills/registry.py
class Registry: def __init__(self, dirs: list[Path]); def reload(self) -> None; def get(self, id) -> Skill; def all(self) -> list[Skill]
```
`Registry`는 각 dir의 `*.py`(`_`로 시작·`base`·`registry` 제외)를 import해 `SKILL` 속성을 모은다. 로드 실패한 파일은 `registry.errors: dict[str,str]`에 기록하고 나머지는 계속 로드.

- [ ] **Step 1: 실패하는 테스트**
  - `test_qi_quotes_odd_names`: `qi('a"b')=='"a""b"'`, `qs("it's")=="'it''s'"`.
  - `test_parse_duration`: `"100us"==100_000`, `"1ms"==1_000_000`, `"5min"==300_000_000_000`, `"abc"` → ValueError.
  - `test_check_expr_allows`: `(power - 30) / temp`(컬럼 `power`, `temp`), `round(x, 2)`, `x > 3 and y is not null`.
  - `test_check_expr_rejects`: `(select 1)`, `read_csv('/etc/passwd')`, `x; drop table t`, 목록 밖 컬럼 `zzz`, `x + (select 1)` 모두 ExprError.
  - `test_registry_loads_user_dir_and_isolates_errors`: tmp dir에 정상 스킬 파일 1개 + 문법 오류 파일 1개 → `get("my-skill")` 가능, `errors`에 오류 파일명 존재.
- [ ] **Step 2:** `.venv/bin/pytest tests/test_framework.py -v` → FAIL(모듈 없음).
- [ ] **Step 3:** 위 시그니처대로 구현. `check_expr`는 DuckDB `json_serialize_sql('SELECT <expr> FROM t')`의 AST를 순회한다(spike 확인: 연산자도 `FUNCTION` 클래스로 나오고 `(select 1)`은 `SUBQUERY`, 함수명은 `function_name`). 허용: CONSTANT, COLUMN_REF(이름이 `columns`에 있을 때만), 연산자/비교/논리/CASE/BETWEEN/CAST, 허용 함수(`+ - * / % // ** ^ || abs round floor ceil ln log log10 exp sqrt power pow coalesce nullif ifnull least greatest strftime lower upper length`). 그 외 클래스·함수·다중 구문·파싱 오류는 거부. 허용할 AST 클래스명은 실제 출력을 찍어 확인해서 정한다.
- [ ] **Step 4:** 같은 명령 → PASS. **Step 5: Commit** `feat: skill framework, registry, safe expression checker`.

---

### Task 3: 워크스페이스, 파이프라인, 러너(캐시·샘플)

**Files:** Create `engine/{workspace,pipeline,runner,resources}.py`; Test `tests/test_engine.py`, `tests/test_resources.py`.

**Interfaces — Produces:**
```python
# engine/workspace.py
@dataclass class Settings: sample_rows: int = 100_000; preview_rows: int = 50; max_workers: int | None = None; memory_limit: str | None = None
class Workspace:
    def __init__(self, root: Path)           # datasets/ cache/ outputs/ jobs/ skills/ tmp/ 생성
    settings: Settings  (settings.json 읽기/쓰기: load_settings()/save_settings())
    def create_dataset(self, source_path: Path, name: str | None = None) -> dict   # {id,name,source_path,created_at}
    def list_datasets(self) -> list[dict]; def get_dataset(self, id) -> dict; def delete_dataset(self, id) -> None
    def save_pipeline(self, id, pipeline: "Pipeline") -> None; def load_pipeline(self, id) -> "Pipeline"
    def relink(self, id, new_source: Path) -> dict
    def is_linked(self, id) -> bool
# engine/pipeline.py
@dataclass class Step: id: str; skill: str; params: dict; enabled: bool = True
@dataclass class Pipeline: version: int = 1; steps: list[Step] = []   # to_json()/from_json()
DEFAULT_LOAD = {".csv":"load-delimited",".tsv":"load-delimited",".txt":"load-delimited",".parquet":"load-parquet",".pq":"load-parquet",".json":"load-json",".ndjson":"load-json",".log":"load-log"}
def check_order(p: Pipeline, reg: Registry) -> list[str]     # text* → load(≤1) → table*. 위반 사유 목록
def with_default_load(p: Pipeline, source: Path, reg: Registry) -> Pipeline   # load 스킬 없으면 확장자별 기본 load 삽입(id "load-auto")
# engine/resources.py
@dataclass class DuckConfig: threads: int; memory_limit: str; temp_dir: str
def compute_resources(cores: int, ram_bytes: int, n_files: int) -> tuple[int, DuckConfig]   # (워커 수, 워커당 설정)
def connect(cfg: DuckConfig) -> duckdb.DuckDBPyConnection
# engine/runner.py
@dataclass class StepOutcome: step_id: str; status: str  # ok|error|blocked|disabled
    cache_key: str | None; out_path: Path | None; rows: int | None; columns: list[tuple[str,str]]; warnings: list[str]; stats: dict; error: str | None; seconds: float; cached: bool
def source_key(path: Path) -> str                              # sha256(경로,크기,mtime_ns)
def step_key(parent: str, skill_id: str, version: int, params: dict, mode: str, sample_rows: int | None) -> str
def run_pipeline(ws: Workspace, reg: Registry, dataset_id: str, mode: str, cfg: DuckConfig, *, on_step=None, sample_rows: int | None = None) -> list[StepOutcome]
    # mode "sample"(앞 sample_rows행, 기본 ws.settings.sample_rows) | "full"
def preview(path: Path, offset: int, limit: int, col_offset: int = 0, col_limit: int = 200) -> dict   # {columns:[{name,type}], rows:[[...]], total_rows, total_columns}
```
러너 규칙: text 스킬은 `out_path`가 텍스트, load 스킬은 Parquet, table 스킬은 `COPY (SELECT * FROM (<sql with IN→read_parquet(path)>)) TO tmp (FORMAT parquet)` 후 `os.replace`로 `cache/<key>.parquet`. 캐시 hit이면 건너뛰고 `cached=True`. 비활성 step은 입력 경로·키를 그대로 통과(`status="disabled"`). 오류 step 뒤는 `blocked`. 샘플 모드의 N행은 text 단계(첫 스킬)나 load 단계에서 적용한다. 출력 스키마는 실행 전 `DESCRIBE`로 구해 `validate`의 `schema`로 넘긴다.

- [ ] **Step 1: 실패하는 테스트** (테스트 안에서 가짜 table 스킬 `SKILL`을 가진 tmp 스킬 폴더를 쓴다; 실제 스킬은 이후 task)
  - `test_cache_reuse_and_partial_rerun`: 3단계 실행 2회째 모두 `cached=True`; 3번째 step의 params만 바꾸면 1·2는 `cached=True`, 3은 `False`.
  - `test_error_blocks_downstream`: 2번째가 없는 컬럼 참조 → `status=="error"`, 3번째 `"blocked"`, `error`에 컬럼명 포함.
  - `test_disabled_step_passthrough`: 비활성 step의 `out_path`가 직전과 같다.
  - `test_sample_vs_full`: 1000행 csv, `sample_rows=100` → 샘플 `rows==100`, full `rows==1000`.
  - `test_source_key_changes_with_mtime`.
  - `test_header_only_and_empty_file`: 헤더만 있는 csv → 모든 단계 ok, `rows==0`; 0바이트 파일 → 첫 단계 error이고 예외로 죽지 않음 (Review Focus 3).
  - `test_odd_source_path`: 파일명 `it's 한글 data.csv` → 로드 성공 (Review Focus 4).
  - `test_atomic_cache_write`: 같은 키를 두 스레드가 동시에 만들어도 최종 파일이 유효한 Parquet (Review Focus 5).
  - `test_check_order_and_default_load`: table 뒤에 text → 사유 반환; load 없는 파이프라인에 `.csv`면 `load-delimited`가 맨 앞 load로 삽입.
  - `test_compute_resources`: `(20, 15*2**30, 10)` → 워커 5, threads 4, memory ≈ 1.5GiB; `n_files=2` → 워커 2, threads 10; `n_files=0`은 워커 1.
  - `test_preview_columns_capped`: 3000컬럼 Parquet, `col_limit=200` → `columns` 200개, `total_columns==3000`.
- [ ] **Step 2:** `.venv/bin/pytest tests/test_engine.py tests/test_resources.py -v` → FAIL.
- [ ] **Step 3:** 구현. DuckDB 연결은 `threads`, `memory_limit`, `temp_directory`(workspace/tmp)를 설정. 데이터셋 id는 `uuid4().hex[:8]`. 캐시 키는 canonical JSON(`sort_keys=True`)의 sha256.
- [ ] **Step 4:** 같은 명령 → PASS. **Step 5: Commit** `feat: workspace, pipeline model, cached runner`.

---

### Task 4: 파싱 스킬 (text/load) 6개

**Files:** Create `skills/{fix_delimiters,decode_text,load_delimited,load_parquet,load_json,load_log}.py`; Test `tests/test_skills_parse.py`. 공통 테스트 도우미는 `tests/skilltest.py`(`run_skill(skill, params, in_path, tmp) -> SkillResult`, `table_of(parquet) -> list[tuple]`).

**Interfaces — Consumes:** Task 2 `Skill/Param/RunCtx/SkillResult`. **Produces:** 아래 id와 params (params 이름은 spec §6을 이 이름으로 고정).

| id | kind | params(기본값) |
|---|---|---|
| `fix-delimiters` | text | `scope` enum header\|all (header), `delimiter` (auto), `collapse` bool (true) |
| `decode-text` | text | `encoding` (auto), `skip_lines` int (0), `comment_prefix` str (""), `drop_blank` bool (false) |
| `load-delimited` | load | `delimiter` (auto), `header` bool (true), `infer_types` bool (true) |
| `load-parquet` | load | `columns` columns ([] = 전체) |
| `load-json` | load | `flatten_depth` int (3), `explode_arrays` bool (false) |
| `load-log` | load | `pattern` regex(필수, named group), `unparsed` enum skip\|keep (skip), `timestamp_format` str ("") |

- [ ] **Step 1: 실패하는 테스트**
  - `test_fix_delimiters_header_only`: 입력 `id,,value\n1,5\n2,\n` → 출력 `id,value\n1,5\n2,\n`(데이터 행 불변).
  - `test_fix_delimiters_bom_crlf`: `﻿id,,value\r\n1,5\r\n` → BOM·CRLF 보존, 헤더만 `id,value` (Review Focus 1).
  - `test_fix_delimiters_all_warns`: `scope="all"`이면 `warnings`에 "빈 필드" 언급.
  - `test_decode_text_cp949`: cp949로 인코딩한 한글 헤더 → `encoding="auto"`로 디코딩되어 utf-8 출력. 주석 접두사 `#` 행과 빈 행 제거, `skip_lines=2` 동작.
  - `test_load_delimited_auto_and_flags`: tsv 자동 감지, `header=False`면 컬럼명이 `column0..`, `infer_types=False`면 모두 VARCHAR.
  - `test_load_sample_rows`: `ctx.sample_rows=10`이면 출력 10행.
  - `test_load_parquet_columns`: `columns=["a"]`만 출력.
  - `test_load_json_ndjson_flatten`: `{"a":{"b":1}}` 줄들 → 컬럼 `a.b`(깊이 내 펼침), 배열 `explode_arrays`.
  - `test_load_log_regex`: 패턴 `(?P<ts>\S+) (?P<lvl>\w+) (?P<msg>.*)`로 3컬럼; 불일치 행은 `skip`이면 제외 + 경고에 개수, `keep`이면 `_unparsed` 컬럼에 원문 보존.
  - `test_load_odd_path`: 경로에 `'`·공백·한글 (Review Focus 4).
- [ ] **Step 2:** `.venv/bin/pytest tests/test_skills_parse.py -v` → FAIL.
- [ ] **Step 3:** 구현. `fix-delimiters`는 바이트 단위로 첫 줄만 정규식 치환하고 나머지는 청크 복사(수 GB 대응). `delimiter="auto"`는 첫 줄에서 `, \t ; |` 중 최다 출현. `decode-text` auto는 utf-8→utf-8-sig→cp949→latin-1 순으로 첫 1MB를 시험. `load-log`는 DuckDB로 한 줄=한 값으로 읽고(`read_csv(..., columns={'line':'VARCHAR'}, delim='\x01', quote='', escape='', header=false)`), 그룹명은 Python `re.compile(pattern).groupindex`에서 얻어 `regexp_extract(line, pattern, [names])`로 분리. 샘플 모드는 `ctx.sample_rows`를 `LIMIT`/줄 수로 적용.
- [ ] **Step 4:** PASS. **Step 5: Commit** `feat: parsing skills (text/load)`.

---

### Task 5: 정리 스킬 8개

**Files:** Create `skills/{extract_number,cast_types,handle_missing,drop_duplicates,outliers,filter_rows,columns,replace_values}.py`; Test `tests/test_skills_clean.py`. (모두 kind=table, category="정리")

**Interfaces — Consumes:** Task 2 + `engine/safe_expr.check_expr`. **Produces (params):**

| id | params |
|---|---|
| `extract-number` | `columns`, `unit_mode` strip\|convert (strip), `unit_factors` list[{unit,factor}], `out_type` auto\|int\|float (auto), `unit_column` str (""=보존 안 함), `keep_raw` bool (false), `on_fail` null\|error (null) |
| `cast-types` | `casts` list[{column,type,format}], `on_fail` null\|error |
| `handle-missing` | `columns`, `method` drop\|const\|ffill\|bfill\|linear\|mean\|median, `value`, `order_by`, `partition_by` |
| `drop-duplicates` | `subset` columns, `keep` first\|last |
| `outliers` | `columns`, `method` iqr\|zscore\|range, `threshold` float (1.5/3), `lower`, `upper`, `action` null\|clip\|drop |
| `filter-rows` | `mode` conditions\|expr, `conditions` list[{column,op,value}], `combine` and\|or, `expr` |
| `columns` | `select`, `drop`, `rename` list[{from,to}], `order` |
| `replace-values` | `columns`, `mapping` list[{from,to}], `regex` bool |

(`extract-number`의 spec "원본 유지"는 `keep_raw`=`<col>_raw` 컬럼 보존으로 구현한다. 단위가 `unit_factors`에 없으면 convert 모드에서 실패로 센다.)

- [ ] **Step 1: 실패하는 테스트**
  - `test_extract_number_strip`: `['1600KHz','2.5 MHz','abc','','-3e2Hz']` → `[1600, 2.5, None, None, -300.0]`, 실패 1건(빈 문자열은 실패 아님), `warnings`에 "1" 포함, `out_type="int"`일 때 1600은 정수 타입.
  - `test_extract_number_convert`: `unit_factors=[{unit:"KHz",factor:1000},{unit:"MHz",factor:1e6}]` → `[1600000, 2500000, None, None, None]`(`Hz`는 매핑 없음 → 실패 2건); `on_fail="error"`면 실행 오류.
  - `test_extract_number_unit_column_keep_raw`: `unit_column="u"` → `['KHz','MHz',...]`, `keep_raw` → `value_raw` 존재.
  - `test_cast_types_fail_report`, `test_handle_missing_methods`(각 method 기대값), `test_handle_missing_partition_no_bleed`(그룹 경계를 넘어 ffill 안 됨), `test_drop_duplicates_keep`, `test_outliers_iqr_clip_null_drop`, `test_filter_rows_conditions_and_expr`, `test_filter_rows_expr_rejects_subquery`, `test_filter_zero_rows_ok`(Review Focus 3), `test_columns_select_rename_order`, `test_replace_values_exact_and_regex`.
  - `test_odd_identifiers`: 컬럼 `order`, `my col`, `"q"`, `한글`에 대해 `columns`(rename)·`extract-number`·`filter-rows`가 모두 동작 (Review Focus 2).
  - `test_validate_missing_column`: 없는 컬럼 지정 시 `validate`가 컬럼명 포함 메시지 반환; `columns.rename` 결과 중복 이름이면 거부.
- [ ] **Step 2:** `.venv/bin/pytest tests/test_skills_clean.py -v` → FAIL.
- [ ] **Step 3:** 구현. 헬퍼는 `tests/skilltest.py`에 `apply_table(skill, params, rows, schema) -> list[tuple]`(입력을 임시 Parquet으로 쓰고 `sql()`→COPY→읽기). `extract-number` 정규식: `^\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([A-Za-z%°µ/]*)\s*$`(spike 검증), 변환 실패 건수는 `report()`에서 `원본 NOT NULL AND 결과 IS NULL`로 센다. 이동·앞값류는 `partition_by`+`order_by`(없으면 `row_number()` 행 순서).
- [ ] **Step 4:** PASS. **Step 5: Commit** `feat: cleaning skills`.

---

### Task 6: 변환·시간/집계 스킬 6개

**Files:** Create `skills/{normalize,derive_column,diff_roll,group_aggregate,resample,sort}.py`; Test `tests/test_skills_transform.py`.

**Consumes:** Task 2, `timeutil`. **Produces (params):**

| id | params |
|---|---|
| `normalize` | `columns`, `method` shift_zero_first\|shift_zero_min\|minmax\|zscore\|robust (minmax), `suffix` (""=덮어쓰기), `feature_min` (0), `feature_max` (1), `partition_by`, `order_by` |
| `derive-column` | `name`, `expr` |
| `diff-roll` | `columns`, `op` diff\|pct_change\|shift\|cumsum\|roll_mean\|roll_std\|roll_sum, `periods` int (1), `window` int (3), `order_by`, `partition_by`, `suffix` |
| `group-aggregate` | `keys` columns, `time_column`, `time_unit` timestamp\|s\|ms\|us\|ns, `interval`, `aggs` list[{column,func,as}] (func avg\|sum\|min\|max\|count\|first\|last\|median\|std) |
| `resample` | `time_column`, `time_unit`, `target_step` ("100us"), `source_step` ("auto"=간격 중앙값), `fills` list[{column,mode}] (spread_even\|repeat\|linear), `default_fill` (repeat), `down_agg` avg\|sum\|last, `partition_by` |
| `sort` | `by` list[{column,desc}] |

`normalize`는 사용한 통계(min/max/mean/std 등)를 `SkillResult.stats["fitted"]`에 기록한다(ML 확장 자리). `resample` 업샘플 규칙(spike 검증): 원본 행마다 `k = source_step/target_step`개로 `range(k)`를 펼치고, `spread_even`은 `CAST(v AS DOUBLE)/k`(항상 DOUBLE, 합 보존), `repeat`은 값 유지, `linear`는 `v + (LEAD(v)-v)*i/k`(`partition_by` 안에서만 LEAD, 마지막 행은 v). 시간 컬럼은 내부적으로 정수 ns로 환산해 계산하고 입력과 같은 타입·단위로 되돌린다. `source_step`과 다른 간격의 행이 있으면 경고에 개수를 보고한다. `k`가 정수가 아니면 검증 오류. 다운샘플은 `floor(ns/target)` 버킷으로 집계.

- [ ] **Step 1: 실패하는 테스트**
  - `test_normalize_methods`: `[10,20,40]` → shift_zero_first `[0,10,30]`, shift_zero_min 동일, minmax `[0,1/3,1]`(±1e-9), zscore 평균 0, `feature_min=-1, feature_max=1` 지원; `partition_by`면 그룹마다 첫 값 기준; `stats["fitted"]`에 min/max.
  - `test_derive_column_expr`와 `test_derive_rejects_unsafe`.
  - `test_diff_roll_ops_with_partition`(각 op 기대값, 그룹 경계 비침범).
  - `test_group_aggregate_time_bucket`: ts(ms) `[0,50,100,150,260]`, `interval="100ms"`, avg → 버킷 `[0,100,200]`; 키+버킷 조합; count·first·last.
  - `test_group_aggregate_odd_identifiers`(Review Focus 2).
  - `test_resample_spread_even`: ms 단위 ts `[0,1,2]`, cnt `[10,20,30]`, `target_step="100us"`, `source_step="1ms"` → 30행, 각 행 cnt `1.0/2.0/3.0`, `sum(cnt)==60`, 타입 DOUBLE, 시간은 ms 단위 `0,0.1,…`.
  - `test_resample_repeat_and_linear`: lvl `[5,7]` → repeat 10개 `5`, linear `5.0,5.2,…,5.8`; `partition_by=["g"]`일 때 그룹 마지막 행이 다음 그룹 값으로 보간되지 않음.
  - `test_resample_default_fill_warning`: 미지정 숫자 컬럼이 `repeat` 처리되면 경고. `test_resample_irregular_gap_warning`. `test_resample_down_avg_sum_last`.
  - `test_resample_k_not_integer_invalid`. `test_sort_multi`.
- [ ] **Step 2:** `.venv/bin/pytest tests/test_skills_transform.py -v` → FAIL.
- [ ] **Step 3:** 구현(위 규칙). **Step 4:** PASS. **Step 5: Commit** `feat: transform, aggregate, resample skills`.

---

### Task 7: 구조 스킬 3개

**Files:** Create `skills/{append_files,join,pivot_melt}.py`; Test `tests/test_skills_structure.py`. (kind=table, category="구조")

**Produces (params):** `append-files`: `paths` list[path](와일드카드), `union_by_name` bool(true). `join`: `right_path` path, `left_on` columns, `right_on` columns, `how` inner\|left\|asof, `tolerance` str, `suffix` ("_r"). `pivot-melt`: `mode` melt\|pivot, melt: `id_columns`, `value_columns`, `var_name`("variable"), `value_name`("value"); pivot: `index`, `names_from`, `values_from`, `agg`(first).

오른쪽 파일은 확장자별 기본 reader(csv/parquet/json)로 읽고, 경로는 `qs()`로 이스케이프한다.

- [ ] **Step 1: 실패하는 테스트**
  - `test_append_files_union_by_name`: 컬럼이 다른 2개 파일 → 없는 컬럼은 NULL, 행 수 합; 와일드카드 `part_*.csv`.
  - `test_join_inner_left`, `test_join_asof_tolerance`, `test_join_suffix_on_collision`, `test_join_odd_identifiers_and_path`(Review Focus 2, 4).
  - `test_melt_then_pivot_roundtrip`: wide→long→wide로 원래 값 복원.
  - `test_validate_missing_right_file`: 없는 `right_path`는 `validate` 오류.
- [ ] **Step 2:** `.venv/bin/pytest tests/test_skills_structure.py -v` → FAIL. **Step 3:** 구현. **Step 4:** PASS. **Step 5: Commit** `feat: structure skills`.

---

### Task 8: 작업(job)·일괄 적용·내보내기

**Files:** Create `engine/{jobs,export}.py`; Test `tests/test_jobs.py`, `tests/test_export.py`.

**Consumes:** Task 3 `run_pipeline`, `compute_resources`. **Produces:**
```python
# engine/jobs.py   (job 상태는 workspace/jobs/<id>.json, 임시 파일 후 os.replace로 갱신)
class JobManager:
    def __init__(self, ws: Workspace, reg: Registry, cores: int | None = None, ram_bytes: int | None = None)
    def submit_run(self, dataset_id: str, mode: str = "sample") -> str                 # job id
    def preflight(self, source_dataset_id: str, targets: list[str]) -> list[dict]      # [{path, ok, error, step_id}]  (sample_rows=1000)
    def submit_batch(self, source_dataset_id: str, targets: list[str], action: str) -> str  # action "copy" | "copy_run"
    def get(self, job_id: str) -> dict          # {id,kind,status,dataset_id,steps:[{id,status,rows,seconds}],children:[ids],error,outputs:[paths]}
    def list(self) -> list[dict]; def cancel(self, job_id: str) -> None; def shutdown(self) -> None
# status ∈ queued|running|done|error|cancelled
# engine/export.py
def export_step(ws, dataset_id: str, step_id: str, fmt: str, dir: Path | None, name: str | None, overwrite: bool = False) -> dict
    # {data_path, meta_path}; 이미 있으면 FileExistsError(overwrite=False). 기본 dir = ws.outputs/<데이터셋 이름>/, 이름 <source stem>.prep.<parquet|csv>
def unique_path(path: Path) -> Path   # x.prep.parquet 있으면 x.prep_2.parquet, _3 …
```
작업은 `multiprocessing.get_context("spawn").Process`로 실행(취소 = `terminate()`), 동시 실행 수는 일괄 워커 수 + 편집용 1. 워커는 단계가 끝날 때마다 job JSON을 갱신한다. `copy`는 대상마다 새 데이터셋(파이프라인 복사)만 만들고 실행하지 않는다. `copy_run`은 복사 후 `full` 실행하고 마지막 ok 단계를 `unique_path`로 workspace 출력에 쓴다. 한 파일의 실패는 다른 파일에 영향이 없다. `.prep.json`에는 파이프라인, source 경로·크기·mtime, 스킬 버전, 단계별 행·열 수·경고, 실행 시각을 담는다.

- [ ] **Step 1: 실패하는 테스트**
  - `test_run_job_completes_and_reports_steps`.
  - `test_cancel_running_job`: 느린 가짜 스킬 + `cancel` → `cancelled`, 프로세스 종료.
  - `test_batch_one_bad_file_others_finish`: 3개 파일 중 하나는 필요한 컬럼이 없음 → 부모 `done`(또는 일부 오류 표시), 자식 2개 `done`, 1개 `error`이며 `error`에 컬럼명.
  - `test_preflight_reports_schema_mismatch`.
  - `test_batch_copy_only_creates_datasets_no_outputs`.
  - `test_batch_output_name_collision`: `a/x.csv`, `b/x.csv` → `x.prep.parquet`, `x.prep_2.parquet` (Review Focus 5).
  - `test_export_refuses_overwrite_and_never_writes_source_dir`: 두 번째 호출 FileExistsError; source 폴더 파일 목록이 실행 전후 동일.
  - `test_export_meta_contents`: `.prep.json`에 `pipeline`, `source.size`, 단계별 `rows`.
- [ ] **Step 2:** `.venv/bin/pytest tests/test_jobs.py tests/test_export.py -v` → FAIL. **Step 3:** 구현. **Step 4:** PASS. **Step 5: Commit** `feat: job manager, batch apply, export`.

---

### Task 9: FastAPI 앱

**Files:** Create `prep_studio/app.py`, `prep_studio/__main__.py`; Test `tests/test_api.py`.

**Consumes:** Task 3, 8. **Produces:** `create_app(home: Path | None = None) -> FastAPI` (`PREP_STUDIO_HOME` 환경변수 또는 `./workspace`), 정적 파일은 `/`에서 서빙. 라우트(JSON):

```
GET  /api/skills                          → [Skill.describe()] + errors
POST /api/skills/reload
GET  /api/datasets                        POST /api/datasets {path, name?}      POST /api/datasets/upload (multipart)
DELETE /api/datasets/{id}                 POST /api/datasets/{id}/relink {path}
GET  /api/datasets/{id}                   → {dataset, linked, pipeline, outcomes}   (outcomes = 마지막 실행 결과)
PUT  /api/datasets/{id}/pipeline          (순서 검증 실패 시 422 + 사유)   ← 가져오기
GET  /api/datasets/{id}/pipeline          ← 내보내기
POST /api/datasets/{id}/run {mode}        → {job_id}
GET  /api/datasets/{id}/steps/{step_id}/preview?offset&limit&col_offset&col_limit
POST /api/datasets/{id}/export {step_id, format, dir?, name?, overwrite?}   (이미 있으면 409)
POST /api/batch/preflight {source_dataset_id, targets}     POST /api/batch {source_dataset_id, targets, action}
GET  /api/jobs    GET /api/jobs/{id}    POST /api/jobs/{id}/cancel
GET  /api/browse?path=                    → {path, parent, entries:[{name,is_dir,size}]}   (127.0.0.1 전용)
GET  /api/settings   PUT /api/settings    GET /api/cache   DELETE /api/cache?dataset_id=
```
`targets`의 와일드카드는 서버가 펼친다. 업로드 파일은 `workspace/uploads/`에 저장한다.

- [ ] **Step 1: 실패하는 테스트** (`fastapi.testclient.TestClient`, 실제 스킬 사용)
  - `test_skills_lists_all_23_ids`: spec §6 표의 23개 id가 모두 존재.
  - `test_full_flow`: csv 연결 → pipeline PUT(`fix-delimiters`, `extract-number`, `normalize`) → run(sample) → job 폴링 `done` → preview 행·타입 확인 → export → 데이터·meta 파일 존재, source 폴더 불변.
  - `test_pipeline_put_rejects_bad_order_422`, `test_export_409_on_existing`.
  - `test_preview_empty_dataset`: 헤더만 있는 csv의 preview는 `rows==[]`, `total_rows==0` (Review Focus 3).
  - `test_browse_lists_dir`, `test_relink_after_source_moved`, `test_batch_endpoint_preflight_and_run`.
  - `test_bind_is_loopback_only`: `__main__`이 만든 uvicorn 설정의 host가 `127.0.0.1`.
- [ ] **Step 2:** `.venv/bin/pytest tests/test_api.py -v` → FAIL. **Step 3:** 구현(ts-studio-pro의 browse·upload 로직은 복사해 고쳐 써도 됨, 도메인 이름 제거, import 의존 금지). **Step 4:** PASS. **Step 5: Commit** `feat: FastAPI app`.

---

### Task 10: 프론트엔드 핵심 (패널·그래프·카드)

**Files:** Create `static/index.html`, `style.css`, `js/{app,api,panel,graph,cards,form,table}.js`; Test `tests/ui_smoke.js`(Task 11에서 확장).

**DOM 계약 (테스트가 이 선택자를 쓴다):** `#skill-panel .skill-item[data-skill-id]`(검색 `#skill-search`, 카테고리 `details.skill-cat`), `#dataset-tabs .tab[data-dataset-id]`, `#graph svg .node[data-step-id]`(상태 클래스 `ok|running|error|stale|blocked|disabled`, 간선 라벨 `.edge-label`), `#cards .card[data-step-id]`(`.card-title`, `.param-form`, `.summary`, `.preview table`, `.warnings`), 상단바 `#btn-add-file #btn-mode #btn-run #btn-batch #btn-export #btn-jobs #btn-theme #btn-pipeline-import #btn-pipeline-export`.

동작: 스킬 클릭 → 선택된 단계 뒤(없으면 맨 끝)에 추가, 드래그 → 놓은 위치에 삽입. 파라미터 폼은 `Param` 선언에서 자동 생성(타입별 위젯, `columns`는 직전 단계 출력 스키마로 채운 체크 목록, `list`는 행 추가/삭제, `visible_if` 반영). 파라미터를 바꾸면 500ms 디바운스 후 `PUT pipeline` → `run(sample)`. 그래프 노드 클릭 ↔ 카드 스크롤 연동(`IntersectionObserver`로 보이는 카드의 노드 강조). 카드: 활성 토글, ⋮ 메뉴(위/아래/복제/삭제), 접기, 미리보기 표(기본 50행·더 보기, 컬럼 검색, 바뀐 컬럼 강조). 오류/경고는 카드 안에 사유와 함께 표시. 테마 밝음/어두움(localStorage). 전역 keydown 핸들러를 만들지 않는다.

- [ ] **Step 1: 실패하는 테스트** `tests/ui_smoke.js`(Playwright, 서버를 `python -m prep_studio --home <tmp> --port 8765`로 띄움): 합성 csv(헤더 `,,` 포함, `1600KHz` 형태 값 포함)를 API로 연결 → 페이지 로드 후
  - `.skill-item`이 23개, 검색 `normalize`로 1개로 줄어듦.
  - `fix-delimiters` 클릭 → `.card`가 raw·로드·1개 추가되고 `.node` 수가 같음.
  - `extract-number` 추가 후 컬럼 선택 → 카드의 `.preview table`에 숫자 값, 노드가 `ok`.
  - 없는 컬럼이 되도록 단계를 바꾸면 해당 노드 `error`, 다음 노드 `blocked`, 카드에 사유 텍스트.
  - 노드 클릭 시 해당 카드가 뷰포트 안으로 스크롤.
  - 페이지 전체에 `keydown` 리스너 0개(`getEventListeners` 대신 소스 grep: `rg "addEventListener\(.keydown" static/js`에서 입력 요소 외 사용 없음).
  - 스크린샷 `/tmp/prep-studio-ui.png`를 `deviceScaleFactor: 1`로 저장.
- [ ] **Step 2:** Playwright가 없으면 설치하지 말고 이 스모크는 건너뛴다고 보고. 있으면 `node tests/ui_smoke.js` → FAIL(페이지 없음).
- [ ] **Step 3:** 구현. 그래프는 SVG로 직접 그린다(노드 = 둥근 사각형, 간선 위 `행×열`, 가로 스크롤, 상태색 + 아이콘/텍스트로도 상태 구분해 색에만 의존하지 않게). 모듈은 ES module, 의존성 없음.
- [ ] **Step 4:** `node tests/ui_smoke.js` → PASS, 스크린샷을 직접 열어 3영역 레이아웃을 확인. **Step 5: Commit** `feat: web UI core (skill panel, graph, step cards)`.

---

### Task 11: 프론트엔드 — 데이터셋·일괄 적용·작업·내보내기

**Files:** Create `static/js/dialogs.js`; Modify `app.js`, `index.html`, `style.css`; Modify `tests/ui_smoke.js`.

**동작:** 파일 추가 대화상자(경로 직접 입력, 폴더 탐색 `/api/browse`, 끌어다 놓기 업로드, 최근 파일), 데이터셋 탭(전환·이름 변경·삭제·연결 끊김 표시와 다시 연결), 샘플/전체 모드 전환 버튼과 "샘플 N행" 배지, **일괄 적용 대화상자**(대상 파일 여러 개·와일드카드 → 사전 검사 결과 표 → "복사만"/"복사 후 실행"), **작업 서랍**(폴링 1초, 파일별 진행률·성공/실패·사유, 취소), 내보내기 대화상자(단계 선택, parquet/csv, 폴더·이름, 덮어쓰기 확인), 파이프라인 가져오기/내보내기(JSON 파일), 캐시 크기 표시와 삭제.

- [ ] **Step 1: 실패하는 테스트** `ui_smoke.js` 확장: 파일 3개(하나는 컬럼 누락)를 `일괄 적용`→사전 검사 표에 1개 실패 표시→"복사 후 실행" → 작업 서랍에 2 done·1 error와 사유 → `#dataset-tabs`에 탭 3개(복사만 선택 시 실행 없음) → 내보내기 후 같은 이름으로 다시 내보내면 덮어쓰기 확인창 → 파이프라인 JSON 내보내기 파일이 내려받아지고 다시 가져오면 단계 수 동일.
- [ ] **Step 2:** `node tests/ui_smoke.js` → 새 단언 FAIL. **Step 3:** 구현. **Step 4:** PASS + 스크린샷 확인. **Step 5: Commit** `feat: datasets, batch apply, jobs drawer, export UI`.

---

### Task 12: 예제·README·최종 검증·GitHub push

**Files:** Create `examples/make_sample_data.py`, `examples/pipelines/{clean_basic,resample_100us}.json`, `README.md`; Test `tests/test_examples.py`.

- [ ] **Step 1: 실패하는 테스트** `test_examples_run_end_to_end`: `make_sample_data.py`가 만든 파일들(`,,` 헤더 csv, 단위 붙은 값 csv, 1ms 간격 시계열 csv, ndjson log, 서로 다른 컬럼을 가진 파일 1개)에 예제 파이프라인을 일괄 적용 → 기대한 파일만 성공, 출력 행 수·합계가 맞음(resample 후 합 보존).
- [ ] **Step 2:** FAIL 확인. **Step 3:** 예제와 README(한국어: 실행 `python -m prep_studio`, 스킬 추가 방법·`skills/` 폴더 예시, 일괄 실행, 보안 주의(로컬 전용, 사용자 스킬은 신뢰하는 코드만), 스킬 표, workspace 구조, 알려진 한계(샘플 모드는 앞 N행, join/append는 파일 경로만)) 작성. **Step 4:** 전체 검증: `.venv/bin/pytest -q`가 모두 통과, `node tests/ui_smoke.js` 통과(또는 Playwright 부재 보고), `rg -n "TODO|FIXME|skip|xfail|\.only" prep_studio tests` 결과 없음, 서버를 띄워 `curl -s http://127.0.0.1:8765/api/skills | head`로 동작 확인, `ss -ltn`로 리스닝 주소가 `127.0.0.1`만임을 확인.
- [ ] **Step 5:** `docs/superpowers/specs/…-design.md`의 상태 줄을 "승인됨·구현 완료(v0.1.0)"로 갱신, 커밋 `docs: examples, README`.
- [ ] **Step 6: 별도 검증 패스** — `oh-my-claudecode:verifier`(또는 fresh reviewer 서브에이전트)에게 spec·plan·전체 diff를 주고 spec 요구사항 누락/가짜 완료(스킵 테스트, 스텁)를 점검시킨다. 지적 사항을 고치고 재실행.
- [ ] **Step 7: push** — `gh repo create Gitkarn/prep-studio --public --source . --remote origin --description "스킬을 쌓아 만드는 로컬 전처리 파이프라인 웹 앱 (DuckDB)" --push`. 실패하면 `git push -u origin main`을 최대 4번 백오프로 재시도. 끝나면 `gh repo view Gitkarn/prep-studio --json url,visibility`로 public·URL 확인.

---

## Self-review 결과

- **spec 커버리지**: §5.1~5.7 → Task 2·3·8, §6 스킬 → Task 4(6)+5(8)+6(6)+7(3) = **23개**(spec 표 기준; 초안의 "22개"는 오기라 spec도 23개로 정정), §7 UI → Task 10·11, §9 검증 → 각 task 테스트 + Task 12, §10 저장소 → Task 1·12.
- **타입 일관성**: `sqlutil.IN` 토큰, `RunCtx`, `SkillResult`, `StepOutcome`, `DuckConfig`, `Workspace` 메서드명은 Task 2→3→8→9에서 같은 이름이다.
- **Review Focus 5개**는 각각 Task 3·4·5·6·7·8·9의 테스트에 걸려 있다.
- **spec과 다른 점 하나**: `extract-number`의 "원본 유지"는 `keep_raw`(= `<col>_raw` 컬럼)로 구현한다.
