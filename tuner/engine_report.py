#!/usr/bin/env python3
"""Compare the static evaluation of engines on labelled positions (tuner/labelled.py), against the label and the game result.

Every engine gets its own logistic curve (a slope that depends on the game phase, and a tempo), so a change of scale alone has no effect.  Printed: the
loss (cross-entropy above the entropy of the label), the change from the first engine with a 95 % interval over the games, and mean|eval|.
Use positions that no fit has used.  The report can reject a fit; Elo comes from games.

usage: python3 tuner/engine_report.py --engines BASE NEW [NEW ..] --data FILE [FILE ..] [--phases] [--val-only] [--threads 2]
  --phases    the change per game phase
  --val-only  only the validation games of the data"""
import argparse, os, sys
import numpy as np
from scipy.special import expit, xlogy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import labelled


def loss(e, ph, stm, y):
    """cross-entropy per position after the best curve: slope = 3 numbers over the phase, tempo = 2"""
    X = np.stack([e * (1 - ph) ** 2, e * 2 * ph * (1 - ph), e * ph ** 2, 50 * stm * ph, 50 * stm * (1 - ph)], 1) / 100; w = np.zeros(5)
    for _ in range(25):
        p = expit(X @ w); s = np.linalg.solve((X * (p * (1 - p))[:, None]).T @ X + 1e-9 * np.eye(5), X.T @ (p - y)); w -= s
        if np.abs(s).max() < 1e-9: break
    p = np.clip(expit(X @ w), 1e-9, 1 - 1e-9)
    return -(xlogy(y, p) + xlogy(1 - y, 1 - p))


def change(a, b, game, seed=1, n=400):
    """mean of b - a and its 95 % interval (games resampled)"""
    _, i = np.unique(game, return_inverse=True); d, c = np.bincount(i, b - a), np.bincount(i); w = np.random.default_rng(seed).poisson(1, (n, len(c)))
    return d.sum() / c.sum(), np.percentile((w @ d) / (w @ c), [2.5, 97.5])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engines", nargs="+", required=True); ap.add_argument("--data", nargs="+", required=True); ap.add_argument("--phases", action="store_true")
    ap.add_argument("--val-only", action="store_true"); ap.add_argument("--threads", type=int, default=2)
    a = ap.parse_args()
    for e in a.engines: labelled.need_engine(e)
    labelled.need_files(*a.data)
    for spec in a.data:
        d = labelled.load(spec); m = d.val if a.val_only else np.ones(len(d.y), bool); E = [labelled.evals(e, d, a.threads)[m] for e in a.engines]
        ph, stm, game = d.ph[m].astype(float), d.stm[m].astype(float), d.game[m]
        print(f"\n{spec}: {m.sum()} positions, {len(np.unique(game))} games")
        for name, y in (("label", d.y[m].astype(float)), ("result", d.result[m])):
            k = ~np.isnan(y)
            if name == "result" and np.array_equal(y[k], d.y[m][k]): continue               # the labels are the results
            if k.sum() < 1000: print(f"  {name}: {k.sum()} positions, at least 1000 are needed"); continue
            floor = -(xlogy(y[k], y[k]) + xlogy(1 - y[k], 1 - y[k])).mean(); base = None
            for e, v in zip(a.engines, E):
                l = loss(v[k], ph[k], stm[k], y[k]); s = f"  {name:6s} {os.path.basename(e):24s} loss {l.mean() - floor:.6f}  mean|eval| {np.abs(v).mean():6.1f}"
                if base is None: base = l
                else:
                    r = 100 / (base.mean() - floor); c, (lo, hi) = change(base, l, game[k]); s += f"  change {c * r:+.2f} %  [{lo * r:+.2f}, {hi * r:+.2f}]  " + ("better" if hi < 0 else "WORSE" if lo > 0 else "no difference")
                    if a.phases:
                        for p0, p1 in ((0, .2), (.2, .45), (.45, .7), (.7, 1.01)):
                            q = (ph[k] >= p0) & (ph[k] < p1)
                            if q.sum(): s += f"\n         phase {p0:.2f} - {min(p1, 1):.2f}  {q.sum():8d} positions  change of the loss {(l - base)[q].mean():+.6f}"
                print(s, flush=True)


if __name__ == "__main__":
    main()
