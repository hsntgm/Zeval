#!/usr/bin/env python3
"""How well do the fixed tables (EV_PAIRS + EV_KZONE, stored as one offset) predict the labels?

Loss, K and mean|eval| with and without the offset, its change on the validation games with a bootstrap over games, and a scan of its strength (alpha),
for all positions and apart for those with a game= tag ("tag") and without ("none").  Below, "pairs" = the offset.

usage: python3 tuner/pairs_report.py DATA.npz [--val 0.05] [--seed 1] [--boot 400]"""
import sys, os, argparse
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model, tune
from scipy.special import expit
from scipy.optimize import minimize_scalar

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("data"); ap.add_argument("--val", type=float, default=0.05); ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--boot", type=int, default=400)
a = ap.parse_args()
d = tune.load(a.data, np.float64)
if not np.any(d.off_po): raise SystemExit(f"{a.data}: extracted without EV_PAIRS and EV_KZONE: nothing to report")
v0, t = model.initial_flat()
train, val = tune.split(d, a.val, a.seed)
tagged = lambda x: x.grp >= (1 << 62)            # the line had a game= tag
print("offset ('pairs' below): " + (" + ".join(n for n in ("EV_PAIRS", "EV_KZONE") if model.CFG.get(n)) or "none"))
print(f"positions {d.n}: train {train.n} val {val.n}; with game= tag {int(tagged(d).sum())}, without {int((~tagged(d)).sum())}; pair part mean|po| {np.mean(np.abs(d.off_po)):.1f} cp")


def kfit(s, y):
    return float(minimize_scalar(lambda k: np.mean((y - expit(k * s / 400)) ** 2), bounds=(0.5, 8), method="bounded", options={"xatol": 1e-6}).x)


def loss(s, y, K):
    return float(np.mean((y - expit(K * s / 400.0)) ** 2))


rows = []
for name, sel in (("all", lambda x: np.ones(x.n, bool)), ("tag", tagged), ("none", lambda x: ~tagged(x))):
    for part, dd in (("train", train), ("val", val)):
        m = sel(dd)
        if not m.any():
            continue
        s_on = tune.scores(dd, v0)[m]; s_off = s_on - dd.off_po[m]; y = dd.y[m]
        K_on, K_off = kfit(s_on, y), kfit(s_off, y)
        rows.append((name, part, int(m.sum()), np.mean(np.abs(s_on)), np.mean(np.abs(s_off)), K_on, K_off,
                     loss(s_on, y, K_on), loss(s_off, y, K_off)))
print("\nsubset  part      n    mean|eval| on/off   K on/off      loss(own K) on / off     diff (on-off)")
for r in rows:
    print(f"{r[0]:5s} {r[1]:6s} {r[2]:8d}  {r[3]:7.1f} {r[4]:7.1f}   {r[5]:.3f} {r[6]:.3f}   {r[7]:.6f} {r[8]:.6f}   {r[7] - r[8]:+.6f}")

# one K (fitted on the training positions WITH pairs, as tune.py does) for the comparison on the validation set
K0 = tune.fit_k(train, tune.scores(train, v0))
Koff = kfit(tune.scores(train, v0) - train.off_po, train.y)
print(f"\ntrain K with pairs {K0:.4f}, without pairs {Koff:.4f}   (K of the current tables, model.K_TUNE: {model.K_TUNE})")


def boot(dd, sa, sb, K, nb, seed):
    """paired bootstrap over games: mean loss(sa) - loss(sb) with a 95 % interval"""
    ea = (dd.y - expit(K * sa / 400.0)) ** 2; eb = (dd.y - expit(K * sb / 400.0)) ** 2
    u, inv = np.unique(dd.grp, return_inverse=True)
    A = np.bincount(inv, weights=ea - eb); N = np.bincount(inv).astype(float)
    rng = np.random.default_rng(seed); ms = []
    for _ in range(nb):
        i = rng.integers(0, len(u), len(u)); ms.append(A[i].sum() / N[i].sum())
    return float(A.sum() / N.sum()), float(np.percentile(ms, 2.5)), float(np.percentile(ms, 97.5))


s_on = tune.scores(val, v0); s_off = s_on - val.off_po
for name, sel in (("all", np.ones(val.n, bool)), ("tag", tagged(val)), ("none", ~tagged(val))):
    if not sel.any():
        continue
    sub = val.subset(np.where(sel)[0])
    m, lo, hi = boot(sub, s_on[sel], s_off[sel], K0, a.boot, a.seed)
    print(f"validation {name:4s}: loss(with pairs) - loss(without pairs) at K={K0:.3f}: {m:+.6f}  95 % [{lo:+.6f}, {hi:+.6f}]  "
          f"({'pairs better' if hi < 0 else 'pairs worse' if lo > 0 else 'not distinguishable'}; {len(np.unique(sub.grp))} groups)")

print("\nalpha scan on the TRAIN set (eval = linear + alpha * pair part; K refitted for every alpha; 'tag' / 'none' = positions with / without a game= tag):")
print("alpha    mean|eval|      all loss     tag loss    none loss   K(all)")
lin = tune.scores(train, v0) - train.off_po
best = None
for al in (0.0, 0.25, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.35, 1.5, 1.75, 2.0):
    s = lin + al * train.off_po
    K = kfit(s, train.y)
    ls = [loss(s, train.y, K)]
    for sel in (tagged(train), ~tagged(train)):
        ls.append(loss(s[sel], train.y[sel], kfit(s[sel], train.y[sel])) if sel.any() else float("nan"))
    print(f"{al:5.2f}  {np.mean(np.abs(s)):9.1f}   {ls[0]:.6f}   {ls[1]:.6f}   {ls[2]:.6f}   {K:.3f}")
    if best is None or ls[0] < best[1]:
        best = (al, ls[0])
print(f"best alpha on the grid (all): {best[0]}")
