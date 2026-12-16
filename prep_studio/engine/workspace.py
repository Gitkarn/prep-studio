import fcntl
import json
import re
import os
import shutil
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from .pipeline import Pipeline

ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


@dataclass
class Settings:
    sample_rows: int = 100_000
    preview_rows: int = 50
    max_workers: int | None = None
    memory_limit: str | None = None
    sample_method: str = "head"  # head | random


def write_json(path: Path, obj) -> None:
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class Workspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        for n in ("datasets", "cache", "outputs", "jobs", "skills", "tmp", "uploads"):
            (self.root / n).mkdir(parents=True, exist_ok=True)
        self.cache_dir, self.outputs_dir = self.root / "cache", self.root / "outputs"
        self.jobs_dir, self.skills_dir = self.root / "jobs", self.root / "skills"
        self.tmp_dir, self.uploads_dir = self.root / "tmp", self.root / "uploads"
        self.load_settings()

    # settings
    def load_settings(self) -> Settings:
        f = self.root / "settings.json"
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        self.settings = Settings(**{k: v for k, v in d.items() if k in Settings.__dataclass_fields__})
        return self.settings

    def save_settings(self, **changes) -> Settings:
        clean = {}
        for k, v in changes.items():
            if k not in Settings.__dataclass_fields__:
                continue
            if k in ("sample_rows", "preview_rows") and (isinstance(v, bool) or not isinstance(v, int) or v < 1):
                raise ValueError(f"{k}는 1 이상의 정수여야 합니다")
            if k == "max_workers" and v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 1):
                raise ValueError("max_workers는 1 이상의 정수이거나 비워 두어야 합니다")
            if k == "memory_limit" and v is not None and not (isinstance(v, str) and re.fullmatch(r"\d+(\.\d+)?\s?([KMGT]i?B)", v.strip(), re.I)):
                raise ValueError("memory_limit는 '2GB', '512MiB' 같은 형식이어야 합니다")
            if k == "sample_method" and v not in ("head", "random"):
                raise ValueError("sample_method는 head 또는 random이어야 합니다")
            clean[k] = v.strip() if isinstance(v, str) else v
        for k, v in clean.items():
            setattr(self.settings, k, v)
        write_json(self.root / "settings.json", asdict(self.settings))
        return self.settings

    @contextmanager
    def cache_lock(self):
        directory = os.open(self.cache_dir, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            yield
        finally:
            os.close(directory)

    @contextmanager
    def cache_pins(self):
        # Track keys before touching their files. A killed worker releases the lock automatically.
        path = self.tmp_dir / f"cache-pins-{uuid.uuid4().hex}"
        with self.cache_lock():
            pins = path.open("w", encoding="ascii")
            fcntl.flock(pins, fcntl.LOCK_EX)
        with pins:

            def pin(key):
                with self.cache_lock():
                    pins.write(key + "\n")
                    pins.flush()

            try:
                yield pin
            finally:
                with self.cache_lock():
                    path.unlink(missing_ok=True)

    def _active_cache_keys(self) -> set[str]:
        keys = set()
        for path in self.tmp_dir.glob("cache-pins-*"):
            with path.open(encoding="ascii") as pins:
                try:
                    fcntl.flock(pins, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    keys.update(pins.read().splitlines())
                else:
                    path.unlink()
        return keys

    def _dataset_cache_keys(self, id: str) -> set[str]:
        return {s["cache_key"] for mode in (None, "full")
                for s in self.load_outcomes(id, mode)["steps"] if s.get("cache_key")}

    def _clear_cache(self, dataset_id: str | None) -> int:
        # The caller holds cache_lock from the owner snapshot through deletion.
        protected = self._active_cache_keys()
        owners = Counter(key for ds in self.list_datasets() if ds["id"] != dataset_id
                         for key in self._dataset_cache_keys(ds["id"]))
        if dataset_id is None:
            protected.update(key for key, count in owners.items() if count > 1)
            candidates = None
        else:
            protected.update(owners)
            candidates = self._dataset_cache_keys(dataset_id)
        deleted = 0
        for path in self.cache_dir.iterdir():
            key = path.name.split(".")[0]
            if key not in protected and (candidates is None or key in candidates):
                path.unlink(missing_ok=True)
                deleted += 1
        return deleted

    def clear_cache(self, dataset_id: str | None = None) -> int:
        with self.cache_lock():
            return self._clear_cache(dataset_id)

    def sweep_cache(self) -> None:
        with self.cache_lock():
            active = self._active_cache_keys()
            referenced = {key for ds in self.list_datasets() for key in self._dataset_cache_keys(ds["id"])}
            for path in self.cache_dir.iterdir():
                key = path.name.split(".")[0]
                if key not in active and (key not in referenced or path.suffix == ".tmp"):
                    path.unlink(missing_ok=True)

    # datasets
    def _dir(self, id: str) -> Path:
        d = self.root / "datasets" / id
        if not ID_RE.fullmatch(id) or not d.is_dir():  # '..' 같은 id로 workspace 밖을 가리키지 못하게
            raise KeyError(f"데이터셋이 없습니다: {id}")
        return d

    def create_dataset(self, source_path: Path, name: str | None = None) -> dict:
        id = uuid.uuid4().hex[:8]
        d = self.root / "datasets" / id
        d.mkdir()
        ds = {"id": id, "name": name or Path(source_path).name, "source_path": str(source_path), "created_at": time.time()}
        write_json(d / "dataset.json", ds)
        self.save_pipeline(id, Pipeline())
        return ds

    def get_dataset(self, id: str) -> dict:
        return json.loads((self._dir(id) / "dataset.json").read_text(encoding="utf-8"))

    def list_datasets(self) -> list[dict]:
        out = [json.loads(f.read_text(encoding="utf-8")) for f in (self.root / "datasets").glob("*/dataset.json")]
        return sorted(out, key=lambda d: d["created_at"])

    def update_dataset(self, id: str, **changes) -> dict:
        ds = {**self.get_dataset(id), **changes}
        write_json(self._dir(id) / "dataset.json", ds)
        return ds

    def relink(self, id: str, new_source: Path) -> dict:
        return self.update_dataset(id, source_path=str(new_source))

    def is_linked(self, id: str) -> bool:
        return Path(self.get_dataset(id)["source_path"]).exists()

    def delete_dataset(self, id: str, *, clear_cache: bool = False) -> None:
        with self.cache_lock():
            if clear_cache:
                self._clear_cache(id)
            shutil.rmtree(self._dir(id))

    # pipeline / outcomes
    def save_pipeline(self, id: str, p: Pipeline) -> None:
        tmp = self._dir(id) / f"pipeline.{uuid.uuid4().hex[:6]}.tmp"
        tmp.write_text(p.to_json(), encoding="utf-8")
        os.replace(tmp, self._dir(id) / "pipeline.json")

    def load_pipeline(self, id: str) -> Pipeline:
        return Pipeline.from_json((self._dir(id) / "pipeline.json").read_text(encoding="utf-8"))

    def save_outcomes(self, id: str, outcomes: dict) -> None:
        """마지막 실행 결과: {mode, sample_rows, source, pipeline, finished_at, steps:[StepOutcome.to_json()]}.
        전체 실행 결과는 따로도 남겨, 이후의 샘플 실행이 내보낼 결과를 덮어쓰지 않게 한다."""
        write_json(self._dir(id) / "outcomes.json", outcomes)
        if outcomes.get("mode") == "full":
            write_json(self._dir(id) / "outcomes.full.json", outcomes)
        elif outcomes.get("mode") == "sample":
            # 전체 실행이 최신 결과를 덮어쓴 뒤에도 스키마 비교에 사용한다.
            write_json(self._dir(id) / "outcomes.sample.json", outcomes)

    def load_outcomes(self, id: str, mode: str | None = None) -> dict:
        """mode=None: 마지막 실행, 그 외에는 해당 모드의 마지막 실행."""
        empty = {"mode": None, "steps": []}
        d = self._dir(id)
        f = d / (f"outcomes.{mode}.json" if mode in ("full", "sample") else "outcomes.json")
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
        if mode in ("full", "sample"):  # 분리 저장 이전에 만든 데이터셋
            last = self.load_outcomes(id)
            return last if last.get("mode") == mode else empty
        return empty
