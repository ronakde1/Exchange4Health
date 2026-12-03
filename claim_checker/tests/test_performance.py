"""Performance budgets. Generous limits so they don't flake on a slow laptop,
but they catch accidental O(n^2) regressions."""
import time
import engine as E
from benchmark import scale_dataset as _scaled


def _time_sim(H, P, A, V):
    t = time.perf_counter()
    E.simulate(H, P, E.Engine(A, V))
    return time.perf_counter() - t


def test_full_real_pipeline_under_budget():
    t = time.perf_counter()
    auths, evv, any_ = E.load_reference()
    h = E.load_claims(E.DATA / "claims_history.csv")
    p = E.load_claims(E.DATA / "claims_to_check.csv")
    E.simulate(h, p, E.Engine(auths, evv, any_))
    assert time.perf_counter() - t < 2.0


def test_engine_scales_linearly():
    auths, evv, _ = E.load_reference()
    h = E.load_claims(E.DATA / "claims_history.csv")
    p = E.load_claims(E.DATA / "claims_to_check.csv")
    t1 = min(_time_sim(*_scaled(h, p, auths, evv, 2)) for _ in range(3))
    t8 = min(_time_sim(*_scaled(h, p, auths, evv, 16)) for _ in range(3))
    # 8x the data should take ~8x the time; quadratic would be ~64x
    assert t8 / t1 < 16, f"scaling ratio {t8 / t1:.1f}x for 8x data"


def test_throughput_at_least_50k_claims_per_second():
    auths, evv, _ = E.load_reference()
    h = E.load_claims(E.DATA / "claims_history.csv")
    p = E.load_claims(E.DATA / "claims_to_check.csv")
    H, P, A, V = _scaled(h, p, auths, evv, 10)
    dt = _time_sim(H, P, A, V)
    assert (len(H) + len(P)) / dt > 50_000


def test_queue_page_renders_fast():
    import app as A
    c = A.app.test_client()
    t = time.perf_counter()
    for _ in range(5):
        c.get("/")
    assert (time.perf_counter() - t) / 5 < 0.5
