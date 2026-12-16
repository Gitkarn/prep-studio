"""작업 관리자: 실행은 spawn 워커 프로세스에서 하고, 상태는 workspace/jobs/<id>.json 으로 공유한다."""
import dataclasses
import glob
import json
import multiprocessing
import os
import shutil
import threading
import time
import uuid
from collections import deque
from pathlib import Path

from ..skills.registry import Registry
from .export import export_step
from .pipeline import Pipeline
from .resources import DuckConfig, compute_resources
from .runner import run_pipeline
from .workspace import ID_RE, Workspace, write_json

TERMINAL = {"done", "error", "cancelled"}
PREFLIGHT = "__preflight__"  # 사전 검사용 임시 데이터셋 이름 (목록에 보이지 않고, 남아 있으면 시작할 때 지운다)
KEEP_SAMPLE_JOBS = 20  # 편집 중 자동 샘플 실행 기록은 최근 것만 남긴다


def _read(f: Path) -> dict:
    return json.loads(f.read_text(encoding="utf-8"))


def _warning_count(job: dict) -> int:
    if "warnings" in job:
        return job["warnings"]
    return sum(len(s.get("warnings", [])) for s in job.get("steps", []))


def _worker(root: str, skill_dirs: list, job_id: str, dataset_id: str, mode: str, cfg: dict, export: bool) -> None:
    ws, reg = Workspace(Path(root)), Registry([Path(d) for d in skill_dirs])
    f = ws.jobs_dir / f"{job_id}.json"
    job = _read(f)
    job.update(status="running", started_at=time.time(), warnings=0)
    write_json(f, job)

    def on_step(o):
        job["steps"].append({"id": o.step_id, "status": o.status, "rows": o.rows, "seconds": round(o.seconds, 3),
                             "error": o.error, "warnings": o.warnings})
        job["warnings"] += len(o.warnings)
        write_json(f, job)

    try:
        with ws.cache_pins() as pin:
            record = {} if export else None
            config = DuckConfig(**cfg)
            outcomes = run_pipeline(ws, reg, dataset_id, mode, config, on_step=on_step, pin_cache_key=pin, record=record)
            bad = [o for o in outcomes if o.status == "error"]
            if export:
                # 갈래마다 끝 단계(리프)를 내보낸다. 선형이면 마지막 단계 하나. 실패한 갈래가 있어도 성공한 갈래는 저장한다
                parents = {o.parent for o in outcomes}
                leaves = [o for o in outcomes if o.step_id not in parents]
                stem = Path(record["source"]["path"]).stem
                for o in leaves:
                    if o.status in ("ok", "disabled") and o.out_path and o.out_path.suffix == ".parquet":
                        name = f"{stem}.{o.step_id}" if len(leaves) > 1 else None
                        job["outputs"].append(export_step(ws, dataset_id, o.step_id, "parquet", None, name, unique=True,
                                                          res=record, cfg=config)["data_path"])
            if bad:
                more = f" (그 외 {len(bad) - 1}개 단계 실패)" if len(bad) > 1 else ""
                saved = f" — 성공한 분기 {len(job['outputs'])}개는 저장했습니다" if job["outputs"] else ""
                job.update(status="error", error=f"{bad[0].step_id}: {bad[0].error}{more}{saved}")
            else:
                job["status"] = "done"
    except Exception as e:
        job.update(status="error", error=f"{type(e).__name__}: {e}")
    job["finished_at"] = time.time()
    write_json(f, job)


def _total_ram() -> int:
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


class JobManager:
    def __init__(self, ws: Workspace, reg: Registry, cores: int | None = None, ram_bytes: int | None = None):
        self.ws, self.reg = ws, reg
        self.cores, self.ram = cores or os.cpu_count() or 1, ram_bytes or _total_ram()
        self._q = {"interactive": deque(), "batch": deque()}
        self._running: dict[str, tuple[str, multiprocessing.Process]] = {}
        self._lock, self._stop = threading.RLock(), threading.Event()
        self._mp = multiprocessing.get_context("spawn")
        for f in ws.jobs_dir.glob("*.json"):  # 서버가 죽으면서 남은 작업은 중단 처리
            try:
                j = _read(f)
            except (OSError, ValueError):
                continue
            if j["status"] not in TERMINAL:
                j.update(status="error", error="서버가 재시작되어 작업이 중단되었습니다")
                write_json(f, j)
        # 이전 실행이 남긴 찌꺼기: 사전 검사 임시 데이터셋, 중단된 쓰기의 .tmp, 작업별 DuckDB 임시 폴더
        for d in ws.list_datasets():
            if d["name"] == PREFLIGHT:
                ws.delete_dataset(d["id"])
        ws.sweep_cache()
        for d in ws.tmp_dir.iterdir():
            if d.is_dir():
                shutil.rmtree(d, ignore_errors=True)
        self._prune()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @property
    def cap(self) -> dict:  # 설정이 바뀌면 재시작 없이 반영. 편집(샘플) 슬롯은 일괄 실행과 분리
        return {"interactive": 1, "batch": self.ws.settings.max_workers or max(1, self.cores // 4)}

    # ---- job 파일
    def _file(self, id: str) -> Path:
        if not ID_RE.fullmatch(id):
            raise FileNotFoundError(id)
        return self.ws.jobs_dir / f"{id}.json"

    def _new(self, kind: str, **fields) -> dict:
        j = {"id": uuid.uuid4().hex[:10], "kind": kind, "status": "queued", "steps": [], "children": [], "outputs": [],
             "error": None, "warnings": 0, "created_at": time.time(), **fields}
        write_json(self._file(j["id"]), j)
        return j

    def get(self, job_id: str) -> dict:
        j = _read(self._file(job_id))
        j["warnings"] = _warning_count(j)
        if j["kind"] == "batch":
            kids = [_read(self._file(c)) for c in j["children"]]
            counts = {s: sum(k["status"] == s for k in kids) for s in ("queued", "running", "done", "error", "cancelled")}
            j["counts"] = counts
            j["warnings"] = sum(_warning_count(k) for k in kids)
            j["kids"] = [{k: kd.get(k) for k in ("id", "dataset_id", "status", "error", "outputs")} for kd in kids]  # 화면이 자식마다 따로 묻지 않게
            if j.get("status") != "cancelled":
                if counts["queued"] or counts["running"]:
                    j["status"] = "running"
                else:
                    j["status"] = "error" if kids and counts["error"] == len(kids) else "done"
        return j

    # ---- 제출
    def submit_run(self, dataset_id: str, mode: str = "sample", *, export: bool = False, parent: str | None = None) -> str:
        j = self._new("run", dataset_id=dataset_id, mode=mode, parent=parent)
        lane = "interactive" if mode == "sample" and parent is None else "batch"
        with self._lock:
            if lane == "interactive":  # 편집용 슬롯은 하나: 지금 보는 화면의 새 요청이 이전 샘플 실행(다른 탭 포함)을 대신한다
                stale = [it[0] for it in self._q[lane]] + [k for k, (ln, _) in self._running.items() if ln == lane]
                for old in stale:
                    self.cancel(old)
                self._prune()
            self._q[lane].append((j["id"], dataset_id, mode, export))
        return j["id"]

    def _prune(self) -> None:
        olds = []
        for f in self.ws.jobs_dir.glob("*.json"):
            try:
                j = _read(f)
            except (OSError, ValueError):
                continue
            if j["kind"] == "run" and j.get("mode") == "sample" and not j.get("parent") and j["status"] in TERMINAL:
                olds.append((j["created_at"], f))
        for _, f in sorted(olds)[:-KEEP_SAMPLE_JOBS]:
            f.unlink(missing_ok=True)

    def preflight(self, source_dataset_id: str, targets: list[str]) -> list[dict]:
        from .resources import connect
        pl, res = self.ws.load_pipeline(source_dataset_id), []
        _, cfg = compute_resources(self.cores, self.ram, 1, self.ws.settings.memory_limit)
        cfg = dataclasses.replace(cfg, temp_dir=str(self.ws.tmp_dir / "preflight"), threads=2)
        for path in self._expand(targets):
            tmp = self.ws.create_dataset(Path(path), name=PREFLIGHT)
            try:
                self.ws.save_pipeline(tmp["id"], pl)
                out = run_pipeline(self.ws, self.reg, tmp["id"], "sample", cfg, sample_rows=1000)
                bad = next((o for o in out if o.status == "error"), None)
                res.append({"path": path, "ok": bad is None, "error": bad.error if bad else None, "step_id": bad.step_id if bad else None})
            except Exception as e:
                res.append({"path": path, "ok": False, "error": f"{type(e).__name__}: {e}", "step_id": None})
            finally:
                self.ws.delete_dataset(tmp["id"])
        return res

    @staticmethod
    def _expand(targets: list[str]) -> list[str]:
        out: list[str] = []
        for t in targets:
            out += sorted(glob.glob(t)) if glob.has_magic(t) else [t]
        return list(dict.fromkeys(out))

    def submit_batch(self, source_dataset_id: str, targets: list[str], action: str) -> str:
        if action not in ("copy", "copy_run"):
            raise ValueError("action은 copy 또는 copy_run")
        pl = self.ws.load_pipeline(source_dataset_id)
        paths = self._expand(targets)
        ok, skipped = [p for p in paths if Path(p).exists()], [{"path": p, "error": "파일이 없습니다"} for p in paths if not Path(p).exists()]
        parent = self._new("batch", dataset_id=source_dataset_id, action=action, datasets=[], skipped=skipped)
        datasets = []
        for p in ok:
            ds = self.ws.create_dataset(Path(p))
            self.ws.save_pipeline(ds["id"], Pipeline(pl.version, [dataclasses.replace(s) for s in pl.steps]))
            datasets.append(ds["id"])
        with self._lock:
            kids = [self.submit_run(ds, "full", export=True, parent=parent["id"]) for ds in datasets] if action == "copy_run" else []
            parent.update(datasets=datasets, children=kids, status="running" if kids else "done")
            write_json(self._file(parent["id"]), parent)
        return parent["id"]

    # ---- 취소 / 종료
    def cancel(self, job_id: str) -> None:
        j = _read(self._file(job_id))
        if j["kind"] == "batch":
            for c in j["children"]:
                self.cancel(c)
            j["status"] = "cancelled"
            write_json(self._file(job_id), j)
            return
        if j["status"] in TERMINAL:
            return
        with self._lock:
            for q in self._q.values():
                for item in list(q):
                    if item[0] == job_id:
                        q.remove(item)
            if job_id in self._running:
                p = self._running.pop(job_id)[1]
                p.terminate()
                p.join(5)
                shutil.rmtree(self.ws.tmp_dir / job_id, ignore_errors=True)
        j.update(status="cancelled", finished_at=time.time())
        write_json(self._file(job_id), j)

    def shutdown(self) -> None:
        self._stop.set()
        with self._lock:
            for _, p in self._running.values():
                p.terminate()
            self._running.clear()

    # ---- 스케줄러
    def _loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                for jid, (lane, p) in list(self._running.items()):
                    if not p.is_alive():
                        p.join()
                        del self._running[jid]
                        shutil.rmtree(self.ws.tmp_dir / jid, ignore_errors=True)
                        j = _read(self._file(jid))
                        if j["status"] not in TERMINAL:
                            j.update(status="error", error=f"작업 프로세스가 비정상 종료되었습니다 (exit {p.exitcode})", finished_at=time.time())
                            write_json(self._file(jid), j)
                cap = self.cap
                running_batch = sum(lane == "batch" for lane, _ in self._running.values())
                n = min(cap["batch"], running_batch + len(self._q["batch"])) or 1
                for lane, q in self._q.items():
                    while q and sum(l == lane for l, _ in self._running.values()) < cap[lane]:
                        jid, ds, mode, export = q.popleft()
                        _, cfg = compute_resources(self.cores, self.ram, n, self.ws.settings.memory_limit)
                        cfg.temp_dir = str(self.ws.tmp_dir / jid)
                        p = self._mp.Process(target=_worker, daemon=True,
                                             args=(str(self.ws.root), [str(d) for d in self.reg.dirs], jid, ds, mode, dataclasses.asdict(cfg), export))
                        p.start()
                        self._running[jid] = (lane, p)
            time.sleep(0.05)

    # 맨 끝에 둔다: 이 이름이 클래스 본문 안에서 내장 list를 가린다
    def list(self) -> list[dict]:
        out = [self.get(f.stem) for f in self.ws.jobs_dir.glob("*.json")]
        return sorted(out, key=lambda j: j["created_at"], reverse=True)
