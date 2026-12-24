"""Integer search for the constants that tune.py cannot fit (fit_init.py, fit_scale.py).

Coordinate descent alone stops on a ridge: when two constants act against each other (a value per pawn and a constant bias), every single step
makes the loss worse although a step of both improves it.  search() alternates it with Levenberg-Marquardt steps, which move all constants
together: the derivatives of the residuals are central differences of the engine's integer arithmetic."""
import numpy as np


def descend(loss, c, names, limits, steps, eps=1e-10, rounds=30):
    """coordinate descent over integers; c = {name: value}, limits = {name: (lo, hi)}.  Returns (loss, c)"""
    best = loss(c)
    for _ in range(rounds):
        changed = False
        for n in names:
            lo, hi = limits[n]
            for st in steps:
                improved = True
                while improved:
                    improved = False
                    for d in (st, -st):
                        v = c[n] + d
                        if not lo <= v <= hi:
                            continue
                        t = dict(c); t[n] = v; l = loss(t)
                        if l < best - eps:
                            best, c, improved, changed = l, t, True, True
                            break
        if not changed:
            break
    return best, c


def joint_steps(resid, c, names, limits, delta=3, iters=25):
    """Levenberg-Marquardt over all constants; resid(c) = the residuals whose sum of squares is the loss.  Returns (loss, c), integers"""
    lo = np.array([limits[n][0] for n in names], float); hi = np.array([limits[n][1] for n in names], float)
    box = lambda x: {**c, **{n: int(v) for n, v in zip(names, np.rint(np.clip(x, lo, hi)))}}
    x = np.array([c[n] for n in names], float); r = resid(box(x)); best = float(r @ r); lam = 1e-3
    for _ in range(iters):
        J = np.empty((len(r), len(names)))
        for i in range(len(names)):
            a, b = x.copy(), x.copy(); a[i] = min(hi[i], np.rint(x[i]) + delta); b[i] = max(lo[i], np.rint(x[i]) - delta)
            J[:, i] = (resid(box(a)) - resid(box(b))) / (a[i] - b[i])
        A = J.T @ J; g = J.T @ r; D = np.diag(A) + 1e-12 * np.trace(A) + 1e-300; ok = False
        while lam < 1e6:
            xn = np.clip(x - np.linalg.solve(A + np.diag(lam * D), g), lo, hi)
            rn = resid(box(xn)); f = float(rn @ rn)
            if f < best - 1e-12:
                x, r, best, ok = np.rint(xn), rn, f, True; lam = max(lam / 5, 1e-6)
                break
            lam *= 5
        if not ok:
            break
    return best, box(x)


def search(resid, c, names, limits, steps, rounds=6, log=None):
    """coordinate descent and joint steps in turn until neither improves.  Returns (loss, c)"""
    loss = lambda k: (lambda r: float(r @ r))(resid(k))
    best, c = descend(loss, dict(c), names, limits, steps)
    if log: log("coordinate descent", best, c)
    for r in range(rounds):
        l, t = joint_steps(resid, c, names, limits)
        l, t = descend(loss, t, names, limits, steps)
        if log: log(f"joint steps {r + 1}", l, t)
        if l >= best - 1e-10:
            break
        best, c = l, t
    return best, c
