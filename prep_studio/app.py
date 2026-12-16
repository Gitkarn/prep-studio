import dataclasses
import gzip
import os
import re
import shutil
import uuid
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import duckdb

from . import __version__
from .engine.export import export_step
from .engine.jobs import PREFLIGHT, JobManager
from .engine.pipeline import Pipeline, Step, check_order
from .engine.runner import preview
from .engine.sqlutil import qs
from .skills.load_excel import load_excel_ext
from .engine.workspace import Workspace
from .skills.registry import Registry

HERE = Path(__file__).parent
LOCAL_HOSTS = {"127.0.0.1", "localhost"}


STEP_ID = r"^[A-Za-z0-9_-]{1,64}$"  # 일괄 실행 결과 파일명에 들어가므로 경로 문자를 막는다


class StepIn(BaseModel):
    id: str = Field(pattern=STEP_ID)
    skill: str
    params: dict = Field(default_factory=dict)
    enabled: bool = True
    parent: str | None = Field(default=None, pattern=STEP_ID)


class PipelineIn(BaseModel):
    version: int = 1
    steps: list[StepIn] = Field(default_factory=list)


class DatasetIn(BaseModel):
    path: str
    name: str | None = None


class RunIn(BaseModel):
    mode: str = "sample"


class ExportIn(BaseModel):
    step_id: str
    format: str = "parquet"
    dir: str | None = None
    name: str | None = None
    overwrite: bool = False
    expected_finished_at: float | None = None


class BatchIn(BaseModel):
    source_dataset_id: str
    targets: list[str]
    action: str = "copy"


def create_app(home: Path | None = None) -> FastAPI:
    ws = Workspace(Path(home or os.environ.get("PREP_STUDIO_HOME", "workspace")))
    reg = Registry([HERE / "skills", ws.skills_dir])
    jm = JobManager(ws, reg)
    app = FastAPI(title="prep-studio")
    app.state.ws, app.state.jm, app.state.reg = ws, jm, reg
    app.router.on_shutdown.append(jm.shutdown)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # DNS rebinding / 다른 사이트의 요청 차단: 로컬 파일을 읽는 앱이라 Host·Origin을 확인한다
        if (request.headers.get("host", "").rsplit(":", 1)[0].strip("[]") not in LOCAL_HOSTS
                and request.headers.get("host", "") not in LOCAL_HOSTS):
            return JSONResponse({"detail": "허용되지 않은 Host"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and (urlparse(origin).hostname or "") not in LOCAL_HOSTS:
            return JSONResponse({"detail": "허용되지 않은 Origin"}, status_code=403)
        resp = await call_next(request)
        if not request.url.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-cache"  # 정적 파일은 매번 재검증 (갱신 후 낡은 JS가 남지 않게)
        return resp

    @app.exception_handler(KeyError)
    async def _404(_, e: KeyError):
        return JSONResponse({"detail": str(e.args[0]) if e.args else "not found"}, status_code=404)

    def ds_or_404(id: str) -> dict:
        return ws.get_dataset(id)

    def pl_json(id: str) -> dict:
        return dataclasses.asdict(ws.load_pipeline(id))

    def with_linked(ds: dict) -> dict:
        return {**ds, "linked": Path(ds["source_path"]).exists()}

    def visible_datasets() -> list[dict]:  # 사전 검사용 임시 데이터셋은 목록에 보이지 않는다
        return [d for d in ws.list_datasets() if d["name"] != PREFLIGHT]

    def source_sig(path: Path) -> dict | None:
        try:
            st = path.stat()
        except OSError:
            return None
        return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}

    def cache_keys(id: str) -> set[str]:
        return {s["cache_key"] for m in (None, "full") for s in ws.load_outcomes(id, m)["steps"] if s.get("cache_key")}

    @app.get("/api/version")
    def version():
        return {"version": __version__}

    # ---- skills
    @app.get("/api/skills")
    def skills():
        return {"skills": [s.describe() for s in reg.all()], "errors": reg.errors}

    @app.post("/api/skills/reload")
    def skills_reload():
        reg.reload()
        return skills()

    # ---- datasets
    @app.get("/api/datasets")
    def datasets():
        return [with_linked(d) for d in visible_datasets()]

    @app.post("/api/datasets")
    def add_dataset(body: DatasetIn):
        p = Path(body.path).expanduser()
        if not p.is_file():
            raise HTTPException(400, f"파일을 찾을 수 없습니다: {p}")
        return with_linked(ws.create_dataset(p.resolve(), body.name))

    @app.post("/api/datasets/upload")
    async def upload(file: UploadFile = File(...)):
        name = re.sub(r"[\\/]", "_", file.filename or "upload").strip()
        if name in ("", ".", ".."):
            name = "upload"
        d = ws.uploads_dir / uuid.uuid4().hex[:8]
        d.mkdir()
        dest = d / name
        with open(dest, "wb") as f:
            while chunk := await file.read(1 << 20):
                f.write(chunk)
        return with_linked(ws.create_dataset(dest, name))

    @app.get("/api/recent")
    def recent():
        seen, out = set(), []
        for d in reversed(visible_datasets()):
            if d["source_path"] not in seen:
                seen.add(d["source_path"])
                out.append({"path": d["source_path"], "name": d["name"]})
        return out

    @app.get("/api/datasets/{id}")
    def dataset(id: str):
        ds = ds_or_404(id)
        return {"dataset": ds, "linked": Path(ds["source_path"]).exists(),
                "pipeline": pl_json(id),
                "outcomes": ws.load_outcomes(id), "full_outcomes": ws.load_outcomes(id, "full"),
                "source_sig": source_sig(Path(ds["source_path"]))}  # 실행 뒤 원본이 바뀌었는지 화면이 판단한다

    @app.patch("/api/datasets/{id}")
    def rename(id: str, body: dict):
        ds_or_404(id)
        return with_linked(ws.update_dataset(id, name=str(body["name"])))

    @app.delete("/api/datasets/{id}")
    def delete(id: str):
        ds = ds_or_404(id)
        # 다른 데이터셋이 같이 쓰지 않는 캐시와 업로드 사본을 함께 지운다
        others = [d for d in ws.list_datasets() if d["id"] != id]
        keys = cache_keys(id) - {k for d in others for k in cache_keys(d["id"])}
        ws.delete_dataset(id)
        for f in ws.cache_dir.iterdir():
            if f.name.split(".")[0] in keys:
                f.unlink(missing_ok=True)
        src = Path(ds["source_path"])
        if src.parent.parent == ws.uploads_dir and not any(d["source_path"] == ds["source_path"] for d in others):
            shutil.rmtree(src.parent, ignore_errors=True)
        return {"ok": True}

    @app.post("/api/datasets/{id}/relink")
    def relink(id: str, body: DatasetIn):
        ds_or_404(id)
        p = Path(body.path).expanduser()
        if not p.is_file():
            raise HTTPException(400, f"파일을 찾을 수 없습니다: {p}")
        return with_linked(ws.relink(id, p.resolve()))

    # ---- pipeline
    @app.get("/api/datasets/{id}/pipeline")
    def get_pipeline(id: str):
        ds_or_404(id)
        return pl_json(id)

    @app.put("/api/datasets/{id}/pipeline")
    def put_pipeline(id: str, body: PipelineIn):
        ds = ds_or_404(id)
        pl = Pipeline(body.version, [Step(s.id, s.skill, s.params, s.enabled, s.parent) for s in body.steps])
        errs = check_order(pl, reg, Path(ds["source_path"]))
        if errs:
            raise HTTPException(422, errs)
        ws.save_pipeline(id, pl)
        return {"ok": True}

    # ---- run / preview / export
    @app.post("/api/datasets/{id}/run")
    def run(id: str, body: RunIn):
        ds = ds_or_404(id)
        if body.mode not in ("sample", "full"):
            raise HTTPException(400, "mode는 sample 또는 full")
        if not Path(ds["source_path"]).exists():
            raise HTTPException(409, "source 파일 연결이 끊겼습니다. 다시 연결하세요")
        return {"job_id": jm.submit_run(id, body.mode)}

    def lines_of(path: Path, n: int) -> dict:
        out = []
        with (gzip.open if path.suffix.lower() == ".gz" else open)(path, "rb") as f:
            for _ in range(n):  # 한 줄이 수백 MB인 minified JSON도 응답이 커지지 않게 줄 길이를 자른다
                line = f.readline(65536)
                if not line:
                    break
                text = line.decode("utf-8-sig", errors="replace").rstrip("\r\n")
                out.append(text + ("… (이하 생략)" if len(line) >= 65536 and not line.endswith(b"\n") else ""))
                if len(line) >= 65536 and not line.endswith(b"\n"):
                    while (rest := f.readline(1 << 20)) and not rest.endswith(b"\n"):
                        pass
        return {"kind": "text", "lines": out}

    @app.get("/api/datasets/{id}/raw")
    def raw(id: str, lines: int = 50):
        src = Path(ds_or_404(id)["source_path"])
        if not src.exists():
            raise HTTPException(409, "source 파일 연결이 끊겼습니다")
        if src.suffix.lower() in (".parquet", ".pq"):
            return {"kind": "table", **preview(src, 0, lines)}
        if src.suffix.lower() == ".xlsx":  # 바이너리라 줄로 보여 줄 수 없다: 첫 시트 앞부분을 문자열 그대로
            try:
                with duckdb.connect() as con:
                    load_excel_ext(con)
                    rows = con.execute(f"SELECT * FROM read_xlsx({qs(str(src))}, header=false, all_varchar=true) LIMIT {int(lines)}").fetchall()
            except (ValueError, duckdb.Error) as e:
                return {"kind": "text", "lines": [f"Excel 미리보기를 만들 수 없습니다: {e}"]}
            return {"kind": "text", "lines": ["\t".join("" if v is None else v for v in r) for r in rows]}
        try:
            return lines_of(src, lines)
        except (OSError, EOFError) as e:  # 깨진 gz 등
            return {"kind": "text", "lines": [f"미리보기를 읽을 수 없습니다: {e}"]}

    @app.get("/api/datasets/{id}/steps/{step_id}/preview")
    def step_preview(id: str, step_id: str, offset: int = 0, limit: int | None = None, col_offset: int = 0, col_limit: int = 200):
        ds_or_404(id)
        step = next((s for s in ws.load_outcomes(id)["steps"] if s["step_id"] == step_id), None)
        if not step or not step["out_path"]:
            raise HTTPException(404, "아직 실행 결과가 없습니다")
        p = Path(step["out_path"])
        if not p.exists():
            raise HTTPException(404, "캐시가 삭제되었습니다. 다시 실행하세요")
        n = limit or ws.settings.preview_rows
        if p.suffix not in (".txt", ".parquet"):
            raise HTTPException(404, "이 단계는 원본을 그대로 통과시켜 따로 보여 줄 결과가 없습니다")
        if p.suffix == ".txt":
            return lines_of(p, n)
        return {"kind": "table", **preview(p, offset, n, col_offset, col_limit)}

    @app.post("/api/datasets/{id}/export")
    def export(id: str, body: ExportIn):
        ds_or_404(id)
        try:
            return export_step(ws, id, body.step_id, body.format, Path(body.dir) if body.dir else None, body.name,
                               body.overwrite, registry=reg, expected_finished_at=body.expected_finished_at)
        except FileExistsError as e:
            raise HTTPException(409, str(e))
        except (ValueError, KeyError) as e:
            raise HTTPException(400, str(e.args[0]))
        except OSError as e:  # 폴더 권한·디스크 부족 등
            raise HTTPException(400, f"저장하지 못했습니다: {e}")

    # ---- batch / jobs
    @app.post("/api/batch/preflight")
    def batch_preflight(body: BatchIn):
        ds_or_404(body.source_dataset_id)
        return jm.preflight(body.source_dataset_id, body.targets)

    @app.post("/api/batch")
    def batch(body: BatchIn):
        ds_or_404(body.source_dataset_id)
        try:
            return {"job_id": jm.submit_batch(body.source_dataset_id, body.targets, body.action)}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/jobs")
    def jobs():
        return jm.list()

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str):
        try:
            return jm.get(job_id)
        except FileNotFoundError:
            raise HTTPException(404, "작업이 없습니다")

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        try:
            jm.cancel(job_id)
        except FileNotFoundError:
            raise HTTPException(404, "작업이 없습니다")
        return {"ok": True}

    # ---- browse / settings / cache
    @app.get("/api/browse")
    def browse(path: str | None = None):
        p = Path(path).expanduser() if path else Path.home()
        if not p.is_dir():
            raise HTTPException(400, f"폴더가 아닙니다: {p}")
        entries = []
        try:
            for e in os.scandir(p):
                try:
                    isd = e.is_dir()
                    entries.append({"name": e.name, "is_dir": isd, "size": None if isd else e.stat().st_size})
                except OSError:
                    continue
        except PermissionError:
            raise HTTPException(400, f"읽을 수 없는 폴더입니다: {p}")
        entries.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
        return {"path": str(p), "parent": str(p.parent) if p.parent != p else None, "entries": entries[:5000]}

    @app.get("/api/settings")
    def get_settings():
        return ws.settings.__dict__

    @app.put("/api/settings")
    def put_settings(body: dict):
        try:
            return ws.save_settings(**body).__dict__
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/settings")
    def post_settings(body: dict | None = None):
        return put_settings(body or {})

    @app.get("/api/cache")
    def cache():
        files = list(ws.cache_dir.iterdir())
        return {"size_bytes": sum(f.stat().st_size for f in files if f.is_file()), "files": len(files)}

    @app.delete("/api/cache")
    def clear_cache(dataset_id: str | None = None):
        if dataset_id:
            keys = cache_keys(dataset_id)
            targets = [f for f in ws.cache_dir.iterdir() if f.name.split(".")[0] in keys]
        else:
            targets = list(ws.cache_dir.iterdir())
        for f in targets:
            f.unlink(missing_ok=True)
        return {"deleted": len(targets), **cache()}

    if (HERE / "static").is_dir():
        app.mount("/", StaticFiles(directory=HERE / "static", html=True), name="static")
    return app
