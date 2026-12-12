#!/usr/bin/env python3
"""Is there a signal for pawn-pawn pair values in the data?  An offline check before any engine code (docs/README.md, section 2.5).

The piece-pair table of EV_PAIRS leaves pawn-pawn pairs out, and its key (relative position only) cannot hold them: two enemy pawns would
cancel.  This report fits a pawn-pair table WITH the rank of the pawn on top of the current evaluation and measures what it adds:

  slot = ((enemy * 2 + |df|) * 7 + (r - 1)) * 7 + (dr + 3)        196 slots, each with an mg and an eg value
    for every pawn of a side (seen from that side: r = its rank 1..6 counted from the side's 2nd rank), and every pawn within one file
    (df -1, 0, +1) and three ranks (dr -3 .. +3) of it; enemy = the other pawn belongs to the opponent.  A pair of own pawns is counted once
    (from the pawn on the lower file, or on the same file from the lower one); an enemy pair is counted from each side's pawn.
    Value for White = sum over White's pawns - sum over Black's pawns (Black seen on the mirrored board), tapered like every other term.

Fits on the training games, with the current evaluation as a fixed offset (K fixed), and reports on the validation games:
  A  the four pawn-structure terms of the model (doubled, isolated, supported, phalanx) refitted alone  (control)
  B  the pawn-pair table of layout 1 alone,  C  with the pawn terms:  the gain of layout 1 beyond the current terms is C - A
  D  the pawn-pair table of layout 2 alone,  E  with the pawn terms:  the gain of layout 2 beyond the current terms is E - A
Layout 2 (942 slots, see slot2_own / slot2_enemy) takes every pawn pair of the board: file difference 0, 1, 2 or more, the ranks of both
pawns and the file (folded by the left-right mirror), the shape of the pawn-pair input of large evaluation networks.
with a paired bootstrap over games for each, for all validation positions and for each source file apart.

Data: an .npz from tuner/extract.py --pawns (the pawn bitboards are needed), extracted with the switches of the engine.
usage: python3 tuner/pp_report.py DATA.npz [--layout both] [--val 0.05] [--seed 1] [--max-n 2000000] [--l2 1.0] [--boot 400] [--out pp.json]
       python3 tuner/pp_report.py --selftest          (the vectorised features against the plain definition, no data needed)
Reading it: a gain C - A (or E - A) that is negative with an interval that excludes 0, on the own games as well as on the other sources, is a signal worth
an engine term (for scale: the E33 retune moved the validation loss by -0.00073).  Soft labels (a reference engine's evaluation) and game
results are different targets: read the sources apart.  A table that helps only the training games is over-fit:
raise --l2 or use more positions."""
import argparse, json, os, sys, time
import numpy as np
import scipy.sparse as sp
from scipy.optimize import minimize
from scipy.special import expit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model, tune

NS = 196
SCALE = 1e5                     # the loss is about 0.06 and its changes about 1e-5: scaled for the optimiser
FILE_A = np.uint64(0x0101010101010101)
FILE_H = np.uint64(0x8080808080808080)
RANK = [np.uint64(0xFF << (8 * r)) for r in range(8)]


def popcount(x):
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(x).astype(np.int16)
    b = x.view(np.uint8).reshape(-1, 8)
    return np.unpackbits(b, axis=1).sum(1).astype(np.int16)


def shift(bb, k):
    """bitboard moved by k squares (k > 0: towards h8); bits that leave the board are dropped"""
    return bb << np.uint64(k) if k > 0 else (bb >> np.uint64(-k) if k < 0 else bb)


def flip(bb):
    """vertical mirror (rank r -> 7 - r): Black's pawns seen as White's"""
    return bb.byteswap()


def slot(enemy, adf, r, dr):
    return ((enemy * 2 + adf) * 7 + (r - 1)) * 7 + (dr + 3)


def pp_side(own, opp, X, sign):
    """add sign * (pair counts of the pawns 'own', both bitboards seen from their owner) to X (n x 196, int16)"""
    for enemy, tgt in ((0, own), (1, opp)):
        for df in (-1, 0, 1):
            src = own & ~FILE_H if df == 1 else (own & ~FILE_A if df == -1 else own)   # the partner must be on the board
            for dr in range(-3, 4):
                if df == 0 and dr == 0:
                    continue
                if enemy == 0 and (df < 0 or (df == 0 and dr < 0)):
                    continue                                    # an own pair once
                m = src & shift(tgt, -(dr * 8 + df))            # own pawns with a partner at (df, dr)
                if not m.any():
                    continue
                for r in range(1, 7):
                    c = popcount(m & RANK[r])
                    if c.any():
                        X[:, slot(enemy, abs(df), r, dr)] += sign * c


def pp_features(wp, bp):
    X = np.zeros((len(wp), NS), np.int16)
    pp_side(wp, bp, X, 1)
    pp_side(flip(bp), flip(wp), X, -1)
    return X


def pp_reference(fen):
    """the same 196 counts by the plain definition (one pawn and one partner at a time): the check of pp_features (--selftest)"""
    board = {}; r = 7; f = 0
    for ch in fen.split()[0]:
        if ch == "/":
            r -= 1; f = 0
        elif ch.isdigit():
            f += int(ch)
        else:
            board[(f, r)] = ch; f += 1
    x = np.zeros(NS, int)
    for us, ch, sign in ((0, "P", 1), (1, "p", -1)):
        for (f, r), c in board.items():
            if c != ch:
                continue
            rb = r if us == 0 else 7 - r                        # the rank seen from the pawn's owner
            for (tf, tr), tc in board.items():
                if tc not in "Pp" or (tf, tr) == (f, r) or abs(tf - f) > 1 or abs(tr - r) > 3:
                    continue
                df = tf - f; dr = (tr if us == 0 else 7 - tr) - rb; enemy = int(tc != ch)
                if not enemy and (df < 0 or (df == 0 and dr < 0)):
                    continue
                x[slot(enemy, abs(df), rb, dr)] += sign
    return x


def selftest(n=3000, seed=1):
    """pp_features against pp_reference on random pawn placements; exit code 1 on a difference"""
    from extract import pawn_bitboards
    rng = np.random.default_rng(seed); fens = []
    for _ in range(n):
        k = int(rng.integers(0, 17)); sq = rng.choice(48, k, replace=False) + 8     # ranks 2..7
        rows = [["1"] * 8 for _ in range(8)]
        for i, q in enumerate(sq):
            rows[7 - q // 8][q % 8] = "P" if rng.integers(0, 2) else "p"
        fens.append("/".join("".join(x) for x in rows) + " w - -")
    W = np.array([pawn_bitboards(f)[0] for f in fens], np.uint64); B = np.array([pawn_bitboards(f)[1] for f in fens], np.uint64)
    X = pp_features(W, B)
    bad = [i for i, f in enumerate(fens) if not np.array_equal(X[i], pp_reference(f))]
    X2 = pp2_features(W, B).toarray()
    bad2 = [i for i, f in enumerate(fens) if not np.array_equal(X2[i], pp2_reference(f))]
    own, enemy = _pairs2()
    used = sorted({k for _, _, k in own + enemy})
    print(f"pp_report selftest: {n} random pawn placements, {len(bad)} differences (layout 1), {len(bad2)} differences (layout 2); "
          f"layout 2 uses {len(used)} of {NS2} slots" + (f" (first: {fens[(bad or bad2)[0]]})" if bad or bad2 else ""))
    sys.exit(1 if bad or bad2 or used != list(range(NS2)) else 0)


# ---- layout 2 ("full"): every pawn pair of the board, as the pawn-pair input of large evaluation networks; 942 slots
# r = rank index 0..5 (rank 2..7 seen from the side of the pair's owner); files folded by the left-right mirror
#   own pawns     df 0   edge distance 0..3 x unordered ranks (lo < hi)                      60
#                 df 1   file pair a-b, b-c, c-d (and mirrors) x ranks of both pawns        108
#                        file pair d-e (its own mirror) x unordered ranks                    21
#                 df 2   file pair a-c, b-d, c-e (and mirrors) x ranks of both pawns        108
#                 df 3+  unordered ranks                                                     21
#   enemy pawn    df 0   edge distance x own rank x enemy rank (not the same)              120
#                 df 1   file pair a-b, b-c, c-d x own pawn inner / outer x both ranks     216
#                        file pair d-e x both ranks                                          36
#                 df 2   file pair a-c, b-d, c-e x own pawn inner / outer x both ranks     216
#                 df 3+  both ranks                                                          36
NS2 = 942


def _tri(lo, hi, n=6, strict=True):
    """index of an unordered pair lo <= hi (lo < hi if strict) of 0..n-1"""
    if strict:
        return lo * (2 * n - lo - 1) // 2 + (hi - lo - 1)
    return lo * (2 * n - lo + 1) // 2 + (hi - lo)


def slot2_own(f1, r1, f2, r2):
    df = abs(f1 - f2)
    if df == 0:
        if r1 == r2:
            return -1
        return min(f1, 7 - f1) * 15 + _tri(min(r1, r2), max(r1, r2))
    if f1 > f2:
        f1, f2, r1, r2 = f2, f1, r2, r1
    if df == 1:
        if (f1, f2) == (3, 4):
            return 168 + _tri(min(r1, r2), max(r1, r2), strict=False)
        if f1 >= 4:
            f1, f2, r1, r2 = 7 - f2, 7 - f1, r2, r1
        return 60 + f1 * 36 + r1 * 6 + r2
    if df == 2:
        if f1 >= 3:
            f1, f2, r1, r2 = 7 - f2, 7 - f1, r2, r1
        return 189 + f1 * 36 + r1 * 6 + r2
    return 297 + _tri(min(r1, r2), max(r1, r2), strict=False)


def slot2_enemy(fo, ro, fe, re):
    df = abs(fo - fe)
    if df == 0:
        if ro == re:
            return -1
        return 318 + min(fo, 7 - fo) * 30 + ro * 5 + (re - 1 if re > ro else re)
    lo, hi = min(fo, fe), max(fo, fe)
    if df == 1 and (lo, hi) == (3, 4):
        return 438 + ro * 6 + re
    if df <= 2:
        if hi <= 3 or (df == 2 and lo <= 2 and hi <= 4 and lo + hi <= 6):
            pid, inner = lo, int(fo == hi)
        else:
            pid, inner = 7 - hi, int(fo == lo)
        return (474 if df == 1 else 690) + (pid * 2 + inner) * 36 + ro * 6 + re
    return 906 + ro * 6 + re


def _pairs2():
    """(square a, square b, slot) lists for own pairs (a < b) and own-enemy pairs, squares 0..47 = a2..h7 of the owner's view"""
    own, enemy = [], []
    for a in range(48):
        for b in range(48):
            fa, ra, fb, rb = a % 8, a // 8, b % 8, b // 8
            if a < b:
                own.append((a, b, slot2_own(fa, ra, fb, rb)))
            if a != b:
                e = slot2_enemy(fa, ra, fb, rb)
                if e >= 0:
                    enemy.append((a, b, e))
    return own, enemy


def pp2_features(wp, bp, chunk=100000):
    """layout 2 counts (White's pairs - Black's pairs, Black on the mirrored board) as a CSR matrix (n x 942, float32)"""
    own, enemy = _pairs2()
    sq = np.arange(8, 56, dtype=np.uint64)
    out = []
    for i in range(0, len(wp), chunk):
        w, b = wp[i:i + chunk], bp[i:i + chunk]
        W = ((w[:, None] >> sq) & np.uint64(1)).astype(bool)            # White's pawns, White's view
        B = ((flip(b)[:, None] >> sq) & np.uint64(1)).astype(bool)      # Black's pawns, Black's view
        Bw = ((b[:, None] >> sq) & np.uint64(1)).astype(bool)           # Black's pawns, White's view
        Wb = ((flip(w)[:, None] >> sq) & np.uint64(1)).astype(bool)     # White's pawns, Black's view
        X = np.zeros((len(w), NS2), np.int16)
        for a, c, k in own:
            X[:, k] += W[:, a] & W[:, c]
            X[:, k] -= B[:, a] & B[:, c]
        for a, c, k in enemy:
            X[:, k] += W[:, a] & Bw[:, c]                               # White's pawn a, Black's pawn c
            X[:, k] -= B[:, a] & Wb[:, c]                               # Black's pawn a, White's pawn c (Black's view)
        out.append(sp.csr_matrix(X.astype(np.float32)))
    return sp.vstack(out).tocsr()


def pp2_reference(fen):
    """layout 2 by the plain definition (one pair at a time): the check of pp2_features (--selftest)"""
    board = {}; r = 7; f = 0
    for ch in fen.split()[0]:
        if ch == "/":
            r -= 1; f = 0
        elif ch.isdigit():
            f += int(ch)
        else:
            board[(f, r)] = ch; f += 1
    x = np.zeros(NS2, int)
    pawns = [(f, r, c) for (f, r), c in board.items() if c in "Pp"]
    for us, ch, sign in ((0, "P", 1), (1, "p", -1)):
        rel = lambda rr: (rr if us == 0 else 7 - rr) - 1
        mine = [(f, rel(r)) for f, r, c in pawns if c == ch]
        theirs = [(f, rel(r)) for f, r, c in pawns if c != ch]
        for i in range(len(mine)):
            for j in range(i + 1, len(mine)):
                (f1, r1), (f2, r2) = mine[i], mine[j]
                k = slot2_own(f1, r1, f2, r2)
                if k >= 0:
                    x[k] += sign
        for fo, ro in mine:
            for fe, re in theirs:
                k = slot2_enemy(fo, ro, fe, re)
                if k >= 0:
                    x[k] += sign
    return x


_DESC2 = {}


def describe2(i):
    if not _DESC2:
        own, enemy = _pairs2()
        for a, b, k in own + enemy:
            if k not in _DESC2:
                rel = "own  " if (a, b, k) in own else "enemy"
                _DESC2[k] = f"{rel} {'abcdefgh'[a % 8]}{a // 8 + 2}-{'abcdefgh'[b % 8]}{b // 8 + 2}" + (" (df 3+)" if abs(a % 8 - b % 8) >= 3 else "")
    return _DESC2.get(i, f"slot {i}")


def describe(i):
    dr = i % 7 - 3; r = (i // 7) % 7 + 1; adf = (i // 49) % 2; enemy = i // 98
    return f"{'enemy' if enemy else 'own  '} |df| {adf} rank {r + 1} dr {dr:+d}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data", nargs="?"); ap.add_argument("--selftest", action="store_true", help="check the vectorised features against the plain definition")
    ap.add_argument("--val", type=float, default=0.05); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-n", type=int, default=2000000, help="use at most this many positions (whole games, seeded; 0 = all)")
    ap.add_argument("--l2", type=float, default=1.0, help="L2 weight: penalty = l2 * sum((w / 100)^2) / training positions")
    ap.add_argument("--k", type=float, default=0.0, help="K of the logistic (default: fitted on the training games with the current eval)")
    ap.add_argument("--boot", type=int, default=400); ap.add_argument("--iters", type=int, default=300); ap.add_argument("--out", default="")
    ap.add_argument("--layout", choices=("1", "2", "both"), default="both", help="1: 196 slots (file difference 0 / 1, rank and rank difference); "
                    "2: 942 slots (every pawn pair, both ranks, file difference 0 / 1 / 2 / 3+, files folded); default both")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    if not a.data:
        ap.error("DATA.npz is needed (or --selftest)")
    t0 = time.time()
    z = np.load(a.data)
    if "wpawn" not in z.files:
        raise SystemExit(f"{a.data}: no pawn bitboards - extract with tuner/extract.py --pawns")
    d = tune.load(a.data, np.float32)
    wp, bp = z["wpawn"].astype(np.uint64), z["bpawn"].astype(np.uint64)
    if "src" in z.files:                                        # the source file of each position (extract.py --pawns)
        src = z["src"].astype(np.int64); names = [str(x) for x in z["src_names"]]
    else:                                                       # older file: self-play game= groups against the rest
        src = (z["group"] < (1 << 62)).astype(np.int64); names = ["game= groups", "other"]
    if a.max_n and d.n > a.max_n:                               # whole games, seeded
        u, inv = np.unique(d.grp, return_inverse=True)
        keep = np.random.default_rng(a.seed).permutation(len(u))[: max(1, int(len(u) * a.max_n / d.n))]
        sel = np.where(np.isin(inv, keep))[0]
        d = d.subset(sel); wp, bp, src = wp[sel], bp[sel], src[sel]
    print(f"{a.data}: {d.n} positions, evaluation switches {model.cfg_text()}  [{time.time() - t0:.0f}s]", flush=True)
    Ps = Ps2 = None
    if a.layout in ("1", "both"):
        P = pp_features(wp, bp)
        print(f"layout 1 features: {int((P != 0).sum()) / d.n:.1f} non-zero slots per position  [{time.time() - t0:.0f}s]", flush=True)
        Ps = sp.csr_matrix(P.astype(np.float32)); del P
    if a.layout in ("2", "both"):
        Ps2 = pp2_features(wp, bp)
        print(f"layout 2 features: {Ps2.nnz / d.n:.1f} non-zero slots per position  [{time.time() - t0:.0f}s]", flush=True)
    v0, _ = model.initial_flat()
    s0 = tune.scores(d, v0)
    # the four pawn-structure terms of the model (control), as columns of the existing feature matrix
    cols = [model.EVP0 + model.TERM_OFS[n] for n in ("doubled", "isolated", "supported", "phalanx")]
    Q = d.X[:, cols].astype(np.float32).tocsr()
    tr_d, va_d = tune.split(d, a.val, a.seed)                   # the same games as tune.py
    isval = np.isin(d.grp, va_d.grp)
    tr, va = np.where(~isval)[0], np.where(isval)[0]
    K = a.k or tune.fit_k(tr_d, s0[tr])
    subsets = [("all", np.ones(d.n, bool))] + [(nm, src == i) for i, nm in enumerate(names) if (src == i).any()]
    print(f"train {len(tr)}  val {len(va)}   K {K:.4f}   sources: " + ", ".join(f"{nm} {int(m.sum())}" for nm, m in subsets[1:]), flush=True)
    y = d.y.astype(np.float64); mgw = d.mgw.astype(np.float64); egw = d.egw.astype(np.float64)

    def fit(M, name):
        """weights (mg | eg) of the columns of M on the training positions, everything else fixed"""
        Mt = M[tr]; nt = len(tr); nc = M.shape[1]
        st, yt, mw, ew = s0[tr].astype(np.float64), y[tr], mgw[tr], egw[tr]

        def f(w):
            s = st + mw * (Mt @ w[:nc]) + ew * (Mt @ w[nc:])
            p = expit(K * s / 400.0); e = p - yt
            loss = np.mean(e * e) + a.l2 * np.sum((w / 100.0) ** 2) / nt
            r = 2.0 * e * p * (1 - p) * (K / 400.0) / nt
            g = np.concatenate([Mt.T @ (r * mw), Mt.T @ (r * ew)]) + 2 * a.l2 * w / 1e4 / nt
            return SCALE * loss, SCALE * g                      # scaled: L-BFGS stops on absolute tolerances
        res = minimize(f, np.zeros(2 * nc), jac=True, method="L-BFGS-B", options={"maxiter": a.iters, "ftol": 1e-12, "gtol": 1e-9})
        w = res.x
        print(f"  {name}: {res.nit} iterations, train loss {res.fun / SCALE:.6f}  [{time.time() - t0:.0f}s]", flush=True)
        return w, mgw * (M @ w[:nc]) + egw * (M @ w[nc:])

    def report(name, add):
        s1 = s0 + add
        e0 = (y - expit(K * s0 / 400.0)) ** 2; e1 = (y - expit(K * s1 / 400.0)) ** 2
        out = []
        for sub, m in subsets:
            sel = va[m[va]]
            if len(sel) == 0:
                continue
            u, inv = np.unique(d.grp[sel], return_inverse=True)
            A = np.bincount(inv, weights=e1[sel] - e0[sel]); N = np.bincount(inv).astype(float)
            rng = np.random.default_rng(a.seed); bs = []
            for _ in range(a.boot):
                i = rng.integers(0, len(u), len(u)); bs.append(A[i].sum() / N[i].sum())
            lo, hi = np.percentile(bs, [2.5, 97.5])
            out.append((sub, len(sel), e0[sel].mean(), e1[sel].mean(), A.sum() / N.sum(), lo, hi))
            print(f"  {name:28s} {sub[:20]:20s} val {len(sel):8d}   loss {e0[sel].mean():.6f} -> {e1[sel].mean():.6f}   "
                  f"diff {A.sum() / N.sum():+.6f}  95 % [{lo:+.6f}, {hi:+.6f}]   mean|change| {np.mean(np.abs(add[sel])):.1f} cp", flush=True)
        return out

    print("\nvalidation (negative diff = better than the current evaluation):")
    res = {}
    wa, ca = fit(Q, "A pawn terms refitted")
    res["A"] = report("A pawn terms refitted", ca)
    out = {"K": K, "l2": a.l2, "n": int(d.n), "A": wa.tolist()}
    for lay, M, ns, desc, nb, nc in (("1", Ps, NS, describe, "B layout 1 pairs", "C layout 1 + pawn terms"),
                                     ("2", Ps2, NS2, describe2, "D layout 2 pairs", "E layout 2 + pawn terms")):
        if M is None:
            continue
        wb, cb = fit(M, nb)
        res[nb[0]] = report(nb, cb)
        wc, cc = fit(sp.hstack([M, Q]).tocsr(), nc)
        res[nc[0]] = report(nc, cc)
        print(f"\n  layout {lay}: gain beyond refitting the current pawn terms ({nc[0]} - A, all validation positions): "
              f"{res[nc[0]][0][4] - res['A'][0][4]:+.6f}")
        order = np.argsort(-(np.abs(wb[:ns]) + np.abs(wb[ns:])))
        print(f"  largest layout {lay} values ({nb[0]}; cp, mg / eg, for the side that owns the first pawn):")
        for i in order[:15]:
            print(f"    {desc(i):34s} {wb[i]:7.1f} {wb[ns + i]:7.1f}")
        out[f"layout{lay}"] = {"slots": [desc(i) for i in range(ns)], "mg": wb[:ns].tolist(), "eg": wb[ns:].tolist(), "with_terms": wc.tolist()}
    if a.out:
        out["report"] = res
        json.dump(out, open(a.out, "w"), indent=1)
        print(f"weights -> {a.out}")


if __name__ == "__main__":
    main()
