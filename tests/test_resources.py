from queue import Queue
from types import SimpleNamespace

from prep_studio.engine.jobs import JobManager
from prep_studio.engine.resources import compute_resources

GIB = 2**30


def test_compute_resources():
    workers, cfg = compute_resources(20, 15 * GIB, 10)
    assert (workers, cfg.threads, cfg.memory_limit) == (10, 2, "837MiB")
    workers, cfg = compute_resources(20, 15 * GIB, 2)
    assert (workers, cfg.threads) == (2, 10)
    workers, cfg = compute_resources(20, 15 * GIB, 0)
    assert (workers, cfg.threads, cfg.memory_limit) == (1, 20, "4608MiB")


def test_memory_limit_setting_overrides_computed_value():
    _, cfg = compute_resources(20, 15 * GIB, 2, memory_limit="2GB")
    assert cfg.memory_limit == "2GB"


def test_dispatch_sizes_jobs_from_live_batch_demand(ws, reg, mk, write_csv, monkeypatch):
    launched = Queue()

    class Process:
        def __init__(self, *, args, **kwargs):
            self.jid, self.cfg = args[2], args[5]

        def start(self):
            launched.put((self.jid, self.cfg))

        def is_alive(self):
            return True

        def terminate(self):
            pass

    mgr = JobManager(ws, reg, cores=4, ram_bytes=8 * GIB)
    ds = mk(write_csv("d.csv", "a\n1\n"), [])
    try:
        with mgr._lock:
            monkeypatch.setattr(mgr, "_mp", SimpleNamespace(Process=Process))
            first = mgr.submit_run(ds, "full")
        jid, cfg = launched.get(timeout=5)
        assert (jid, cfg["threads"], cfg["memory_limit"]) == (first, 4, "2457MiB")

        with mgr._lock:
            second, third = [mgr.submit_run(ds, "full") for _ in range(2)]
            ws.save_settings(max_workers=2)
        jid, cfg = launched.get(timeout=5)
        assert (jid, cfg["threads"], cfg["memory_limit"]) == (second, 2, "1638MiB")
        with mgr._lock:
            ws.save_settings(max_workers=3, memory_limit="2GiB")
        jid, cfg = launched.get(timeout=5)
        assert (jid, cfg["threads"], cfg["memory_limit"]) == (third, 1, "2GiB")
    finally:
        mgr.shutdown()
