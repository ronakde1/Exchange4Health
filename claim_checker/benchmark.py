"""Performance benchmark: python benchmark.py

Scales the data pack up by cloning it with new patient ids (more patients is how real volume
grows) and times the rule engine. Also times the web app and per-stage costs on the real data."""
import time
import tracemalloc

import engine as E


def scale_dataset(hist, pending, auths, evv, k):
    """Replicate the data k times with distinct patient ids (realistic growth: more patients)."""
    H, P, A, V = [], [], {}, {}
    for i in range(k):
        sfx = f"_{i}"
        for src, dst in ((hist, H), (pending, P)):
            for c in src:
                dst.append({**c, "claim_id": c["claim_id"] + sfx, "patient_id": c["patient_id"] + sfx,
                            "auth_id": (c["auth_id"] + sfx) if c["auth_id"] else ""})
        for a in auths.values():
            A[a["auth_id"] + sfx] = {**a, "auth_id": a["auth_id"] + sfx, "patient_id": a["patient_id"] + sfx}
        for (pt, s, d), m in evv.items():
            V[(pt + sfx, s, d)] = m
    return H, P, A, V


_scaled = scale_dataset


def timed(fn):
    t = time.perf_counter()
    out = fn()
    return out, time.perf_counter() - t


def main():
    (ref, t_ref) = timed(E.load_reference)
    (h, t_h) = timed(lambda: E.load_claims(E.DATA / "claims_history.csv"))
    (p, t_p) = timed(lambda: E.load_claims(E.DATA / "claims_to_check.csv"))
    (_, t_sim) = timed(lambda: E.simulate(h, p, E.Engine(*ref)))
    print("Real data pack (4,376 claims, 780 auths, 5,076 visits)")
    print(f"  load reference data  {t_ref*1000:7.1f} ms")
    print(f"  load + clean claims  {(t_h+t_p)*1000:7.1f} ms")
    print(f"  rule engine replay   {t_sim*1000:7.1f} ms  ({t_sim/(len(h)+len(p))*1e6:.1f} us/claim)")

    print("\nScaling (rule engine only)")
    print(f"  {'claims':>10} {'seconds':>9} {'claims/s':>12} {'peak MB':>9}")
    auths, evv, _ = ref
    for k in (1, 10, 50, 200):
        H, P, A, V = _scaled(h, p, auths, evv, k)
        _, dt = timed(lambda: E.simulate(H, P, E.Engine(A, V)))     # timing without tracing overhead
        tracemalloc.start()                                         # separate pass for memory
        E.simulate(H, P, E.Engine(A, V))
        peak = tracemalloc.get_traced_memory()[1] / 1e6
        tracemalloc.stop()
        n = len(H) + len(P)
        print(f"  {n:>10,} {dt:>9.2f} {n/dt:>12,.0f} {peak:>9.0f}")

    import app as A
    c = A.app.test_client()
    for url in ("/", "/claim/C021703", "/rules"):
        c.get(url)
        _, dt = timed(lambda: [c.get(url) for _ in range(20)])
        print(f"\nGET {url:16} {dt/20*1000:6.1f} ms/request", end="")
    print()


if __name__ == "__main__":
    main()
