from prep_studio.engine.resources import compute_resources

GIB = 2**30


def test_compute_resources():
    workers, cfg = compute_resources(20, 15 * GIB, 10)
    assert (workers, cfg.threads, cfg.memory_limit) == (5, 4, "1536MiB")
    workers, cfg = compute_resources(20, 15 * GIB, 2)
    assert (workers, cfg.threads) == (2, 10)
    assert compute_resources(20, 15 * GIB, 0)[0] == 1


def test_memory_limit_setting_overrides_computed_value():
    _, cfg = compute_resources(20, 15 * GIB, 2, memory_limit="2GB")
    assert cfg.memory_limit == "2GB"
