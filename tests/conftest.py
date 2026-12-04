import pytest


@pytest.fixture
def tmp_home(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    return home


@pytest.fixture
def write_csv(tmp_path):
    def _write(name, text, encoding="utf-8"):
        p = tmp_path / name
        p.write_bytes(text.encode(encoding))
        return p
    return _write


from pathlib import Path  # noqa: E402

from prep_studio.engine.pipeline import Pipeline, Step  # noqa: E402
from prep_studio.engine.resources import DuckConfig  # noqa: E402
from prep_studio.engine.workspace import Workspace  # noqa: E402
from prep_studio.skills.registry import Registry  # noqa: E402

FAKE = Path(__file__).parent / "fake_skills"


@pytest.fixture
def reg():
    return Registry([FAKE])


@pytest.fixture
def ws(tmp_home):
    return Workspace(tmp_home)


@pytest.fixture
def cfg(tmp_path):
    return DuckConfig(threads=2, memory_limit="1GiB", temp_dir=str(tmp_path / "duck_tmp"))


@pytest.fixture
def mk(ws):
    def _mk(path, steps):
        ds = ws.create_dataset(Path(path))
        ws.save_pipeline(ds["id"], Pipeline(steps=[Step(id=f"s{i}", skill=s, params=p) for i, (s, p) in enumerate(steps)]))
        return ds["id"]
    return _mk
