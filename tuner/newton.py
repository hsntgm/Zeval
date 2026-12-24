"""Second-order minimiser of the tuner's loss, shared by tune.py (--optimizer newton) and fit_ks2.py; rounding to integers (round_plane).

The loss  f(x) = mean (target - sigmoid(K * s(x) / 400))^2 + penalty  has the Gauss-Newton matrix  H = J' diag(h) J + penalty,
h = 2 (p (1 - p))^2 (K / 400)^2 / n,  with J = d s / d x, one row per position.  The parameters differ by a factor of 10^5 in how often they
occur, so H is badly conditioned: a first-order method and L-BFGS from a unit matrix need hundreds to thousands of passes over the data.
Here H is built once from a sample of the positions, factorised, and used as the start matrix of an L-BFGS iteration with the exact gradient
of all positions: five to ten passes to the same minimum.  The sample only shapes the steps; it does not move the minimum."""
import numpy as np
import scipy.linalg as sl
import scipy.sparse as sp

SAMPLE = 300000                 # positions that H is built from


def sample_rows(n, nmax=SAMPLE, seed=0):
    return np.arange(n) if n <= nmax else np.sort(np.random.default_rng(seed).choice(n, nmax, replace=False))


def gram(Z, D, h):
    """J' diag(h) J for J = [Z | D]: Z sparse (csr), D dense (n x m, m may be 0)"""
    A = (Z.T @ (sp.diags(h) @ Z)).toarray()
    if D.shape[1] == 0:
        return A
    hD = h[:, None] * D
    B = np.asarray(Z.T @ hD)
    return np.block([[A, B], [B.T, D.T @ hD]])


def minimize(fg, hess, x0, maxiter=60, tol=1e-12, log=None, rebuild=()):
    """fg(x) -> (f, gradient); hess(x) -> Gauss-Newton matrix including the penalty; rebuild = iterations that build it again.
    Stops when the predicted decrease of a step falls below tol.  Returns (x, f, iterations)"""
    x = x0.copy(); f, g = fg(x); S, Y = [], []; cf = None; k = 0
    for k in range(1, maxiter + 1):
        if cf is None or k in rebuild:
            H = hess(x)
            # a parameter without data and without penalty, and directions that no data tells apart, have a zero pivot
            H[np.diag_indices_from(H)] += 1e-9 * np.mean(np.diag(H)) + 1e-300
            cf = sl.cho_factor(H, lower=True, overwrite_a=True); S, Y = [], []
        q = g.copy(); al = []
        for s, y in zip(reversed(S), reversed(Y)):
            a = (s @ q) / (y @ s); al.append(a); q -= a * y
        z = sl.cho_solve(cf, q)
        for (s, y), a in zip(zip(S, Y), reversed(al)):
            z += s * (a - (y @ z) / (y @ s))
        dec = float(g @ z); t = 1.0
        while True:
            xn = x - t * z; fn, gn = fg(xn)
            if fn <= f - 1e-4 * t * dec or t < 1e-6:
                break
            t *= 0.5
        if fn > f:                                              # no descent left at this precision
            break
        s, y = xn - x, gn - g
        if s @ y > 0:
            S.append(s); Y.append(y)
        x, f, g = xn, fn, gn
        if log: log(k, f, dec, t)
        if 0.5 * dec < tol:
            break
    return x, f, k


def round_plane(x, H, sweeps=50):
    """integers z near x with a small  (z - x)' H (z - x),  H = the matrix of the loss at its minimum x.  Rounding each value alone ignores that the
    errors of values with large counts add up; here the values are fixed one after the other, the most sensitive one first, and each next one is
    rounded around the point that makes up best for the errors made so far (nearest plane).  Then single steps of +-1 while one of them helps.
    Never worse in this measure than rounding each value alone.  Returns z"""
    n = len(x); H = H.copy(); H[np.diag_indices(n)] += 1e-9 * np.mean(np.diag(H)) + 1e-300
    o = np.argsort(np.diag(H), kind="stable")                    # the last one is fixed first
    R = sl.cholesky(H[np.ix_(o, o)], lower=False); y = x[o]; e = np.zeros(n)
    for i in range(n - 1, -1, -1):
        c = y[i] - (R[i, i + 1:] @ e[i + 1:]) / R[i, i]
        e[i] = np.rint(c) - y[i]
    z = np.empty(n); z[o] = np.rint(y + e)
    cost = lambda q: float((q - x) @ (H @ (q - x)))
    if cost(np.rint(x)) < cost(z): z = np.rint(x)
    d = np.diag(H); g = H @ (z - x)
    for _ in range(sweeps * n):
        gain = d - 2.0 * np.abs(g); i = int(np.argmin(gain))     # change of the cost of the best +-1 step of every value
        if gain[i] >= -1e-12 * d[i]: break
        s = -np.sign(g[i]); z[i] += s; g += s * H[:, i]
    return z
