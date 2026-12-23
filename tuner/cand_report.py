#!/usr/bin/env python3
"""Is there a signal for an evaluation candidate in the data?  An offline check before any engine code (tuner/README.md, "Adding an evaluation term").

Like pp_report.py: the current evaluation (tables of src/eval.asm, the EV_KS2, EV_PAIRS and EV_KZONE offsets) is a fixed offset, K is fixed, and the
columns of a candidate are fitted on the training games alone; the report is the change of the loss on the validation games (negative = better
than the current evaluation) with a paired bootstrap over games, for all validation positions and for each source file apart.  A control
(the nearest columns the model has already, refitted alone) is reported next to it: the gain of the candidate beyond the control is the
number to read.

Candidates (--cand, several allowed; default: all that the data can give):
  closed:eth / cnt / ram / open   piece counts of N and R (--pieces NRBQ for more) by a closedness class 0 .. 8, 9 values per piece
        eth  = clamp((pawns + 3 * rammed pawns of White - 4 * open files) / 3, 0, 8)      cnt = pawns / 2     ram = rammed pawns     open = open files
        control: the piece counts alone (one value per piece)
  cand       pawn that becomes passed after one step and trades: no stopper left beyond the pawns it can capture and the pawns that capture its
        push square, and at least as many own pawns on its two side squares as enemy pawns capture the push square;  by rank 2 .. 6 and by
        "own supporters >= enemy capture threats" (12 values).  control: the passed-pawn and the pawn-structure terms of the model refitted
  siberia    a knight whose distance (king steps) to both kings is 4 or more: 4 values by distance 4, 5, 6, 7.  control: none
  group:NAME the columns of a model term group that is off by default (the extraction must have these switches on; their start values are
        taken out of the baseline): pbish, pminor, prook, pqueen, imbal, space, pawns2.  control: the piece counts of the pieces they concern (imbal: P N B R Q), pawns2: the pawn-structure terms refitted
        group:ppairs is a positive control: the pawn-pair values of the current evaluation are taken out of the baseline and fitted from zero,
        so it shows what a real gain looks like in this report (E34 measured 0.00054 for them)
  over       pieces (N B R Q) attacked exactly once and defended exactly once (any piece counts, kings and pawns too): 4 values by piece type.
        control: the threat terms of the model refitted
  all        every candidate above together (additivity)
Data: an .npz from tuner/extract.py --boards (the piece bitboards are needed), extracted with the switches of the groups that are tested.
usage: python3 tuner/cand_report.py DATA.npz [--cand closed:eth,cand,siberia,group:prook] [--val 0.2] [--seed 1] [--max-n 0] [--l2 1.0] [--boot 400] [--out c.json]
       python3 tuner/cand_report.py --selftest          (the vectorised features against the plain definition, no data needed)
Reading it: as in pp_report.py (the Texel loss is a screen, not a verdict: a gain whose interval excludes 0 on the own games and on the other
sources is a reason to write the term; for scale, the E34 pawn pairs gained 0.00054 here and +40 Elo in games, the E33 retune 0.00073 and +20)."""
import argparse, json, os, re, sys, time
import numpy as np
import scipy.sparse as sp
from scipy.optimize import minimize
from scipy.special import expit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model, tune
from pp_report import popcount, shift, flip

SCALE = 1e5
U = np.uint64
FILES = [U(0x0101010101010101) << U(f) for f in range(8)]
GROUPS = {"pbish": ("bishop_pawns", "long_diag", "bishop_outpost"),
          "pminor": ("reach_outpost", "minor_behind_pawn", "king_protector_n", "king_protector_b"),
          "prook": ("rook_closed", "trapped_rook", "rook_7th", "rooks_connected", "rook_behind_passer"),
          "pqueen": ("weak_queen",),
          "imbal": ("imb_ours", "imb_theirs"),
          "space": ("space",),
          "pawns2": ("backward", "weak_unopposed", "weak_lever", "connected", "blocked56"),
          "ppairs": ("ppairs",)}            # a positive control, not a candidate: the pawn pairs of the current evaluation, taken out of the baseline and fitted again
CANDIDATE_GROUPS = [g for g in GROUPS if g != "ppairs"]
GROUP_CONTROL = {"imbal": "PNBRQ", "pbish": "NB", "pminor": "NB", "prook": "R", "pqueen": "Q"}      # piece counts refitted alone; pawns2: CONTROL_CAND
CONTROL_THREAT = ("threat_pawn", "thr_minor", "thr_rook", "thr_king", "hanging", "weak_qprot", "restricted", "thr_safe_pawn", "thr_pawn_push",
                  "knight_on_queen", "slider_on_queen")
CONTROL_CAND = ("passed", "passed_file", "passed_free", "passed_free_def", "isolated", "doubled", "supported", "phalanx")
PIECE_IDX = {"P": 0, "N": 1, "B": 2, "R": 3, "Q": 4}          # row of the piece in boards: White P N B R Q K at 0..5, Black at 6..11


# ---------------------------------------------------------------------------------------------------------------- features
def closed_class(wp, bp, kind):
    """the closedness class 0 .. 8 of every position (the same for both sides)"""
    pawns = popcount(wp | bp).astype(np.int32)
    ram = popcount(wp & (bp >> U(8))).astype(np.int32)
    allp = wp | bp
    x = allp | (allp >> U(32)); x |= x >> U(16); x |= x >> U(8)
    openf = 8 - popcount(x & U(0xFF)).astype(np.int32)
    if kind == "eth":
        return np.clip((pawns + 3 * ram - 4 * openf) // 3, 0, 8)      # a negative index gives 0 whichever way it is divided
    if kind == "cnt":
        return np.minimum(pawns // 2, 8)
    if kind == "ram":
        return np.minimum(ram, 8)
    if kind == "open":
        return openf
    raise SystemExit(f"closedness class: eth, cnt, ram or open, not {kind}")


def piece_counts(B, letters):
    """(White - Black) count of each piece letter, n x len(letters), int16"""
    return np.stack([popcount(B[:, PIECE_IDX[c]]) - popcount(B[:, 6 + PIECE_IDX[c]]) for c in letters], 1).astype(np.int16)


def piece_counts_csr(B, letters):
    return sp.csr_matrix(piece_counts(B, letters).astype(np.float32))


def closed_features(B, kind, letters):
    n = len(B); cls = closed_class(B[:, 0], B[:, 6], kind); cnt = piece_counts(B, letters)
    rows, cols, vals = [], [], []
    for j in range(len(letters)):
        nz = np.nonzero(cnt[:, j])[0]
        rows.append(nz); cols.append(j * 9 + cls[nz]); vals.append(cnt[nz, j])
    M = sp.csr_matrix((np.concatenate(vals).astype(np.float32), (np.concatenate(rows), np.concatenate(cols))), shape=(n, 9 * len(letters)))
    C = sp.csr_matrix(cnt.astype(np.float32))
    return M, C


def _file_ok(sq, df):
    return 0 <= (sq & 7) + df < 8


def _sq_masks():
    """per square 8 .. 47 (ranks 2 .. 6): the passed-pawn mask, the capture squares of the pawn, of its push square, and the two square groups of the supporters"""
    out = {}
    for sq in range(8, 48):
        r, f = sq >> 3, sq & 7
        ahead = 0
        for rr in range(r + 1, 8):
            for ff in (f - 1, f, f + 1):
                if 0 <= ff < 8: ahead |= 1 << (rr * 8 + ff)
        att = sum(1 << (sq + 8 + d) for d in (-1, 1) if 0 <= f + d < 8)                     # squares the pawn captures
        pat = sum(1 << (sq + 16 + d) for d in (-1, 1) if 0 <= f + d < 8 and r + 2 < 8)       # squares the pushed pawn captures
        sup = sum(1 << (sq - 8 + d) for d in (-1, 1) if 0 <= f + d < 8)                      # own pawns that protect the pawn
        psup = sum(1 << (sq + d) for d in (-1, 1) if 0 <= f + d < 8)                          # own pawns that protect the push square
        out[sq] = tuple(U(x) for x in (ahead, att, pat, sup, psup))
    return out


MASKS = _sq_masks()


def cand_side(my, en, X, sign):
    """add sign * (candidate passers of 'my' pawns, both seen from their owner) to X (n x 12): column flag * 6 + (rank - 1) for rank 1 .. 5"""
    for sq in range(8, 48):
        idx = np.nonzero(my & U(1 << sq))[0]
        if not len(idx):
            continue
        ahead, att, pat, sup, psup = MASKS[sq]
        m, e = my[idx], en[idx]
        stoppers = e & ahead
        threats = e & att; pthreats = e & pat
        left = stoppers & ~threats & ~pthreats
        ok = (stoppers != 0) & (left == 0) & (popcount(m & psup) >= popcount(pthreats))
        flag = (popcount(m & sup) >= popcount(threats)).astype(np.int64)
        sel = np.nonzero(ok)[0]
        if len(sel):
            np.add.at(X, (idx[sel], flag[sel] * 6 + (sq >> 3) - 1), sign)


def cand_features(B):
    X = np.zeros((len(B), 12), np.int16)
    wp, bp = B[:, 0], B[:, 6]
    cand_side(wp, bp, X, 1)
    cand_side(flip(bp), flip(wp), X, -1)
    return sp.csr_matrix(X.astype(np.float32))


def _log2(x):
    """bit index of single-bit uint64 values (exact: powers of two are exact doubles)"""
    return np.log2(x.astype(np.float64)).astype(np.int64)


def siberia_side(kn, ok, ek, X, sign):
    wk, ek_ = _log2(ok), _log2(ek)
    for sq in range(64):
        idx = np.nonzero(kn & U(1 << sq))[0]
        if not len(idx):
            continue
        r, f = sq >> 3, sq & 7
        d1 = np.maximum(np.abs((wk[idx] >> 3) - r), np.abs((wk[idx] & 7) - f))
        d2 = np.maximum(np.abs((ek_[idx] >> 3) - r), np.abs((ek_[idx] & 7) - f))
        d = np.minimum(d1, d2)
        sel = np.nonzero(d >= 4)[0]
        if len(sel):
            np.add.at(X, (idx[sel], d[sel] - 4), sign)


def siberia_features(B):
    X = np.zeros((len(B), 4), np.int16)
    siberia_side(B[:, 1], B[:, 5], B[:, 11], X, 1)
    siberia_side(B[:, 7], B[:, 11], B[:, 5], X, -1)
    return sp.csr_matrix(X.astype(np.float32))


def _ray_tables():
    """per square: knight, king and pawn-attacker masks, and the 8 rays (N, NE, E, SE, S, SW, W, NW)"""
    KN, KG, PW, PB, RAY = [], [], [], [], []
    for sq in range(64):
        r, f = sq >> 3, sq & 7
        KN.append(U(sum(1 << (rr * 8 + ff) for rr, ff in ((r + 1, f + 2), (r + 1, f - 2), (r - 1, f + 2), (r - 1, f - 2), (r + 2, f + 1), (r + 2, f - 1), (r - 2, f + 1), (r - 2, f - 1)) if 0 <= rr < 8 and 0 <= ff < 8)))
        KG.append(U(sum(1 << (rr * 8 + ff) for rr in (r - 1, r, r + 1) for ff in (f - 1, f, f + 1) if (rr, ff) != (r, f) and 0 <= rr < 8 and 0 <= ff < 8)))
        PW.append(U(sum(1 << ((r - 1) * 8 + f + d) for d in (-1, 1) if r > 0 and 0 <= f + d < 8)))        # a White pawn there attacks sq
        PB.append(U(sum(1 << ((r + 1) * 8 + f + d) for d in (-1, 1) if r < 7 and 0 <= f + d < 8)))        # a Black pawn there attacks sq
        rays = []
        for dr, df in ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)):
            m = 0; rr, ff = r + dr, f + df
            while 0 <= rr < 8 and 0 <= ff < 8:
                m |= 1 << (rr * 8 + ff); rr += dr; ff += df
            rays.append(U(m))
        RAY.append(rays)
    return KN, KG, PW, PB, RAY


KN_T, KG_T, PW_T, PB_T, RAY_T = _ray_tables()


def _msb(x):
    x = x | (x >> U(1)); x |= x >> U(2); x |= x >> U(4); x |= x >> U(8); x |= x >> U(16); x |= x >> U(32)
    return x ^ (x >> U(1))


def attackers_count(B, idx, sq, color):
    """number of pieces of 'color' (0 White, 1 Black) that attack square sq in the positions idx (pins ignored, blockers respected)"""
    b = B[idx]; o = 6 * color
    occ = b[:, 0]
    for k in range(1, 12):
        occ = occ | b[:, k]
    n = popcount(KN_T[sq] & b[:, o + 1]) + popcount(KG_T[sq] & b[:, o + 5]) + popcount((PW_T[sq] if color == 0 else PB_T[sq]) & b[:, o])
    rq = b[:, o + 3] | b[:, o + 4]; bq = b[:, o + 2] | b[:, o + 4]
    for d in range(8):
        bl = occ & RAY_T[sq][d]
        first = (bl & (~bl + U(1))) if d in (0, 1, 2, 7) else _msb(bl)           # the nearest blocker: lowest bit on the rays that run up the board
        n = n + (((first & (rq if d % 2 == 0 else bq)) != 0).astype(np.int16))
    return n


def over_features(B):
    """White - Black count of N, B, R, Q that are attacked exactly once and defended exactly once"""
    X = np.zeros((len(B), 4), np.int16)
    for color, sign in ((0, 1), (1, -1)):
        for j, t in enumerate((1, 2, 3, 4)):
            pb = B[:, 6 * color + t]
            for sq in range(64):
                idx = np.nonzero(pb & U(1 << sq))[0]
                if not len(idx):
                    continue
                ok = (attackers_count(B, idx, sq, 1 - color) == 1) & (attackers_count(B, idx, sq, color) == 1)
                X[idx[ok], j] += sign
    return sp.csr_matrix(X.astype(np.float32))


# ---------------------------------------------------------------------------------------------------------------- plain definitions (selftest)
def board_of(fen):
    board = {}; r = 7; f = 0
    for ch in fen.split()[0]:
        if ch == "/":
            r -= 1; f = 0
        elif ch.isdigit():
            f += int(ch)
        else:
            board[(f, r)] = ch; f += 1
    return board


def closed_reference(fen, kind, letters):
    b = board_of(fen)
    wp = {k for k, c in b.items() if c == "P"}; bp = {k for k, c in b.items() if c == "p"}
    pawns = len(wp) + len(bp)
    ram = sum(1 for (f, r) in wp if (f, r + 1) in bp)
    openf = sum(1 for f in range(8) if not any((f, r) in wp or (f, r) in bp for r in range(8)))
    cls = {"eth": max(0, min(8, int((pawns + 3 * ram - 4 * openf) / 3))), "cnt": min(pawns // 2, 8), "ram": min(ram, 8), "open": openf}[kind]
    x = np.zeros(9 * len(letters), int)
    for j, c in enumerate(letters):
        x[j * 9 + cls] = sum(1 for v in b.values() if v == c) - sum(1 for v in b.values() if v == c.lower())
    return x


def cand_reference(fen):
    b = board_of(fen)
    x = np.zeros(12, int)
    for us, ch, sign in ((0, "P", 1), (1, "p", -1)):
        rel = (lambda r: r) if us == 0 else (lambda r: 7 - r)
        mine = {(f, rel(r)) for (f, r), c in b.items() if c == ch}
        theirs = {(f, rel(r)) for (f, r), c in b.items() if c == ("p" if ch == "P" else "P")}
        for (f, r) in mine:
            if not 1 <= r <= 5:
                continue
            stoppers = {(g, s) for (g, s) in theirs if s > r and abs(g - f) <= 1}
            threats = {(f + d, r + 1) for d in (-1, 1)} & theirs
            pthreats = {(f + d, r + 2) for d in (-1, 1)} & theirs
            if not stoppers or (stoppers - threats - pthreats):
                continue
            supp = {(f + d, r - 1) for d in (-1, 1)} & mine
            psupp = {(f + d, r) for d in (-1, 1)} & mine
            if len(psupp) >= len(pthreats):
                flag = int(len(supp) >= len(threats))
                x[flag * 6 + r - 1] += sign
    return x


def siberia_reference(fen):
    b = board_of(fen)
    kings = {c: k for k, c in b.items() if c in "Kk"}
    x = np.zeros(4, int)
    for ch, sign in (("N", 1), ("n", -1)):
        for (f, r), c in b.items():
            if c != ch:
                continue
            d = min(max(abs(f - kf), abs(r - kr)) for (kf, kr) in kings.values())
            if d >= 4:
                x[d - 4] += sign
    return x


def over_reference(fen):
    import chess
    b = chess.Board(fen)
    x = np.zeros(4, int)
    for sq, pc in b.piece_map().items():
        if pc.piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
            if len(b.attackers(not pc.color, sq)) == 1 and len(b.attackers(pc.color, sq)) == 1:
                x[(chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN).index(pc.piece_type)] += 1 if pc.color else -1
    return x


def random_fens(n, seed):
    rng = np.random.default_rng(seed); out = []
    for _ in range(n):
        cells = rng.permutation(64); i = 0; rows = [["1"] * 8 for _ in range(8)]
        def put(ch):
            nonlocal i
            q = int(cells[i]); i += 1
            rows[7 - q // 8][q % 8] = ch
        # kings anywhere, pawns on ranks 2 .. 7 only
        put("K"); put("k")
        for ch, k in (("N", 3), ("n", 3), ("B", 2), ("b", 2), ("R", 3), ("r", 3), ("Q", 2), ("q", 2)):
            for _ in range(int(rng.integers(0, k))):
                put(ch)
        pc = [int(q) for q in cells[i:] if 8 <= q < 56]
        for ch in "Pp":
            for _ in range(int(rng.integers(0, 9))):
                if not pc: break
                q = pc.pop(int(rng.integers(0, len(pc)))); rows[7 - q // 8][q % 8] = ch
        out.append("/".join(re.sub("1+", lambda m: str(len(m.group())), "".join(r)) for r in rows) + " w - - 0 1")
    return out


def selftest(n=2500, seed=1):
    from extract import piece_bitboards
    fens = random_fens(n, seed)
    B = np.array([piece_bitboards(f) for f in fens], np.uint64).reshape(-1, 12)
    bad = []
    for kind in ("eth", "cnt", "ram", "open"):
        M, _ = closed_features(B, kind, "NBRQ"); X = M.toarray()
        bad += [(f"closed:{kind}", f) for i, f in enumerate(fens) if not np.array_equal(X[i], closed_reference(f, kind, "NBRQ"))]
    X = cand_features(B).toarray(); bad += [("cand", f) for i, f in enumerate(fens) if not np.array_equal(X[i], cand_reference(f))]
    X = siberia_features(B).toarray(); bad += [("siberia", f) for i, f in enumerate(fens) if not np.array_equal(X[i], siberia_reference(f))]
    nov = min(n, 600)                                           # the attack counts against python-chess (slower)
    X = over_features(B[:nov]).toarray(); bad += [("over", f) for i, f in enumerate(fens[:nov]) if not np.array_equal(X[i], over_reference(f))]
    hits = {"cand": int(np.abs(cand_features(B).toarray()).sum()), "siberia": int(np.abs(siberia_features(B).toarray()).sum()), "over": int(np.abs(X).sum())}
    print(f"cand_report selftest: {n} random positions, {len(bad)} differences; non-zero counts {hits}" + (f" (first: {bad[0]})" if bad else ""))
    sys.exit(1 if bad or not all(hits.values()) else 0)


# ---------------------------------------------------------------------------------------------------------------- fit and report
def term_cols(names):
    cols = []
    for nm in names:
        o = model.EVP0 + model.TERM_OFS[nm]
        cols += list(range(o, o + dict(model.TERMS)[nm]))
    return cols


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data", nargs="?"); ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--cand", default="closed:eth,closed:cnt,closed:ram,closed:open,cand,siberia,group:pbish,group:pminor,group:prook,group:pqueen,group:imbal,group:space,group:pawns2")
    ap.add_argument("--pieces", default="NR", help="pieces of the closedness candidates (letters of NBRQ)")
    ap.add_argument("--val", type=float, default=0.2); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-n", type=int, default=0, help="at most this many positions (whole games, seeded; 0 = all)")
    ap.add_argument("--l2", type=float, default=1.0, help="L2 weight: penalty = l2 * sum((w / 100)^2) / training positions")
    ap.add_argument("--k", type=float, default=0.0); ap.add_argument("--boot", type=int, default=400); ap.add_argument("--iters", type=int, default=300)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    if not a.data:
        ap.error("DATA.npz is needed (or --selftest)")
    t0 = time.time()
    z = np.load(a.data)
    if "boards" not in z.files:
        raise SystemExit(f"{a.data}: no piece bitboards - extract with tuner/extract.py --boards")
    d = tune.load(a.data, np.float32)
    B = z["boards"].astype(np.uint64); src = z["src"].astype(np.int64); names = [str(x) for x in z["src_names"]]
    if a.max_n and d.n > a.max_n:
        u, inv = np.unique(d.grp, return_inverse=True)
        keep = np.random.default_rng(a.seed).permutation(len(u))[: max(1, int(len(u) * a.max_n / d.n))]
        sel = np.where(np.isin(inv, keep))[0]
        d = d.subset(sel); B, src = B[sel], src[sel]
    print(f"{a.data}: {d.n} positions, switches {model.cfg_text()}  [{time.time() - t0:.0f}s]", flush=True)
    wanted = [c.strip() for c in a.cand.split(",") if c.strip()]
    gnames = [c[6:] for c in wanted if c.startswith("group:")]
    v0, _ = model.initial_flat()
    v0 = v0.copy()
    off_terms = sorted({t for g in CANDIDATE_GROUPS for t in GROUPS[g]} | {t for g in gnames for t in GROUPS[g]})
    for t in off_terms:                                            # the start values of the terms that are off by default leave the baseline
        for c in term_cols([t]):
            v0[c] = 0.0; v0[model.NF + c] = 0.0
    s0 = tune.scores(d, v0)
    tr_d, va_d = tune.split(d, a.val, a.seed)
    isval = np.isin(d.grp, va_d.grp); tr, va = np.where(~isval)[0], np.where(isval)[0]
    K = a.k or tune.fit_k(tr_d, s0[tr])
    subsets = [("all", np.ones(d.n, bool))] + [(nm, src == i) for i, nm in enumerate(names) if (src == i).any()]
    print(f"train {len(tr)}  val {len(va)}   K {K:.4f}   sources: " + ", ".join(f"{nm} {int(m.sum())}" for nm, m in subsets[1:]), flush=True)
    y = d.y.astype(np.float64); mgw = d.mgw.astype(np.float64); egw = d.egw.astype(np.float64)
    e0 = (y - expit(K * s0 / 400.0)) ** 2

    def fit(M, name):
        Mt = M[tr]; nt = len(tr); nc = M.shape[1]
        st, yt, mw, ew = s0[tr].astype(np.float64), y[tr], mgw[tr], egw[tr]

        def f(w):
            s = st + mw * (Mt @ w[:nc]) + ew * (Mt @ w[nc:])
            p = expit(K * s / 400.0); e = p - yt
            loss = np.mean(e * e) + a.l2 * np.sum((w / 100.0) ** 2) / nt
            r = 2.0 * e * p * (1 - p) * (K / 400.0) / nt
            g = np.concatenate([Mt.T @ (r * mw), Mt.T @ (r * ew)]) + 2 * a.l2 * w / 1e4 / nt
            return SCALE * loss, SCALE * g
        res = minimize(f, np.zeros(2 * nc), jac=True, method="L-BFGS-B", options={"maxiter": a.iters, "ftol": 1e-12, "gtol": 1e-9})
        w = res.x
        return w, mgw * (M @ w[:nc]) + egw * (M @ w[nc:]), res

    def report(name, add, quiet=False):
        e1 = (y - expit(K * (s0 + add) / 400.0)) ** 2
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
            out.append((sub, len(sel), A.sum() / N.sum(), lo, hi, float(np.mean(np.abs(add[sel])))))
            if not quiet:
                print(f"  {name:26s} {sub[:18]:18s} val {len(sel):7d}  diff {A.sum() / N.sum():+.6f}  95 % [{lo:+.6f}, {hi:+.6f}]  mean|change| {np.mean(np.abs(add[sel])):5.2f} cp", flush=True)
        return out

    def run(name, M, ctrl=None, show=None):
        print(f"\n== {name}: {M.shape[1]} values{'' if ctrl is None else f', control {ctrl.shape[1]} values'}", flush=True)
        res = {}
        if ctrl is not None:
            wc, cc, rc = fit(ctrl, "control"); res["control"] = report("control", cc)
            wb, cb, rb = fit(sp.hstack([ctrl, M]).tocsr(), "candidate"); rr = report("control + candidate", cb)
            res["cand"] = rr
            print(f"  gain beyond the control (all validation positions): {rr[0][2] - res['control'][0][2]:+.6f}  (train loss {rc.fun / SCALE:.6f} -> {rb.fun / SCALE:.6f})", flush=True)
            w, nc = wb, ctrl.shape[1] + M.shape[1]; w_c = np.concatenate([wb[ctrl.shape[1]:nc], wb[nc + ctrl.shape[1]:]])
        else:
            w, cb, rb = fit(M, "candidate"); res["cand"] = report("candidate", cb)
            print(f"  train loss -> {rb.fun / SCALE:.6f}", flush=True)
            w_c = w
        res["weights"] = w_c.tolist()
        if show:
            show(w_c)
        return res

    results = {}
    letters = a.pieces
    for c in wanted:
        if c.startswith("closed:"):
            kind = c[7:]
            M, C = closed_features(B, kind, letters)
            def show(w, M=M, letters=letters):
                nc = M.shape[1]
                for j, ch in enumerate(letters):
                    print("    " + ch + " class 0..8  mg " + " ".join(f"{x:6.1f}" for x in w[j * 9:j * 9 + 9]) + "\n      " + " " * 11 + "eg " + " ".join(f"{x:6.1f}" for x in w[nc + j * 9:nc + j * 9 + 9]))
            results[c] = run(f"closedness {kind} ({letters})", M, C, show)
    if "cand" in wanted:
        M = cand_features(B); Q = d.X[:, term_cols(CONTROL_CAND)].astype(np.float32).tocsr()
        def show(w):
            for nm, o in (("mg", 0), ("eg", 12)):
                print(f"    {nm}  flag 0 (rank 2..6) " + " ".join(f"{x:6.1f}" for x in w[o:o + 5]) + "   flag 1 " + " ".join(f"{x:6.1f}" for x in w[o + 6:o + 11]))
        results["cand"] = run("candidate passers", M, Q, show)
    if "over" in wanted:
        M = over_features(B); Q = d.X[:, term_cols(CONTROL_THREAT)].astype(np.float32).tocsr()
        results["over"] = run("overloaded pieces", M, Q,
                              lambda w: print("    mg " + " ".join(f"{x:6.1f}" for x in w[:4]) + "   eg " + " ".join(f"{x:6.1f}" for x in w[4:])))
    if "siberia" in wanted:
        M = siberia_features(B)
        results["siberia"] = run("knight in Siberia", M, None,
                                 lambda w: print("    mg " + " ".join(f"{x:6.1f}" for x in w[:4]) + "   eg " + " ".join(f"{x:6.1f}" for x in w[4:])))
    for g in gnames:
        cols = term_cols(GROUPS[g]); Q = d.X[:, cols].astype(np.float32).tocsr()
        if Q.nnz == 0:
            print(f"\n== group {g}: no feature in the data (extracted without its switch?)"); continue
        names_g = [f"{t}[{i}]" for t in GROUPS[g] for i in range(dict(model.TERMS)[t])]
        ctrl = None
        if g == "pawns2":
            ctrl = d.X[:, term_cols(CONTROL_CAND)].astype(np.float32).tocsr()
        elif g in GROUP_CONTROL:
            ctrl = piece_counts_csr(B, GROUP_CONTROL[g])
        results["group:" + g] = run(f"group {g}", Q, ctrl,
                                    lambda w, names_g=names_g: [print(f"    {nm:26s} mg {w[i]:7.1f}  eg {w[len(names_g) + i]:7.1f}") for i, nm in enumerate(names_g) if i < 40])
    if "all" in wanted:
        M1, C1 = closed_features(B, "eth", letters); Q = d.X[:, term_cols(CONTROL_CAND)].astype(np.float32).tocsr()
        allg = [t for g in CANDIDATE_GROUPS for t in GROUPS[g]]; G = d.X[:, term_cols(allg)].astype(np.float32).tocsr()
        T = d.X[:, term_cols(CONTROL_THREAT)].astype(np.float32).tocsr()
        M = sp.hstack([M1, cand_features(B), siberia_features(B), over_features(B), G]).tocsr(); ctrl = sp.hstack([C1, Q, T]).tocsr()
        results["all"] = run("all candidates together", M, ctrl)
    if a.out:
        json.dump({"K": K, "val": a.val, "n": int(d.n), "results": results}, open(a.out, "w"), indent=1)
        print(f"-> {a.out}")


if __name__ == "__main__":
    main()
