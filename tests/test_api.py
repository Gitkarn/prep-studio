import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from prep_studio.app import create_app

IDS = {"fix-delimiters", "decode-text", "load-delimited", "load-parquet", "load-json", "load-log", "load-excel",
       "extract-number", "cast-types", "handle-missing", "drop-duplicates", "outliers", "filter-rows", "columns", "replace-values",
       "normalize", "derive-column", "diff-roll", "group-aggregate", "resample", "sort", "append-files", "join", "pivot-melt"}


@pytest.fixture
def client(tmp_home):
    with TestClient(create_app(tmp_home), base_url="http://127.0.0.1") as c:
        yield c


def wait_job(c, jid, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("done", "error", "cancelled"):
            return j
        time.sleep(0.1)
    raise AssertionError(c.get(f"/api/jobs/{jid}").json())


def mkds(c, path, steps=()):
    ds = c.post("/api/datasets", json={"path": str(path)}).json()
    r = c.put(f"/api/datasets/{ds['id']}/pipeline", json={"steps": [{"id": f"s{i}", "skill": s, "params": p} for i, (s, p) in enumerate(steps)]})
    assert r.status_code == 200, r.text
    return ds["id"]


FLOW = [("fix-delimiters", {}), ("extract-number", {"columns": ["value"]}), ("normalize", {"columns": ["value"], "method": "minmax"})]


def test_skills_lists_all_24_ids(client):
    body = client.get("/api/skills").json()
    assert {s["id"] for s in body["skills"]} == IDS and body["errors"] == {}
    assert all(p["name"] for s in body["skills"] for p in s["params"])


def test_full_flow_and_source_untouched(client, write_csv):
    src = write_csv("d.csv", "id,,value\n1,1600KHz\n2,2.5MHz\n")
    before = sorted(p.name for p in src.parent.iterdir())
    ds = mkds(client, src, FLOW)
    jid = client.post(f"/api/datasets/{ds}/run", json={"mode": "full"}).json()["job_id"]
    assert wait_job(client, jid)["status"] == "done"
    d = client.get(f"/api/datasets/{ds}").json()
    steps = d["outcomes"]["steps"]
    assert [s["status"] for s in steps] == ["ok"] * 4 and steps[0]["step_id"] == "s0"
    pv = client.get(f"/api/datasets/{ds}/steps/{steps[-1]['step_id']}/preview").json()
    assert pv["kind"] == "table" and [c["name"] for c in pv["columns"]] == ["id", "value"] and [r[1] for r in pv["rows"]] == [1.0, 0.0]
    ex = client.post(f"/api/datasets/{ds}/export", json={"step_id": steps[-1]["step_id"], "format": "parquet"})
    assert ex.status_code == 200 and Path(ex.json()["data_path"]).exists() and Path(ex.json()["meta_path"]).exists()
    assert client.post(f"/api/datasets/{ds}/export", json={"step_id": steps[-1]["step_id"], "format": "parquet"}).status_code == 409
    assert sorted(p.name for p in src.parent.iterdir()) == before


def test_pipeline_put_rejects_bad_order_422(client, write_csv):
    ds = client.post("/api/datasets", json={"path": str(write_csv("d.csv", "a\n1\n"))}).json()["id"]
    r = client.put(f"/api/datasets/{ds}/pipeline", json={"steps": [{"id": "a", "skill": "sort", "params": {}}, {"id": "b", "skill": "fix-delimiters"}]})
    assert r.status_code == 422 and r.json()["detail"]
    assert client.put(f"/api/datasets/{ds}/pipeline", json={"steps": [{"id": "a", "skill": "nope"}]}).status_code == 422


def test_preview_empty_dataset_and_raw_text(client, write_csv):
    ds = mkds(client, write_csv("h.csv", "a,b\n"))
    wait_job(client, client.post(f"/api/datasets/{ds}/run", json={"mode": "sample"}).json()["job_id"])
    step = client.get(f"/api/datasets/{ds}").json()["outcomes"]["steps"][0]["step_id"]
    pv = client.get(f"/api/datasets/{ds}/steps/{step}/preview").json()
    assert pv["rows"] == [] and pv["total_rows"] == 0 and len(pv["columns"]) == 2
    raw = client.get(f"/api/datasets/{ds}/raw").json()
    assert raw["kind"] == "text" and raw["lines"][0] == "a,b"


def test_browse_relink_upload_recent(client, tmp_path, write_csv):
    (tmp_path / "sub").mkdir()
    b = client.get("/api/browse", params={"path": str(tmp_path)}).json()
    assert any(e["name"] == "sub" and e["is_dir"] for e in b["entries"]) and b["parent"] == str(tmp_path.parent)
    assert client.get("/api/browse", params={"path": str(tmp_path / "nope")}).status_code == 400
    src = write_csv("m.csv", "a\n1\n")
    ds = client.post("/api/datasets", json={"path": str(src)}).json()["id"]
    src.rename(tmp_path / "moved.csv")
    assert client.get(f"/api/datasets/{ds}").json()["linked"] is False
    assert client.post(f"/api/datasets/{ds}/relink", json={"path": str(tmp_path / "moved.csv")}).json()["source_path"].endswith("moved.csv")
    assert client.get(f"/api/datasets/{ds}").json()["linked"] is True
    up = client.post("/api/datasets/upload", files={"file": ("up.csv", b"a\n1\n")}).json()
    assert up["name"] == "up.csv" and Path(up["source_path"]).read_bytes() == b"a\n1\n"
    assert len(client.get("/api/recent").json()) == 2
    assert client.patch(f"/api/datasets/{ds}", json={"name": "새이름"}).json()["name"] == "새이름"
    assert client.delete(f"/api/datasets/{ds}").status_code == 200 and len(client.get("/api/datasets").json()) == 1


def test_batch_preflight_and_run(client, write_csv):
    src = mkds(client, write_csv("s.csv", "a,b\n1,2\n"), [("columns", {"select": ["a"]})])
    t = [str(write_csv("t1.csv", "a,b\n5,6\n")), str(write_csv("t2.csv", "b\n7\n"))]
    pf = client.post("/api/batch/preflight", json={"source_dataset_id": src, "targets": t}).json()
    assert [r["ok"] for r in pf] == [True, False]
    bid = client.post("/api/batch", json={"source_dataset_id": src, "targets": t, "action": "copy_run"}).json()["job_id"]
    b = wait_job(client, bid)
    kids = [client.get(f"/api/jobs/{k}").json() for k in b["children"]]
    assert sorted(k["status"] for k in kids) == ["done", "error"] and any(k["outputs"] for k in kids)
    assert len(client.get("/api/jobs").json()) >= 3


def test_settings_and_cache(client, write_csv):
    assert client.put("/api/settings", json={"sample_rows": 500}).json()["sample_rows"] == 500
    assert client.get("/api/settings").json()["sample_rows"] == 500
    ds = mkds(client, write_csv("d.csv", "a\n1\n"), [("sort", {"by": [{"column": "a"}]})])
    wait_job(client, client.post(f"/api/datasets/{ds}/run", json={"mode": "sample"}).json()["job_id"])
    assert client.get("/api/cache").json()["size_bytes"] > 0
    assert client.delete("/api/cache", params={"dataset_id": ds}).status_code == 200
    assert client.get("/api/cache").json()["size_bytes"] == 0


def test_bind_is_loopback_only(tmp_home):
    from prep_studio.__main__ import build_config
    assert build_config(tmp_home, 8123).host == "127.0.0.1"


def test_rejects_foreign_host_and_origin(client):
    assert client.get("/api/skills", headers={"Host": "evil.example.com"}).status_code == 403
    assert client.post("/api/settings", headers={"Origin": "http://evil.example.com"}).status_code == 403
    assert client.get("/api/skills", headers={"Origin": "http://127.0.0.1:8765"}).status_code == 200


@pytest.mark.parametrize("body", [{"sample_rows": "abc"}, {"sample_rows": 0}, {"preview_rows": -5},
                                  {"max_workers": 0}, {"memory_limit": "lots"}, {"sample_rows": True}])
def test_settings_reject_bad_values(client, body):
    before = client.get("/api/settings").json()
    r = client.put("/api/settings", json=body)
    assert r.status_code == 400 and r.json()["detail"]
    assert client.get("/api/settings").json() == before


def test_settings_accept_valid_values(client):
    r = client.put("/api/settings", json={"sample_rows": 500, "memory_limit": "2GB", "max_workers": 2})
    assert r.status_code == 200 and r.json()["sample_rows"] == 500 and r.json()["memory_limit"] == "2GB"
    assert client.put("/api/settings", json={"memory_limit": None, "max_workers": None}).status_code == 200


def test_skills_reload_picks_up_new_user_skill(client, tmp_home):
    n = len(client.get("/api/skills").json()["skills"])
    (tmp_home / "skills").mkdir(exist_ok=True)
    (tmp_home / "skills" / "mine.py").write_text(
        "from prep_studio.skills.base import Skill\nclass S(Skill):\n    id='mine'; name='m'; category='정리'; kind='table'; version=1\nSKILL=S()\n")
    assert len(client.get("/api/skills").json()["skills"]) == n
    assert len(client.post("/api/skills/reload").json()["skills"]) == n + 1


# I6: 원본 미리보기는 한 줄이 아무리 길어도 응답 크기가 제한된다
def test_raw_preview_caps_line_length(client, write_csv):
    p = write_csv("one.json", '{"a": "' + "x" * 400_000 + '"}')
    ds = mkds(client, p)
    r = client.get(f"/api/datasets/{ds}/raw")
    assert r.status_code == 200 and all(len(l) <= 70_000 for l in r.json()["lines"]) and len(r.content) < 150_000


def test_version_endpoint(client):
    from prep_studio import __version__
    assert client.get("/api/version").json() == {"version": __version__}


def test_pipeline_put_rejects_implicit_loader_id_collision(client, write_csv):
    ds = mkds(client, write_csv("collision.csv", "a\n1\n"))
    path = f"/api/datasets/{ds}/pipeline"
    response = client.put(path, json={"steps": [{"id": "load-auto", "skill": "sort"}]})
    assert response.status_code == 422
    assert "중복" in response.json()["detail"][0]
    assert client.get(path).json()["steps"] == []
    assert client.put(path, json={"steps": [{"id": "load-auto", "skill": "load-delimited"}]}).status_code == 200


@pytest.mark.parametrize("changed", ["pipeline", "source", "relink", "run", "other_branch"])
def test_export_checks_current_source_and_selected_lineage(client, write_csv, changed):
    src = write_csv("stale.csv", "a\n1\n")
    ds = mkds(client, src, [("sort", {"by": [{"column": "a"}]})])
    path = f"/api/datasets/{ds}"
    pipeline = client.get(f"{path}/pipeline").json()
    pipeline["steps"].append({"id": "other", "skill": "columns", "parent": "load-auto"})
    assert client.put(f"{path}/pipeline", json=pipeline).status_code == 200
    assert wait_job(client, client.post(f"{path}/run", json={"mode": "full"}).json()["job_id"])["status"] == "done"
    finished = client.get(path).json()["full_outcomes"]["finished_at"]
    body = {"step_id": "s0"}
    if changed == "pipeline":
        pipeline["steps"][0]["enabled"] = False
        assert client.put(f"{path}/pipeline", json=pipeline).status_code == 200
    elif changed == "source":
        src.write_text("a\n100\n")
    elif changed == "relink":
        client.post(f"{path}/relink", json={"path": str(write_csv("relinked.csv", "a\n1\n"))})
    elif changed == "run":
        body["expected_finished_at"] = finished
        assert wait_job(client, client.post(f"{path}/run", json={"mode": "full"}).json()["job_id"])["status"] == "done"
    else:
        pipeline["steps"][1]["enabled"] = False
        assert client.put(f"{path}/pipeline", json=pipeline).status_code == 200
    response = client.post(f"{path}/export", json=body)
    assert response.status_code == (200 if changed == "other_branch" else 400), response.text
    if changed != "other_branch":
        assert "전체 실행" in response.json()["detail"]


@pytest.mark.parametrize("global_clear", [False, True])
def test_cache_clear_preserves_shared_keys(client, write_csv, global_clear):
    src = write_csv("shared.csv", "a\n1\n")
    first = mkds(client, src, [("sort", {"by": [{"column": "a"}]})])
    second = mkds(client, src)
    for ds in (first, second):
        run = client.post(f"/api/datasets/{ds}/run", json={"mode": "full"}).json()
        assert wait_job(client, run["job_id"])["status"] == "done"
    steps = client.get(f"/api/datasets/{first}").json()["outcomes"]["steps"]
    params = {} if global_clear else {"dataset_id": first}
    response = client.delete("/api/cache", params=params)
    assert response.status_code == 200 and response.json()["deleted"] == 2
    assert Path(steps[0]["out_path"]).exists() and not Path(steps[1]["out_path"]).exists()
    assert client.post(f"/api/datasets/{second}/export", json={"step_id": "load-auto"}).status_code == 200


def test_cache_clear_protects_running_jobs_before_outcomes_exist(client, write_csv):
    ws = client.app.state.ws
    (ws.skills_dir / "slow.py").write_text(
        "import time\nfrom prep_studio.skills.base import Skill\n"
        "class S(Skill):\n"
        "    id = 'slow'; name = 'slow'; category = 'test'; kind = 'table'; version = 1\n"
        "    def sql(self, params, schema):\n        time.sleep(60)\n"
        "SKILL = S()\n"
    )
    client.post("/api/skills/reload")
    ds = mkds(client, write_csv("active.csv", "a\n1\n"), [("slow", {})])
    job_id = client.post(f"/api/datasets/{ds}/run", json={"mode": "full"}).json()["job_id"]
    try:
        deadline = time.monotonic() + 10
        while not client.get(f"/api/jobs/{job_id}").json()["steps"]:
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert not ws.load_outcomes(ds)["steps"]
        parent = next(ws.cache_dir.glob("*.parquet"))
        orphan = ws.cache_dir / "orphan.json"
        orphan.touch()
        response = client.delete("/api/cache")
        assert response.status_code == 200 and response.json()["deleted"] == 1
        assert parent.exists() and parent.with_suffix(".json").exists() and not orphan.exists()
    finally:
        client.post(f"/api/jobs/{job_id}/cancel")
    assert client.delete("/api/cache").json()["files"] == 0
