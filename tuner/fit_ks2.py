#!/usr/bin/env python3
"""Fit the constants of the king safety core (KS2_* of src/eval.asm, EV_KS2) to the labels of a feature set.

The danger of a king is linear in its weights and enters the score as danger^2 and danger, so its derivative is known in closed form.  With
D = inputs . weights + (mobility difference) * MOBS, counted where D > KS2_TH:
    mg = MGS D^2 / 4096 + FA * flank units + PLFMG * (flank without pawns) + SMGS * own shelter,      dmg / dw = 2 MGS D / 4096 * input
    eg = EGS D / 16 + PLFEG * (flank without pawns) + SEGS * own shelter - KPD * (king-pawn distance)
The constants are fitted alone (the tables stay), or together with parameters of tune.py (--with): then the mobility values also feel their part of the
danger, and a constant is not blamed for what a table should carry.  KS2_MGS stays fixed: a common factor on all weights does the same.
Minimiser: tuner/newton.py.  The fitted constants are rounded and their loss is measured again on the validation games.

usage: python3 tuner/extract.py d.npz DATA.epd --ks2-inputs
       python3 tuner/fit_ks2.py d.npz [--with pst,bp,full] [--prior 100] [--table-prior 300] [--k-phase] [--val 0.1] [--seed 1] [--out ks2.json]
       python3 tuner/fit_ks2.py --selftest
--k-phase: K = a + b * phase instead of one number (labels made from another engine's evaluation have a slope that depends on the phase).
Output: the constants, the change of the validation loss with a 95 % interval over the games, and the NASMFLAGS for a test build.  A lower loss is a
reason for a match, not a result: a fit of the tables with a clearly lower loss has lost Elo (tuner/README.md, step 5).
With --with, the tables that belong to the constants are not written: build the constants, extract again, run tune.py."""
import argparse, json, os, sys, time
import numpy as np
import scipy.sparse as sp
from scipy.optimize import minimize
from scipy.special import expit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ks2, model, newton, tune
from model import NF, NPAR, TEMPO_IDX

NW = len(ks2.INPUTS)
NAMES = ks2.INPUTS + ("MOBS", "EGS", "FA", "PLFMG", "SMGS", "PLFEG", "SEGS", "KPD")
# the size of a change that costs as much prior as 20 cp of a table entry (at least the start value itself)
UNIT = np.array([30, 30, 30, 30, 60, 60, 100, 100, 100, 100, 30, 30, .5, 10, 300, 60, 1, 60, .1, .1, .1, 2, .03, 10, .1, 1.0])
EGS_MIN = 8                     # KS2_EGS also scales KS2_PLFEG and KS2_KPD, so it cannot be 0


def to_float(c):
    """KS2_* integers -> the fitted vector: weights in danger units, the rest in cp"""
    M, e = c["MGS"] / 256, c["EGS"] / 256
    w = [float(c[n]) for n in ks2.INPUTS]
    w[NW - 6] /= 1 << ks2.K["FA2SH"]; w[NW - 2] /= 8
    return np.array(w + [c["MOBS"] / 16, e, c["FA"] * M, c["PLFMG"] * M, c["SMGS"] / 256, c["PLFEG"] * e, c["SEGS"] / 256, c["KPD"] * e])


def to_int(u, c0):
    """the inverse with rounding; MGS and TH stay those of c0"""
    u = u.copy(); u[NW - 6] *= 1 << ks2.K["FA2SH"]; u[NW - 2] *= 8
    c = dict(c0); c.update({n: int(round(x)) for n, x in zip(ks2.INPUTS, u)})
    M = c0["MGS"] / 256; c["MOBS"] = int(round(16 * u[NW])); c["EGS"] = max(EGS_MIN, int(round(256 * u[NW + 1]))); e = c["EGS"] / 256
    for n, x, s in zip(NAMES[NW + 2:], u[NW + 2:], (1 / M, 1 / M, 256, 1 / e, 256, 1 / e)):
        c[n] = int(round(x * s))
    return c


class Fit:
    """x = [free parameters of tune.py | the 26 constants (fit_u)]"""
    def __init__(self, d, C, K, free, fit_u, u0, v0, c0):
        self.d, self.K, self.free, self.fit_u = d, np.broadcast_to(np.asarray(K, float), (d.n,)), np.where(free)[0], fit_u
        self.v0, self.u0, self.M, self.TH = v0, u0, c0["MGS"] / 256, c0["TH"]
        C = C.astype(np.float32); self.W, self.B = C[:, :NW], C[:, ks2.NIN:ks2.NIN + NW]; self.L = C[:, NW:ks2.NIN] - C[:, ks2.NIN + NW:]
        sfx = "_pins" if model.CFG.get("EV_PINS") else ""
        self.ml, self.mh = model.term_range("mob_n" + sfx)[0], model.term_range("mob_q" + sfx)[1]
        self.Xm = d.X[:, self.ml:self.mh].tocsr(); self.nt = len(self.free); self.pen = np.zeros(self.nt + (26 if fit_u else 0)); self.xs = self.x0()

    def x0(self): return np.r_[self.v0[self.free], self.u0] if self.fit_u else self.v0[self.free].copy()

    def split(self, x):
        v = self.v0.copy(); v[self.free] = x[:self.nt]
        return v, (x[self.nt:] if self.fit_u else self.u0)

    def score(self, x):
        """White's view of the evaluation in cp, and what the derivatives need"""
        d = self.d; v, u = self.split(x); A = d.X @ np.stack([v[:NF], v[NF:2 * NF]], 1); L = self.L
        m = self.Xm @ v[self.ml:self.mh]
        a, b = self.W @ u[:NW] + u[NW] * m, self.B @ u[:NW] - u[NW] * m
        ia, ib = a > self.TH, b > self.TH; a, b = a * ia, b * ib
        g = (a - b) / 16
        mg = A[:, 0] + self.M * (a * a - b * b) / 4096 + L[:, 0] * u[NW + 2] + L[:, 1] * u[NW + 3] + L[:, 2] * u[NW + 4]
        eg = A[:, 1] + u[NW + 1] * g + L[:, 1] * u[NW + 5] + L[:, 3] * u[NW + 6] + L[:, 4] * u[NW + 7]
        return d.mgw * mg + d.egw * eg + d.stm * v[TEMPO_IDX] + d.off_po, (m, a, b, ia, ib, g, u)

    def jac(self, c, r=slice(None)):
        """d score / d constants (rows x 26), and the extra weight of the mg mobility columns through the danger"""
        m, a, b, ia, ib, g, u = c; d = self.d; mw, ew, L = d.mgw[r], d.egw[r], self.L[r]
        fa = mw * self.M * 2 / 4096 * a[r] + ew * u[NW + 1] / 16 * ia[r]; fb = mw * self.M * 2 / 4096 * b[r] + ew * u[NW + 1] / 16 * ib[r]
        J = np.empty((len(mw), 26)); J[:, :NW] = fa[:, None] * self.W[r] - fb[:, None] * self.B[r]; J[:, NW] = (fa + fb) * m[r]; J[:, NW + 1] = ew * g[r]
        for k, (w, i) in enumerate(((mw, 0), (mw, 1), (mw, 2), (ew, 1), (ew, 3), (ew, 4))): J[:, NW + 2 + k] = w * L[:, i]
        return J, (fa + fb) * u[NW]

    def __call__(self, x):
        d = self.d; s, c = self.score(x); p = expit(self.K * s / 400); e = p - d.y; r = 2 * e * p * (1 - p) * self.K / 400 / d.n
        G = d.X.T @ np.stack([r * d.mgw, r * d.egw], 1); g = np.empty(NPAR); g[:NF] = G[:, 0]; g[NF:2 * NF] = G[:, 1]; g[TEMPO_IDX] = r @ d.stm
        J, ex = self.jac(c); g[self.ml:self.mh] += self.Xm.T @ (r * ex); g = g[self.free]
        if self.fit_u: g = np.r_[g, r @ J]
        q = x - self.xs
        return float(np.mean(e * e) + self.pen @ (q * q)), g + 2 * self.pen * q

    def gauss_newton(self, x):
        d = self.d; s, c = self.score(x); r = newton.sample_rows(d.n); p = expit(self.K * s / 400)[r]; h = 2 * (p * (1 - p) * self.K[r] / 400) ** 2 / len(r)
        J, ex = self.jac(c, r); X = d.X[r].tocsc(); mg = self.free[self.free < NF]; eg = self.free[(self.free >= NF) & (self.free < 2 * NF)] - NF
        w = sp.diags(d.mgw[r]) @ X[:, mg]; k = np.where((mg >= self.ml) & (mg < self.mh))[0]
        if len(k):
            w = w + (sp.diags(ex) @ X[:, mg[k]]) @ sp.csc_matrix((np.ones(len(k)), (np.arange(len(k)), k)), shape=(len(k), len(mg)))
        D = [d.stm[r][:, None]] if (self.free == TEMPO_IDX).any() else []
        D = np.hstack(D + ([J] if self.fit_u else []) + [np.zeros((len(r), 0))])
        H = newton.gram(sp.hstack([w, sp.diags(d.egw[r]) @ X[:, eg]]).tocsr(), D, h); H[np.diag_indices_from(H)] += 2 * self.pen
        return H

    def errors(self, x): return (self.d.y - expit(self.K * self.score(x)[0] / 400)) ** 2


def fit_k_phase(y, s, ph):
    """K = a + b * phase, least squares"""
    r = minimize(lambda z: 1e4 * np.mean((y - expit((z[0] + z[1] * ph) * s / 400)) ** 2), [2.5, 0.0], method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-7})
    return r.x


def solve(P, log=None):
    """one rebuild of the matrix: the danger term is not linear in the constants.  The loss has small steps where a danger crosses KS2_TH, so the
    last digits never settle; the tolerance stays above them"""
    return newton.minimize(P, P.gauss_newton, P.x0(), tol=1e-7, log=log, rebuild=(4,) if P.fit_u else ())


def selftest():
    """gradient against finite differences, and a planted set of constants found again from labels without noise; exit code 1 on a failure"""
    import random, chess, extract
    rnd = random.Random(5); fens = []
    while len(fens) < 4000:
        b = chess.Board()
        for _ in range(rnd.randint(12, 90)):
            l = list(b.legal_moves)
            if not l: break
            b.push(rnd.choice(l))
        if len(b.piece_map()) >= 6 and not b.is_check() and any(b.legal_moves): fens.append(b.fen())
    acc = extract.Acc(ks2in=True)
    for i, f in enumerate(fens): acc.add(f, 0.5, float("nan"), i)
    z = acc.arrays(); n = len(z["y"]); c0 = dict(ks2.K); v0, _ = model.initial_flat(); u0 = to_float(c0); ok = True
    X = sp.csr_matrix((z["data"].astype(float), z["indices"].astype(np.int32), np.r_[0, np.cumsum(z["lens"])]), shape=(n, NF))
    d = tune.Data(X, np.minimum(z["phase"], 24) / 24.0, z["stm"].astype(float), z["y"].astype(float), z["cp"], z["group"], z["sf"], (z["ks2mg"], z["ks2eg"]), (z["pmg"], z["peg"]))
    def check(c, msg):
        nonlocal ok
        print(("PASS " if c else "FAIL ") + msg); ok = ok and bool(c)
    check(to_int(u0, c0) == c0, "constants -> vector -> constants")
    P = Fit(d, z["ks2in"], 2.5, model.group_mask("mob_pins,n,tempo"), True, u0, v0, c0); s, _ = P.score(P.x0()); e = np.abs(s - tune.scores(d, v0)).max()
    check(e < 3.0, f"score with the inputs == score with the stored offset (largest difference {e:.2f} cp: the integer shifts)")
    rng = np.random.default_rng(2); d.y = rng.integers(0, 3, n) / 2.0; P.TH = -1e9                 # without the threshold the loss is smooth
    x = P.x0() * (1 + 0.05 * rng.normal(size=len(P.xs))); P.pen[:] = 1e-9; g = P(x)[1]; worst = 0.0
    for i in list(rng.choice(P.nt, 15, replace=False)) + list(range(P.nt, len(x))):
        h = 1e-4 * max(1.0, abs(x[i])) if i < P.nt else 1e-4 * max(0.05, abs(x[i])); a, b = x.copy(), x.copy(); a[i] += h; b[i] -= h
        num = (P(a)[0] - P(b)[0]) / (2 * h); worst = max(worst, abs(num - g[i]) / max(abs(num), abs(g[i]), 1e-9))
    check(worst < 1e-4, f"gradient == finite differences (worst relative error {worst:.1e})")
    P = Fit(d, z["ks2in"], 2.5, np.zeros(NPAR, bool), True, u0, v0, c0); t = u0 * (1 + 0.3 * rng.uniform(-1, 1, 26)); d.y = expit(2.5 * P.score(t)[0] / 400)
    P.pen[:] = 1e-16; f0 = P(P.x0())[0]; x, f, it = solve(P)
    check(f < 1e-3 * f0, f"planted constants: loss {f0:.2e} -> {f:.2e} in {it} steps")
    print("fit_ks2 selftest", "PASSED" if ok else "FAILED"); sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data", nargs="?"); ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--with", dest="free", default="", help="parameters of tune.py (--free syntax) that are fitted together with the constants")
    ap.add_argument("--prior", type=float, default=100.0, help="pseudo-observations that hold each constant near its start value")
    ap.add_argument("--table-prior", type=float, default=300.0); ap.add_argument("--k-phase", action="store_true")
    ap.add_argument("--val", type=float, default=0.1); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--out", default="")
    a = ap.parse_args()
    if a.selftest: selftest()
    if not a.data: ap.error("DATA.npz is needed (or --selftest)")
    d = tune.load(a.data, np.float64); z = np.load(a.data)
    if "ks2in" not in z.files: raise SystemExit(f"{a.data}: no king safety inputs - extract with tuner/extract.py --ks2-inputs")
    C = z["ks2in"]; iv = tune.val_rows(d.grp, a.val, a.seed); tr, va = d.subset(np.where(~iv)[0]), d.subset(np.where(iv)[0]); Ct, Cv = C[~iv], C[iv]
    v0, _ = model.initial_flat(); c0 = dict(ks2.K); u0 = to_float(c0); free = model.group_mask(a.free) if a.free else np.zeros(NPAR, bool)
    s0 = Fit(tr, Ct, 1.0, free, True, u0, v0, c0).score(np.r_[v0[free], u0])[0]
    if a.k_phase:
        k = fit_k_phase(tr.y, s0, tr.ph); Kt, Kv, km = k[0] + k[1] * tr.ph, k[0] + k[1] * va.ph, k[0] + k[1] * float(tr.ph.mean()); print(f"K = {k[0]:.3f} {k[1]:+.3f} * phase")
    else:
        Kt = Kv = km = tune.fit_k(tr, s0); print(f"K = {km:.4f}")
    P = Fit(tr, Ct, Kt, free, True, u0, v0, c0); one = tune.prior_curvature(tr, s0, km, 1.0) / (2 * tr.n)
    P.pen = np.r_[np.full(P.nt, one * a.table_prior), one * a.prior * (20 / np.maximum(np.abs(u0), UNIT)) ** 2]; t0 = time.time()
    x, f, it = solve(P, lambda k, f, dec, t: print(f"  step {k:2d}  objective {f:.9f}  [{time.time() - t0:.0f}s]", flush=True))
    c = to_int(x[P.nt:], c0); V = Fit(va, Cv, Kv, free, True, u0, v0, c0); e0 = V.errors(V.x0()); e1 = V.errors(np.r_[x[:P.nt], to_float(c)])
    _, inv = np.unique(va.grp, return_inverse=True); m, lo, hi = tune.paired_ci(np.bincount(inv, weights=e1 - e0), np.bincount(inv).astype(float), seed=a.seed)
    print("\nconstant    start  fitted"); [print(f"KS2_{n:7s} {c0[n]:6d}  {c[n]:6d}") for n in NAMES]
    print(f"validation loss {e0.mean():.6f} -> {e1.mean():.6f}  ({m:+.6f}, 95 % [{lo:+.6f}, {hi:+.6f}], {inv.max() + 1} games)" + (f"; with the refitted {a.free}" if a.free else ""))
    print(f"mean|eval| {np.abs(s0).mean():.1f} -> {np.abs(P.score(np.r_[x[:P.nt], to_float(c)])[0]).mean():.1f} cp")
    print('NASMFLAGS="' + " ".join(f"-DKS2_{n}={c[n]}" for n in NAMES if c[n] != c0[n]) + '"')
    if a.out: json.dump({n: c[n] for n in NAMES}, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
