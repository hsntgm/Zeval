#!/usr/bin/env python3
"""Micro tests of the tuning pipeline.  Every test has a reference of its own (python-chess, a closed form, a plain rewrite, an exhaustive search),
so a bug that the code shares with its own model does not hide.

  E  engine: colour symmetry, tempo                           T  tune.py, newton.py, counts.py: loss, gradient, K, split, optimisers, rounding
  M  model.py: features, orientation, fixed tables            C  integer constants: intfit.py, fit_special.py
  P  extract -> load -> scores == the integer model           G  --free groups
  X  extract.py: labels, filters, groups, stamps, caches      A  apply_params.py
  R  resolve.py (with the engine)                             N  --norm-scale
  D  gen_data.py and tests/match.py --single (with the engine)

usage: python3 tuner/micro_tests.py [--engine ./zeval] [--n 1500] [--only PREFIX]
Exit code 0 = every test passed (INFO lines are not failures)."""
import argparse, itertools, json, os, random, re, subprocess, sys, tempfile, traceback
import numpy as np
import scipy.sparse as sp
import chess
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "tests"))
import model, counts, tune, extract, labelled, check_eval, apply_params, resolve, intfit
from scipy.special import expit

TESTS = []; FAILS = []; INFOS = []
ENG = None; N = 1500


def test(tag, name):
    def deco(fn):
        TESTS.append((tag, name, fn)); return fn
    return deco


def ok(cond, msg=""):
    if not cond: raise AssertionError(msg)


def info(msg): INFOS.append(msg)


def fen4(fen): return " ".join(fen.split()[:4])


def nonspecial(fens):
    return [f for f in fens if not model.fen_features(f).special]


def switch_spec():
    """the evaluation switches of the model in this process (the engine's, see main) as an extract.py --switches value: the subprocess would
    otherwise use the source defaults (EV_PAIRS and the others of a -D build would be lost)"""
    return ",".join(f"{n}={int(model.CFG.get(n, 0))}" for n in model.FLAG_BITS)


def run_extract(out, inputs, *args):
    if "--switches" not in args: args = (*args, "--switches", switch_spec())
    cmd = [sys.executable, os.path.join(HERE, "extract.py"), out, *inputs, "--workers", "1", *args]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    if r.returncode: raise AssertionError("extract.py failed:\n" + r.stdout.decode()[-800:])
    return r.stdout.decode()


def load_all(path):
    """tune.load with the counts in memory, for a file that goes away before they are used"""
    d = tune.load(path); d.X = counts.Counts.of(d.X.csr()); return d


def row_dict(d, i):
    x = d.X[[i]].csr()
    return {int(c): int(round(v)) for c, v in zip(x.indices, x.data)}


def feat_dict(fen):
    F = model.fen_features(fen)
    return {int(c): int(v) for c, v in zip(F.cols, F.vals)}


# ================================================================================================== E: engine
@test("E1", "engine: eval(position) == eval(colour-mirrored position)")
def _():
    fens = check_eval.positions(N, 21)
    mir = [chess.Board(f).mirror().fen() for f in fens]
    a = check_eval.engine_evals(ENG, fens); b = check_eval.engine_evals(ENG, mir)
    bad = [(f, x, y) for f, x, y in zip(fens, a, b) if x != y]
    ok(not bad, f"{len(bad)} of {len(fens)} differ, e.g. {bad[:2]}")


@test("E2", "engine: only the tempo depends on the side to move  (eval(w) + eval(b) == 2 * tempo, linear positions)")
def _():
    t = model.load_tables(); tempo = t["tempo"]
    fens = []
    for f in nonspecial(check_eval.positions(N, 22)):
        b = chess.Board(f); b.ep_square = None
        c = b.copy(); c.turn = not b.turn
        if b.is_check() or c.is_check(): continue
        fens.append((b.fen(), c.fen()))
    ok(len(fens) > 200, "too few positions")
    a = check_eval.engine_evals(ENG, [x for x, _ in fens]); c = check_eval.engine_evals(ENG, [y for _, y in fens])
    bad = [(x, p, q) for (x, _), p, q in zip(fens, a, c) if p + q != 2 * tempo]
    ok(not bad, f"{len(bad)} of {len(fens)} positions: eval(w)+eval(b) != 2*tempo={2 * tempo}, e.g. {bad[:2]}")


# ================================================================================================== M: model
@test("M1", "model: features of the colour-mirrored position are exactly negated (phase, sf, special equal, stm flipped)")
def _():
    bad = []
    for f in check_eval.positions(N, 23):
        F = model.fen_features(f); G = model.fen_features(chess.Board(f).mirror().fen())
        da = {int(c): int(v) for c, v in zip(F.cols, F.vals)}; db = {int(c): -int(v) for c, v in zip(G.cols, G.vals)}
        if da != db or F.phase != G.phase or F.sf != G.sf or F.special != G.special or F.wtm == G.wtm or tuple(F.po) != (-G.po[0], -G.po[1]):
            bad.append(f)
    ok(not bad, f"{len(bad)} positions, e.g. {bad[:2]}")


@test("M4", "model: pair_offset (numpy) == the plain-loop definition, antisymmetric under colour mirroring, zero for pawn-pawn / same-square entries")
def _():
    pf = model.pairs_pf()
    ok(not pf[:, 0, 0].any(), "pf has pawn-pawn entries (gen_pairs.py must write zeros)")
    ok(not pf[0, np.arange(6), np.arange(6), 7].any(), "pf has same-square entries of one piece type (offset 0, rank 0, same type)")
    bad = []
    for f in check_eval.FIXED + check_eval.positions(max(N // 3, 200), 41):
        a = model.pair_offset(f); b = model.pair_offset_ref(f); m = model.pair_offset(chess.Board(f).mirror().fen())
        if a != b or m != (-a[0], -a[1]): bad.append((f, a, b, m))
    ok(not bad, f"{len(bad)} positions, e.g. {bad[:2]}")


@test("M2", "model: piece-square counts, phase and bishop pair == python-chess oracle")
def _():
    bad = []
    for f in check_eval.positions(600, 24):
        b = chess.Board(f); exp = {}; ph = 0
        for s, p in b.piece_map().items():
            t = p.piece_type; k = (7 - s // 8) * 8 + s % 8                      # rank 8 first
            c = (t - 1) * 64 + (k if p.color else k ^ 56)
            exp[c] = exp.get(c, 0) + (1 if p.color else -1); ph += {1: 0, 2: 1, 3: 1, 4: 2, 5: 4, 6: 0}[t]
        wb = len(b.pieces(chess.BISHOP, True)) >= 2; bb = len(b.pieces(chess.BISHOP, False)) >= 2
        if wb != bb: exp[model.BP] = int(wb) - int(bb)
        exp = {c: v for c, v in exp.items() if v}
        F = model.fen_features(f); got = {int(c): int(v) for c, v in zip(F.cols, F.vals) if c < model.NPST or c == model.BP}
        if got != exp or F.phase != ph: bad.append(f)
    ok(not bad, f"{len(bad)} positions, e.g. {bad[:2]}")


@test("M3", "model: sanity of the table ORIENTATION (a flipped table is bit-exact but plays badly)")
def _():
    t = model.load_tables()
    def mean(arr, p, ks): return float(np.mean([arr[(p - 1) * 64 + k] for k in ks]))
    rank = lambda r: range((8 - r) * 8, (8 - r) * 8 + 8)                        # rank r (1..8) = table indices of rank 8 first
    ok(mean(t["pst_eg"], 1, rank(7)) > mean(t["pst_eg"], 1, rank(2)) + 20, "pawn endgame table: rank 7 should be worth far more than rank 2")
    ok(mean(t["pst_mg"], 2, [27, 28, 35, 36]) > mean(t["pst_mg"], 2, [0, 7, 56, 63]), "knight: centre should beat the corners")
    ok(mean(t["pst_mg"], 6, rank(1)) > mean(t["pst_mg"], 6, rank(5)), "king midgame: back rank should beat the centre")
    mat = t["matmg"]; ok(mat[1] < mat[2] <= mat[3] + 60 < mat[4] < mat[5], f"material order P<N~B<R<Q violated: {list(mat)}")
    o = model.TERM_OFS["passed"]; tot = []
    for r in range(6):                                                           # passed[r] = rank r + 2; compare the TOTAL value pawn pst + material + bonus
        ks = range((6 - r) * 8, (6 - r) * 8 + 8)
        tot.append(float(np.mean([t["pst_eg"][k] for k in ks])) + t["mateg"][1] + int(t["evp_eg"][o + r]))
    ok(all(tot[i] <= tot[i + 1] + 5.0 for i in range(5)), f"passed pawn endgame value (pst + material + bonus) should rise with the rank: {[round(x) for x in tot]}")
    raw = [int(x) for x in t["evp_eg"][o:o + 6]]
    if any(raw[i] > raw[i + 1] for i in range(5)): info(f"M3: the raw passed-pawn eg bonus is not monotone ({raw}); the pawn PST compensates (total value is monotone within 5 cp)")
    ka = t["evp_mg"][model.TERM_OFS["king_attack"]:model.TERM_OFS["king_attack"] + 32]
    ok(ka[-1] >= ka[0], f"king attack units: high should be >= low: {ka[0]} .. {ka[-1]}")


# ================================================================================================== P: pipeline
@test("P1", "pipeline: extract -> npz -> load -> scores()  ==  integer model (White view, tempo included), |diff| < 1 cp")
def _():
    fens = []; seen = set()
    for f in nonspecial(check_eval.FIXED + check_eval.positions(500, 33)):
        k = fen4(f)
        if k not in seen: seen.add(k); fens.append(k)
    lab = lambda i: f"{(i + 1) / 1000:.3f}"
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "a.epd"); open(p, "w").write("\n".join(f"{f}; [{lab(i)}]" for i, f in enumerate(fens)) + "\n")
        out = os.path.join(td, "d.npz"); run_extract(out, [p], "--min-pieces", "0")
        d = load_all(out)
    ok(d.n == len(fens), f"rows {d.n} != positions {len(fens)}")
    v0, t = model.initial_flat(); s = tune.scores(d, v0)
    worst = 0.0; bad = []
    for i, f in enumerate(fens):
        S = model.int_eval(f + " 0 1", t); wtm = f.split()[1] == "w"
        white = (S if wtm else -S)
        diff = abs(s[i] - white); worst = max(worst, diff)
        if diff >= 1.0 + 1e-9 or d.stm[i] != (1 if wtm else -1) or abs(d.y[i] - float(lab(i))) > 1e-6: bad.append((f, float(s[i]), white))
    ok(not bad, f"{len(bad)} of {len(fens)} rows disagree (worst diff {worst:.3f}), e.g. {bad[:2]}")
    info(f"P1: worst |scores() - integer eval| over {len(fens)} real positions = {worst:.4f} cp")
    globals()["_REAL"] = (d, fens)


@test("T0", "tune: analytic gradient == finite differences on REAL extracted features (+ prior, frozen set, tempo)")
def _():
    d, _f = globals()["_REAL"]; v0, t = model.initial_flat(); rng = np.random.default_rng(3)
    K = 1.1; free = rng.random(model.NPAR) < 0.5; free[model.TEMPO_IDX] = True
    obj = tune.Objective(d, K, v0 + rng.normal(0, 5, model.NPAR), free, tune.prior_curvature(d, tune.scores(d, v0), K, 50.0))
    x = obj.v0[obj.idx] + rng.normal(0, 3, len(obj.idx)); f0, g = obj(x); worst = 0.0
    for j in rng.choice(len(obj.idx), 40, replace=False):
        h = 1e-2; e = np.zeros_like(x); e[j] = h
        fd = (obj(x + e)[0] - obj(x - e)[0]) / (2 * h)
        worst = max(worst, abs(fd - g[j]) / (abs(g[j]) + 1e-9) if abs(g[j]) > 1e-9 else abs(fd))
    ok(worst < 1e-4, f"worst relative gradient error {worst:.2e}")


# ================================================================================================== X: extract
@test("X1", "extract.parse_label: accepted and rejected label formats")
def _():
    good = [("0 1; [1.0]", 1.0), ("0 1; [0.5]", 0.5), ("0 1; [0.0]", 0.0), ("0 1; [0]", 0.0), ("0 1; [1]", 1.0), ('0 1; c9 "1-0";', 1.0),
            ('0 1; c9 "0-1";', 0.0), ('0 1; c9 "1/2-1/2";', 0.5), ("0 1 1-0", 1.0), ("0 1 1/2-1/2", 0.5), ("0 1 0-1", 0.0), ("0 1 0.62", 0.62),
            ("0 1 1.0", 1.0), ("0 1; [0.62]", 0.62), ("0 1 [ 0.5 ]", 0.5), ("1-0", 1.0), ("[0.25]", 0.25), ("0 1 [0.5] 35", 0.5), ("0 1,0.5", 0.5), ('0 1 "0.5"', 0.5),
            ("c1 0.23; c2 1.0;", 1.0), ("c1 0.0; c2 0;", 0.0), ("c2 1;", 1.0), ('0 1 c0 "0.500";', 0.5), ("0 1 | 35 | 1.0", 1.0), ("0 1 | 35 | 0", 0.0), ("0 1 | 0.35 | 1", 1.0),
            ("- - 0 1 |0|0.5", 0.5), ("30 56; c8b8 - pgn=0.5 len=160", 0.5), ("0 1 result=1.0", 1.0), ("0 1 wdl 0.62", 0.62), ("eval 0.3; 1.0", 1.0), ("ce 0.35; [1.0]", 1.0),
            ('id "1-0"; c9 "0-1";', 0.0), ("game=1-0 [0.5]", 0.5), ("[0.387] game=15714 result=0.5 set=val", 0.387)]
    none = ['bm Qh5; id "WAC.001";', '0 1; id "x-1-0-y"', "0 1; ce 25;", "0 1 ; [2.0]", "0 1 ; [-1]", "", "0 1", "0 1 1", "0 1; sf11=0.0", "0 1; sf11=-89.0", "ce 0.35;",
            "acd 0.85;", "0 1 | 1.0 | 35", "0 1 0.35 1.0", 'c0 "played 0.5";', 'id "x 0.5";', 'c9 "*";']
    bad = [(s, extract.parse_label(s), e) for s, e in good if extract.parse_label(s) != e]
    bad += [(s, extract.parse_label(s), None) for s in none if extract.parse_label(s) is not None]
    ok(not bad, f"{bad}")


def _epd_extract(lines, *args):
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "a.epd"); open(p, "w").write("\n".join(lines) + "\n")
        out = os.path.join(td, "d.npz"); txt = run_extract(out, [p], *args)
        return load_all(out), txt


@test("X2", "extract (EPD): duplicates merged + labels averaged, --stm-wdl flip, min-pieces, special excluded, comments skipped")
def _():
    A = "r1bq1rk1/pp3ppp/2n1pn2/2bp4/2B5/2N1PN2/PP3PPP/R1BQ1RK1 w - -"
    B = "r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R3K2R b KQkq -"
    S = "8/8/8/4k3/8/8/4P3/4K3 w - -"                                           # KPK: special evaluation
    T = "4k3/p7/8/8/8/8/P7/4K3 w - -"                                            # 4 pieces, KPKP: linear (not special)
    ok(model.fen_features(S).special, "test position S should be special")
    ok(not model.fen_features(T).special, "test position T should be linear")
    lines = ["# comment", f"{A} 0 1; [1.0]", f"{A} 5 9; [0.0]", f"{B} 0 1; [0.7]", f"{S} 0 1; [1.0]", f"{T} 0 1; [1.0]", "", "garbage line"]
    d, _t = _epd_extract(lines, "--stm-wdl")
    ok(d.n == 2, f"expected 2 rows (A merged, B), got {d.n}")
    ok(abs(d.y[0] - 0.5) < 1e-6, f"merged label should be (1+0)/2, got {d.y[0]}")
    ok(abs(d.y[1] - 0.3) < 1e-6, f"black-to-move label 0.7 with --stm-wdl must become 0.3 (White view), got {d.y[1]}")
    ok(list(d.stm) == [1, -1], f"stm {list(d.stm)}")
    ok(len(np.unique(d.grp)) == 2, "EPD positions must be one group each")
    d2, _t = _epd_extract(lines)
    ok(abs(d2.y[1] - 0.7) < 1e-6, f"without --stm-wdl the label is White's view: {d2.y[1]}")
    d3, _t = _epd_extract(lines, "--min-pieces", "0")
    ok(d3.n == 3, f"--min-pieces 0 should keep the 3-piece position too, got {d3.n}")


@test("X3", "extract (EPD): --filter-in-check drops positions in check; groups of several files never collide")
def _():
    chk = "4k3/8/8/8/8/8/4q3/4K3 w - -"                                        # white king attacked by the queen? (e2 queen next to king)
    quiet = "r1bq1rk1/pp3ppp/2n1pn2/2bp4/2B5/2N1PN2/PP3PPP/R1BQ1RK1 w - -"
    ok(chess.Board(chk + " 0 1").is_check(), "fixture must be a check")
    lines = [f"{quiet} 0 1; [0.5]", f"{'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -'} 0 2; [0.5]"]
    with tempfile.TemporaryDirectory() as td:
        p1 = os.path.join(td, "1.epd"); p2 = os.path.join(td, "2.epd")
        open(p1, "w").write("\n".join(lines + [f"{'rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq -'} 0 3; [0.0]"]) + "\n")
        open(p2, "w").write("\n".join([f"{'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -'} 0 1; [0.5]", f"{quiet.replace(' w ', ' b ')} 0 1; [0.5]"]) + "\n")
        out = os.path.join(td, "d.npz"); txt = run_extract(out, [p1, p2], "--filter-in-check", "--min-pieces", "0")
        d = load_all(out)
    ok(d.n == 4, f"3 positions of file 1 (one in check) + 2 of file 2 -> 4 rows expected, got {d.n}\n{txt[-300:]}")
    ok(len(np.unique(d.grp)) == 4, f"groups collide across files: {sorted(d.grp)}")


def _make_games(n, seed):
    rnd = random.Random(seed); games = []
    for g in range(n):
        b = chess.Board(); pl = []
        for _ in range(rnd.randint(30, 90)):
            l = list(b.legal_moves)
            if not l or b.is_game_over(): break
            m = rnd.choice(l)
            pl.append([b.fen(), rnd.choice([-3200, -400, -50, 0, 30, 90, 350, 3100] + [rnd.randint(-300, 300)] * 6), m.uci(), int(b.is_capture(m)), int(b.gives_check(m))])
            b.push(m)
        games.append({"plies": pl, "adj": [None, None, "win", "fail", "draw"][g % 5], "result_white": rnd.choice([0.0, 0.5, 1.0])})
    return games


def _expected_game_rows(games, drop_adj=False, max_cp=3000, min_pieces=6):
    rows = []
    for gi, g in enumerate(games):
        if g["adj"] == "fail" or (drop_adj and g["adj"] in ("win", "draw")): continue
        pl = g["plies"]
        for i in range(1, len(pl)):
            fen, cp, uci, cap, chk = pl[i]
            if pl[i - 1][4] or cap or chk or abs(cp) >= max_cp: continue
            if sum(ch.isalpha() for ch in fen.split()[0]) < min_pieces or model.fen_features(fen).special: continue
            rows.append((gi, fen, g["result_white"]))
    return rows


@test("X4", "extract (games): quiet filters, adj=fail dropped, --drop-adjudicated, results as labels, one group per game, dedupe order")
def _():
    games = _make_games(12, 5)
    for drop in (False, True):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "g.jsonl"); open(p, "w").write("\n".join(json.dumps(g) for g in games) + "\n")
            out = os.path.join(td, "d.npz"); run_extract(out, [p], *(["--drop-adjudicated"] if drop else []))
            d = load_all(out)
        seen = {}; exp = []
        for gi, fen, res in _expected_game_rows(games, drop):
            k = fen4(fen)
            if k in seen: seen[k][1].append(res); continue
            seen[k] = [gi, [res], fen]; exp.append(k)
        ok(d.n == len(exp), f"drop={drop}: rows {d.n} != expected {len(exp)}")
        for i, k in enumerate(exp):
            gi, rs, fen = seen[k]
            if row_dict(d, i) != feat_dict(fen): raise AssertionError(f"drop={drop}: row {i} features differ")
            if abs(d.y[i] - np.mean(rs)) > 1e-6: raise AssertionError(f"drop={drop}: row {i} label {d.y[i]} != {np.mean(rs)}")
        ngroups = len(set(seen[k][0] for k in exp)); ok(len(np.unique(d.grp)) == ngroups, f"drop={drop}: groups {len(np.unique(d.grp))} != games with rows {ngroups}")


@test("X5", "extract (games): --per-game N caps positions per game and only picks quiet candidates; --max-cp respected")
def _():
    games = _make_games(10, 6); cap = 4
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "g.jsonl"); open(p, "w").write("\n".join(json.dumps(g) for g in games) + "\n")
        out = os.path.join(td, "d.npz"); run_extract(out, [p], "--per-game", str(cap), "--max-cp", "200")
        d = load_all(out)
    cands = {fen4(f) for _, f, _ in _expected_game_rows(games, max_cp=200)}
    per = np.bincount(np.unique(d.grp, return_inverse=True)[1])
    ok(per.max() <= cap, f"a game contributes {per.max()} > {cap} positions")
    cand_feats = [feat_dict(f + " 0 1") for f in cands]
    ok(all(row_dict(d, i) in cand_feats for i in range(d.n)), "a stored row is not a quiet candidate of the games")


# ================================================================================================== T: tune
def synth(n=3000, ngames=300, seed=0):
    rng = np.random.default_rng(seed); nnz = rng.integers(5, 25, size=n)
    rows = np.repeat(np.arange(n), nnz); cols = rng.integers(0, model.NF, size=nnz.sum()); vals = rng.integers(-2, 3, size=nnz.sum()).astype(float)
    X = sp.csr_matrix((vals, (rows, cols)), shape=(n, model.NF)); X.sum_duplicates(); X.eliminate_zeros()
    return tune.Data(X, rng.integers(0, 25, n) / 24.0, rng.choice([-1.0, 1.0], n), rng.choice([0.0, 0.5, 1.0], n), rng.normal(0, 200, n),
                     rng.integers(0, ngames, n), rng.integers(0, 65, n).astype(float))


@test("T1", "tune.scores / mse == dense row-by-row formula  (taper, sf scaling, tempo sign)")
def _():
    d = synth(); rng = np.random.default_rng(1); v = rng.normal(0, 40, model.NPAR); s = tune.scores(d, v)
    X = d.X.csr().toarray(); mg, eg, tempo = v[:model.NF], v[model.NF:2 * model.NF], v[model.TEMPO_IDX]
    mf = model.mg_factor(d.sf.astype(np.int64), np.rint(d.ph * 24).astype(np.int64))
    ref = d.ph * mf / 64.0 * (X @ mg) + (1 - d.ph) * d.sf / 64.0 * (X @ eg) + d.stm * tempo
    ok(np.allclose(s, ref, atol=1e-9), f"max diff {np.abs(s - ref).max()}")
    K = 1.37; p = 1 / (1 + np.exp(-K * ref / 400)); ok(abs(tune.mse(d, s, K) - np.mean((d.y - p) ** 2)) < 1e-12, "mse")


@test("T2", "tune.Objective gradient == finite differences on synthetic data (target blend, frozen set, prior, sf<64)")
def _():
    d = synth(2000, seed=2); rng = np.random.default_rng(2); v0 = rng.normal(0, 30, model.NPAR); K = 0.9
    free = rng.random(model.NPAR) < 0.4; free[model.TEMPO_IDX] = True
    target = 0.7 * d.y + 0.3 * expit(1.3 * d.cp / 400)
    obj = tune.Objective(d, K, v0, free, tune.prior_curvature(d, tune.scores(d, v0), K, 80.0), target)
    x = obj.v0[obj.idx] + rng.normal(0, 5, len(obj.idx)); f0, g = obj(x); worst = 0.0
    for j in rng.choice(len(obj.idx), 50, replace=False):
        h = 1e-2; e = np.zeros_like(x); e[j] = h
        fd = (obj(x + e)[0] - obj(x - e)[0]) / (2 * h)
        worst = max(worst, abs(fd - g[j]) / abs(g[j]) if abs(g[j]) > 1e-9 else abs(fd))
    ok(worst < 1e-5, f"worst relative gradient error {worst:.2e}")
    ok(abs(obj(obj.v0[obj.idx])[0] - tune.mse(d, tune.scores(d, v0), K, target)) < 1e-12, "prior must vanish at the start point")


@test("T3", "tune.fit_k recovers K from exact sigmoid labels (also soft/blended targets)")
def _():
    rng = np.random.default_rng(4); d = synth(4000, seed=4); s = rng.normal(0, 150, d.n)
    for K in (0.6, 1.0, 1.7, 3.1):
        y = 1 / (1 + np.exp(-K * s / 400)); k = tune.fit_k(d, s, y)
        ok(abs(k - K) < 2e-3, f"K={K}: fitted {k}")


@test("T4", "tune.split: whole games only, deterministic, seed-dependent, requested fraction, union == all")
def _():
    d = synth(30000, ngames=20000, seed=7); a, b = tune.split(d, 0.05, 1)
    ok(a.n + b.n == d.n, "rows lost"); ok(not (set(a.grp) & set(b.grp)), "a game is in both train and validation")
    ok(abs(len(set(b.grp)) / len(set(d.grp)) - 0.05) < 0.008, f"validation game fraction {len(set(b.grp)) / len(set(d.grp)):.4f}")
    a2, b2 = tune.split(d, 0.05, 1); ok(np.array_equal(b.grp, b2.grp), "not deterministic")
    a3, b3 = tune.split(d, 0.05, 2); ok(not np.array_equal(np.unique(b.grp), np.unique(b3.grp)), "seed has no effect")
    try: tune.split(d, 0.0, 1); raise AssertionError("val=0 must stop")
    except SystemExit: pass


@test("T5", "tune.paired_ci: sign convention, constant effect -> zero-width CI, CI width == 1.96 SE, batching == one-shot draw")
def _():
    sums = np.full(500, -0.002); cnts = np.full(500, 2.0); m, lo, hi = tune.paired_ci(sums, cnts)
    ok(abs(m + 0.001) < 1e-12 and abs(hi - lo) < 1e-12, f"constant effect: {m} [{lo},{hi}]")
    rng = np.random.default_rng(1); sums = rng.normal(0, 1, 400); cnts = np.ones(400); m, lo, hi = tune.paired_ci(sums, cnts, B=4000)
    ok(abs((hi - lo) / 2 - 1.96 / np.sqrt(400)) < 0.15 * 1.96 / np.sqrt(400), f"CI half width {(hi - lo) / 2:.4f} vs {1.96 / np.sqrt(400):.4f}")
    ng, B = 12000, 2000; sums = rng.normal(0, 1, ng); cnts = rng.integers(1, 5, ng).astype(float)
    got = tune.paired_ci(sums, cnts, B=B, seed=1)
    rr = np.random.default_rng(1); pick = rr.integers(0, ng, (B, ng)); bs = sums[pick].sum(1) / cnts[pick].sum(1)
    ref = (float(sums.sum() / cnts.sum()),) + tuple(float(x) for x in np.percentile(bs, [2.5, 97.5])); del pick
    if not np.allclose(got, ref, rtol=0, atol=1e-15):
        info(f"T5: batched paired_ci differs from the one-shot draw (got {got}, one-shot {ref}): the comment 'same draws as one batch' is not exact "
             f"(numpy discards buffered half-words between calls) - statistically harmless, reproducibility across memory limits only")


@test("T6", "tune.run_adam: early stopping returns the BEST-validation parameters (not the last)")
def _():
    import argparse as ap
    obj = lambda x: (float(np.sum((x - 3) ** 2)), 2 * (x - 3))
    seq = [5.0, 4, 3, 2, 1.5, 1.7, 1.8, 1.9, 2.0, 2.1, 2.2, 2.3, 2.4]; it = iter(seq + [9.9] * 500)
    a = ap.Namespace(epochs=300, lr=0.1, lr_end=0.1, eval_every=1, patience=5, final_only=False)
    x, vl, ep = tune.run_adam(obj, np.zeros(3), lambda x: next(it), a, lambda s: None)
    ok(ep == 4 and abs(vl - 1.5) < 1e-12, f"best epoch {ep}, val {vl}")
    a2 = ap.Namespace(epochs=4, lr=0.1, lr_end=0.1, eval_every=1, patience=99, final_only=True)
    x4, _v, _e = tune.run_adam(obj, np.zeros(3), lambda x: 0.0, a2, lambda s: None)
    ok(np.allclose(x, x4), f"returned {x} but the state after epoch 4 is {x4}")


@test("T7", "tune.py CLI: deterministic output, frozen parameters untouched, rounded tables consistent with the float result")
def _():
    d, fens = globals()["_REAL"]
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "a.epd"); lines = [f"{f}; [{(0.5 + 0.4 * np.sin(i)):.3f}]" for i, f in enumerate(fens)]; open(p, "w").write("\n".join(lines) + "\n")
        npz = os.path.join(td, "d.npz"); run_extract(npz, [p], "--min-pieces", "0")
        outs = []
        for k in range(2):
            o = os.path.join(td, f"p{k}.json")
            r = subprocess.run([sys.executable, os.path.join(HERE, "tune.py"), npz, "--out", o, "--free", "bp,tempo", "--val", "0.2", "--seed", "3"],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
            if r.returncode: raise AssertionError(r.stdout.decode()[-600:])
            outs.append(json.load(open(o)))
    ok(outs[0] == outs[1], "two identical runs differ")
    t = model.load_tables(); T = outs[0]["tables"]
    ok(T["pst_mg"] == t["pst_mg"].tolist() and T["pst_eg"] == t["pst_eg"].tolist(), "--free bp,tempo changed a PST entry")
    ok(T["evp_mg"] == t["evp_mg"].tolist() and T["evp_eg"] == t["evp_eg"].tolist(), "--free bp,tempo changed a term of the full evaluation")
    ok(outs[0]["K"] > 0 and np.isfinite(outs[0]["loss"]["rounded_val"]), "K / loss not finite")


@test("T8", "tune.py CLI: --lam target blend + --optimizer lbfgs + --prior-sweep run end to end, files and numbers consistent")
def _():
    games = _make_games(60, 8)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "g.jsonl"); open(p, "w").write("\n".join(json.dumps(g) for g in games) + "\n")
        npz = os.path.join(td, "d.npz"); run_extract(npz, [p]); o = os.path.join(td, "p.json")
        r = subprocess.run([sys.executable, os.path.join(HERE, "tune.py"), npz, "--out", o, "--optimizer", "lbfgs", "--prior-sweep", "50,500", "--epochs", "40",
                            "--free", "pawns,mob,bp,tempo", "--val", "0.25", "--lam", "0.3", "--seed", "2"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        out = r.stdout.decode()
        ok(r.returncode == 0, "tune.py failed:\n" + out[-900:])
        P = json.load(open(o)); ok(P["lam"] == 0.3 and P["prior"] in (50.0, 500.0), f"lam/prior in json: {P['lam']} {P['prior']}")
        ok(os.path.exists(os.path.join(td, "p_prior50.json")) and os.path.exists(os.path.join(td, "p_prior500.json")), "per-prior json files missing")
        L = P["loss"]; ok(all(np.isfinite(L[k]) for k in ("start_val", "tuned_val", "asm_val", "rounded_val")), f"non-finite loss {L}")
        ok(L["asm_val"] == L["start_val"], "without --from-zero the asm baseline must equal the start loss")
        ok(L["tuned_val"] <= L["start_val"] + 1e-9, f"tuned (float) validation loss {L['tuned_val']} is worse than the start {L['start_val']}")
        t = model.load_tables(); T = P["tables"]
        ok(T["pst_mg"] == t["pst_mg"].tolist(), "PST changed although only pawns,mob,bp,tempo were free")


# ================================================================================================== G: groups
@test("G1", "model.group_mask: bp / tempo / pst / piece groups / all, never_free, unknown group stops")
def _():
    m = model.group_mask("bp"); ok(set(np.where(m)[0]) == {model.BP, model.NF + model.BP}, "bp")
    m = model.group_mask("tempo"); ok(set(np.where(m)[0]) == {model.TEMPO_IDX}, "tempo")
    pst = model.group_mask("pst"); ok(pst.sum() == 768, f"pst selects {pst.sum()}")
    ok(np.array_equal(pst, model.group_mask("p,n,b,r,q,k")), "p,n,b,r,q,k != pst")
    allm = model.group_mask("all"); nf = model.never_free()
    ok(allm.sum() == model.NPAR - 2 * len(nf), f"all selects {allm.sum()} of {model.NPAR} with {len(nf)} never-free")
    ok(not any(allm[i] or allm[model.NF + i] for i in nf), "a never_free parameter is free")
    full = model.group_mask("full"); ok(not full[:model.EVP0].any() and full[model.EVP0:model.NF].any(), "full must be exactly the terms of the full evaluation")
    try: model.group_mask("nonsense"); raise AssertionError("unknown group accepted")
    except SystemExit: pass


@test("G2", "model.group_mask: every term of the evaluation is reachable by --free (INFO lists names shadowed by a group of the same name)")
def _():
    shadowed = []; union = np.zeros(model.NPAR, bool)
    for g in list(model.TERM_GROUPS) + list(model.TERM_OFS): union |= model.group_mask(g)
    nf = set(model.never_free()); nf |= {model.NF + i for i in nf}
    missing = [i for i in range(model.EVP0, model.NF) if not union[i] and i not in nf]
    ok(not missing, (f"{len(missing)} parameters can never be tuned, first: {model.param_name(missing[0] % model.NF)}") if missing else "")
    for n in model.TERM_OFS:
        lo, hi = model.term_range(n); exp = np.zeros(model.NPAR, bool); exp[lo:hi] = True; exp[model.NF + lo:model.NF + hi] = True
        for i in nf: exp[i] = False
        if not np.array_equal(model.group_mask(n), exp): shadowed.append(n)
    if shadowed: info(f"G2: --free <term> cannot select a single term whose name is also a group name: {', '.join(shadowed)}")


@test("G3", "model: tables_from_merged / merged_from_tables / flat / unflat round trips; round_flat idempotent and within 0.5")
def _():
    t = model.load_tables(); w = model.merged_from_tables(t); T = model.tables_from_merged(w, t["tempo"], t)
    for k in ("pst_mg", "pst_eg", "evp_mg", "evp_eg"): ok(np.array_equal(T[k], t[k]), f"{k} does not survive the round trip")
    ok((T["bp_mg"], T["bp_eg"], T["tempo"]) == (t["bp_mg"], t["bp_eg"], t["tempo"]), "bp / tempo")
    v = model.flat(w, t["tempo"]); w2, tp = model.unflat(v); ok(np.array_equal(w, w2) and tp == t["tempo"], "flat/unflat")
    rng = np.random.default_rng(5); vf = v + rng.normal(0, 20, v.size); vr, T1 = tune.round_flat(vf, t); vr2, T2 = tune.round_flat(vr, t)
    ok(np.array_equal(vr, vr2), "round_flat not idempotent"); ok(np.abs(vr - vf).max() <= 0.5 + 1e-9, f"rounding moved a value by {np.abs(vr - vf).max()}")


# ================================================================================================== A: apply
@test("A1", "apply_params.patch: random tables (evp and ppv) read back exactly, idempotent, text outside the tables untouched")
def _():
    src = open(model.ASM).read(); t = model.load_tables(); rng = np.random.default_rng(9)
    tab = {"pst_mg": t["pst_mg"] + rng.integers(-300, 300, 384), "pst_eg": t["pst_eg"] + rng.integers(-300, 300, 384),
           "evp_mg": t["evp_mg"] + rng.integers(-99, 99, model.EV_N), "evp_eg": t["evp_eg"] + rng.integers(-99, 99, model.EV_N),
           "bp_mg": -17, "bp_eg": 123, "tempo": -4}
    note = "; (micro test note)"; new = apply_params.patch(src, tab, note)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "eval.asm"); open(p, "w").write(new); r = model.load_tables(p)
    for k in ("pst_mg", "pst_eg", "evp_mg", "evp_eg"): ok(np.array_equal(r[k], tab[k]), f"{k} read-back differs")
    ok((r["bp_mg"], r["bp_eg"], r["tempo"]) == (-17, 123, -4), "bp/tempo defines")
    ok(apply_params.patch(new, tab, note) == new, "patching twice with the same data is not idempotent")
    a = src.index("pst_mg:\n"); e = src.index("evp_end:"); f = src.index("\nppv:", e); h = src.index("ppv_end:", f)
    n_a = new.index("pst_mg:\n"); n_e = new.index("evp_end:"); n_f = new.index("\nppv:", n_e); n_h = new.index("ppv_end:", n_f)
    strip = lambda s: __import__("re").sub(r"(?m)^(%ifndef (BP_MG|BP_EG|TEMPO)\n%define \2\s+)-?\d+", r"\1X", s)
    tuned = r"(?m)^; \(tuned by tuner/tune\.py: .*\n"                              # the note of the last tune goes with its tables
    head_old = re.sub(tuned, "", strip(src[:a])); head_new = strip(new[:n_a]).replace(note + "\n", "")
    ok(head_old == head_new, "text before the tables changed (beyond the note and the three defines)")
    ok(src[e:f] == new[n_e:n_f] and src[h:] == new[n_h:], "text between / after the tables changed")


@test("X6", "extract --qsearch: the resolved position passes the filters too (not in check, enough pieces, game not over)")
def _():
    lines = [f + " [0.5]" for f in ("r5k1/5ppp/8/8/2p5/8/5PPP/R5K1 b - -", "6k1/8/8/8/3n4/8/3R1PP1/6K1 w - -", "r5k1/5ppp/8/8/8/2p5/5PPP/R5K1 b - -")]    # end in mate or with five pieces
    rnd = random.Random(12); want = []
    for l in lines:
        q = extract.qsearch_leaf(chess.Board(l.split(" [")[0] + " 0 1")); ok(not any(q.legal_moves) or len(q.piece_map()) < 6, f"the fixture must end in mate or with few pieces: {l} {q.fen()}")
    while len(lines) < 400:
        b = chess.Board()
        for _ in range(rnd.randint(10, 100)):
            l = list(b.legal_moves)
            if not l: break
            b.push(rnd.choice(l))
        if b.is_check() or b.is_game_over() or len(b.piece_map()) < 6 or model.fen_features(b.fen()).special: continue
        lines.append(fen4(b.fen()) + " [0.5]"); q = extract.qsearch_leaf(chess.Board(fen4(b.fen()) + " 0 1"))
        if not q.is_check() and len(q.piece_map()) >= 6 and any(q.legal_moves) and not model.fen_features(q.fen()).special: want.append(fen4(q.fen()))
    ok(len(want) <= len(lines) - 3, "the fixture must hold leaves that cannot be used")
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "q.epd"); open(p, "w").write("\n".join(lines) + "\n"); out = os.path.join(td, "q.npz")
        run_extract(out, [p], "--qsearch", "--filter-in-check")
        n = len(np.load(out)["y"]); ok(n == len(set(want)), f"{n} positions stored, {len(set(want))} usable leaves")


@test("X7", "extract / tune: a feature set of another src/eval.asm is refused; a change of the tuned tables alone is accepted")
def _():
    src = open(model.ASM).read(); t = model.load_tables(); s0 = extract.fixed_stamp()
    tab = {k: (t[k] + 1 if isinstance(t[k], np.ndarray) else t[k] + 1) for k in ("pst_mg", "pst_eg", "evp_mg", "evp_eg", "bp_mg", "bp_eg", "tempo")}
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "eval.asm")
        open(p, "w").write(apply_params.patch(src, tab, "; (another tune)")); ok(extract.fixed_stamp(p) == s0, "new tables changed the stamp")
        code = open(model.__file__).read(); new = re.sub(r"(?m)^K_TUNE = [\d.]+", "K_TUNE = 9.9", code)
        ok(new != code and extract.stamp_code(new) == extract.stamp_code(code), "K_TUNE is part of the stamp")
        ok(extract.stamp_code('"""doc"""\ndef f(x):  # why\n    """doc"""\n\n    return x + 1\n') == extract.stamp_code("def f(x):\n    return x + 1\n") != extract.stamp_code("def f(x):\n    return x + 2\n"),
           "comments and docstrings must not count, code must")
        body = "def f(a):\n    x = 0\n    if a:\n        x = 1\n%sx = 2\n    return x\n"
        ok(extract.stamp_code(body % (8 * " ")) != extract.stamp_code(body % (4 * " ")) and extract.stamp_code('x = "a b"\n') != extract.stamp_code('x = "ab"\n'),
           "a line moved out of its block and a blank in a string must count")
        i = src.index("%define KS2_MGS"); open(p, "w").write(src[:i] + "%define KS2_MGS 99 ;" + src[i:]); ok(extract.fixed_stamp(p) != s0, "a KS2 constant did not change the stamp")
        e = os.path.join(td, "a.epd"); open(e, "w").write("\n".join(fen4(f) + " [0.5]" for f in nonspecial(check_eval.positions(60, 3))) + "\n")
        out = os.path.join(td, "a.npz"); run_extract(out, [e]); tune.load(out)
        z = dict(np.load(out)); z["stamp"] = np.array(["0" * 40]); np.savez(out, **z)
        try: tune.load(out)
        except SystemExit: return
        else: raise AssertionError("tune.load accepted a feature set of another source")


@test("X8", "tune.load: a feature set with other switches loads with them, and a note names each one that differs from the source")
def _():
    import contextlib, io
    cfg = model.cfg_mask(); src = model.load_cfg()
    try:
        with tempfile.TemporaryDirectory() as td:
            e = os.path.join(td, "a.epd"); open(e, "w").write("\n".join(fen4(f) + " [0.5]" for f in nonspecial(check_eval.positions(60, 3))) + "\n")
            out = os.path.join(td, "a.npz"); v = 1 - src["EV_KZONE"]
            for sw, want in ((",".join(f"{k}={x}" for k, x in src.items()), None), (",".join(f"{k}={v if k == 'EV_KZONE' else x}" for k, x in src.items()), f"EV_KZONE={v} (default {1 - v})")):
                run_extract(out, [e], "--switches", sw); model.load_cfg(); buf = io.StringIO()
                with contextlib.redirect_stdout(buf): tune.load(out)
                t = buf.getvalue()
                if want is None: ok("NOTE" not in t, "a note without a difference: " + t)
                else: ok(want in t and t.count("(default") == 1 and model.CFG["EV_KZONE"] == v, "note: " + t)
    finally: model.set_cfg(cfg)


@test("X9", "extract: .gz input, --drop-adjudicated also drops games ended by the move cap; cache_key follows source, files and options")
def _():
    import gzip
    fens = [fen4(f) for f in nonspecial(check_eval.positions(80, 5)) if sum(c.isalpha() for c in f.split()[0]) >= 6]; txt = "\n".join(f + " [0.25] game=a result=0" for f in fens) + "\n"
    g = [dict(x, adj=k) for x, k in zip(_make_games(4, 9), ("win", "draw", "len", None))]
    with tempfile.TemporaryDirectory() as td:
        p, z = os.path.join(td, "a.epd"), os.path.join(td, "a.epd.gz"); open(p, "w").write(txt); gzip.open(z, "wt").write(txt)
        d = []
        for f in (p, z): run_extract(f + ".npz", [f]); d.append(np.load(f + ".npz"))
        ok(len(d[0]["y"]) > 40 and all(np.array_equal(d[0][k], d[1][k]) for k in ("y", "indices", "data", "group")), "the .gz file gives another set")
        ok(set(d[0]["y"]) == {0.25}, "the label must win over result=")
        k = extract.cache_key([p], 1, 2); ok(k == extract.cache_key([p], 1, 2) and k != extract.cache_key([p], 1, 3) and k != extract.cache_key([z], 1, 2), "options / files")
        keep = model.ASM; q = os.path.join(td, "e.asm"); open(q, "w").write(open(keep).read().replace("pst_mg:", "; x\npst_mg:", 1))
        try: model.ASM = q; ok(k != extract.cache_key([p], 1, 2), "another source must change the key")
        finally: model.ASM = keep
        st = extract.work_games(([json.dumps(x) for x in g], 0, dict(cfg=model.cfg_mask(), keep_noisy=False, qsearch=False, max_cp=3000, min_pieces=6, per_game=0, seed=1, drop_adj=True)))[1]
        ok(st["adj"] == 3, f"{st['adj']} of 3 adjudicated games dropped")


@test("X11", "extract, labelled: broken positions are left out and counted; UTF-8 / UTF-16 marks, gzip by content; an archive stops the run")
def _():
    good = ["r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R3K2R w KQkq -", "r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R3K2R b Kq -", "4k3/p6p/8/8/4R3/8/PPPPPP2/4K3 b - -"]
    broken = {"kings": ["r3k2r/pp3ppp/2n5/3p4/3P4/2N1K3/PP3PPP/R3K2R w kq -", "r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R6R w kq -"],
              "board": ["r3k2r/pp3ppp/2n5/9/3P4/2N5/PP3PPP/R3K2R w - -", "r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP w - -", "r3k2r/pp3ppp/2n5/3x4/3P4/2N5/PP3PPP/R3K2R w - -",
                        "r3k2r/pp3ppp/2n5/314/3P4/2N5/PP3PPP/R3K2R w - -", "r3k2r/pp3ppp/2n5/3p13/3P4/2N5/PP3PPP/R3K2R w - -", "r3k2r/pp3ppp/2n5/3p.3/3P4/2N5/PP3PPP/R3K2R w - -"],
              "side to move": ["r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R3K2R W KQkq -"], "pawn on rank 1 or 8": ["r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R3K1pR w - -"],
              "castling rights": ["r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R3K2R w HAha -", "r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R3K3 w KQkq -", "r3k2r/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/R3K2R w KK -"],
              "king can be taken": ["4k3/p6p/8/8/4R3/8/PPPPPP2/4K3 w - -"]}
    for f in good + [fen4(f) for f in check_eval.positions(300, 8)[len(check_eval.FIXED):]]: ok(extract.fen_fault(f) is None, f"{f}: {extract.fen_fault(f)}")
    for why, F in broken.items():
        for f in F: ok(extract.fen_fault(f) == why, f"{f}: {extract.fen_fault(f)} instead of {why}")
    ok(extract.fen_fault(broken["king can be taken"][0], False) is None, "attacks=False")
    bad = [f for F in broken.values() for f in F]; txt = "\n".join(f + " [1.0]" for f in good + bad) + "\n0 1; sf11=0.0\n"
    import bz2, gzip, zipfile
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "a.epd"); first = None
        for data in (txt.encode(), b"\xef\xbb\xbf" + txt.encode(), txt.encode("utf-16"), gzip.compress(txt.encode()), gzip.compress(txt.encode("utf-16"))):
            open(p, "wb").write(data); o = run_extract(os.path.join(td, "o.npz"), [p]); z = np.load(os.path.join(td, "o.npz")); first = z["indices"] if first is None else first
            ok(len(z["y"]) == len(good) and np.array_equal(z["indices"], first), f"{len(z['y'])} positions: {o[-300:]}")
            ok(f"'bad_fen': {len(bad)}" in o and "'bad': 1" in o and "WARNING" in o and all(w in o for w in broken), o[-900:])
            d = labelled.load(p); ok(len(d.y) == len(good) + 1, f"labelled.load: {len(d.y)}")                        # it does not look for attacks
        zipfile.ZipFile(p, "w").writestr("x.epd", txt)
        for data in (open(p, "rb").read(), bz2.compress(txt.encode())):
            open(p, "wb").write(data)
            r = subprocess.run([sys.executable, os.path.join(HERE, "extract.py"), os.path.join(td, "o.npz"), p], capture_output=True, text=True)
            ok(r.returncode != 0 and "unpack it first" in r.stderr and "Traceback" not in r.stderr, r.stderr[-300:])
        g = _make_games(3, 4); lines = [json.dumps(x) for x in g]; o = dict(cfg=model.cfg_mask(), keep_noisy=False, qsearch=False, max_cp=3000, min_pieces=6, per_game=0, seed=1, drop_adj=False)
        a, b = extract.work_games((lines, 0, o))[1], extract.work_games((lines + [lines[0][:50], "[1]", '{"plies": 3}'], 0, o))[1]
        ok(b["bad"] == 3 and a["kept"] == b["kept"] > 0, f"lines that are no game: {b}")


@test("X12", "extract: games that repeat another one are counted over all files, a failed or dropped game is not; the feature set does not change")
def _():
    g = _make_games(10, 14); t = [json.dumps(x) for x in g]                                 # games 3 and 8 failed, 2 4 7 9 are adjudicated
    other = json.dumps(dict(g[0], result_white=1.0 - g[0]["result_white"], who="A_black"))  # the same moves in another record
    with tempfile.TemporaryDirectory() as td:
        def run(name, *files, args=()):
            ps = []
            for i, ls in enumerate(files):
                ps.append(os.path.join(td, f"{name}{i}.jsonl")); open(ps[-1], "w").write("\n".join(ls) + "\n")
            return run_extract(os.path.join(td, name + ".npz"), ps, *args), np.load(os.path.join(td, name + ".npz"))
        o, z = run("a", t); ok("repeat another" not in o, o[-300:])
        o, y = run("b", t, [other, t[1], t[3], t[1]]); ok("WARNING: 3 of 11 games repeat" in o, o[-500:])
        ok(all(np.array_equal(z[k], y[k]) for k in ("indices", "data", "group", "hash") if k in z.files) and len(z["y"]) == len(y["y"]), "repeated games add positions")
        o, _ = run("c", t, [t[2]], args=("--drop-adjudicated",)); ok("repeat another" not in o, "a dropped game was counted")
    st = [extract.work_games((x, 0, dict(cfg=model.cfg_mask(), keep_noisy=False, qsearch=False, max_cp=3000, min_pieces=6, per_game=0, seed=1, drop_adj=False)))[1]["game_keys"] for x in (t, [other])]
    ok(len(st[0]) == 8 == len(set(st[0])) and st[1] == st[0][:1], "game_key")


def _phase(fen):
    """the game phase from python-chess"""
    b = chess.Board(fen4(fen) + " 0 1"); return min(24, sum(w * len(b.pieces(p, c)) for p, w in ((2, 1), (3, 1), (4, 2), (5, 4)) for c in (True, False)))


@test("X13", "phase balance: fen_phase, the target, the shares: the best reachable for the share F (against bisection), whole phases, empty phases")
def _():
    F = check_eval.positions(400, 12)
    ok(all(extract.fen_phase(f) == _phase(f) == min(model.fen_features(f).phase, 24) for f in F), "fen_phase")
    T = extract.PHASE_TARGET; ok(abs(T.sum() - 1) < 1e-12 and (T > 0).all() and T.argmax() == 16, "target")
    raw = [0.05 + 0.95 * (1 - (16 - p) ** 2 / 256) for p in range(17)] + [1 - 7 * (p - 16) ** 2 / 512 for p in range(17, 25)]
    raw = [x * {13: 0.9, 15: 0.9, 17: 0.778, 19: 0.582, 21: 0.386, 23: 0.19}.get(p, 1) for p, x in enumerate(raw)]
    ok(np.allclose(T, np.array(raw) / sum(raw), rtol=1e-12), "target formula")
    rng = np.random.default_rng(3)
    for k in range(300):
        n = np.floor(rng.gamma(0.5, 1000, 25)); n[rng.random(25) < [0, 0.3, 0.9][k % 3]] = 0
        if not n.any(): continue
        f = float(rng.choice([1e-4, 0.05, 0.25, 0.5, 0.9, 0.999])); s = extract.phase_shares(n, f)
        ok(((s > 0) & (s <= 1)).all() and abs((s * n).sum() - f * n.sum()) < 1e-6 * n.sum(), f"case {k}: keeps {(s * n).sum() / n.sum()} instead of {f}")
        lo, hi = 0.0, 1e12
        for _ in range(200):
            c = (lo + hi) / 2
            if np.minimum(n, c * T).sum() < f * n.sum(): lo = c
            else: hi = c
        ok(np.allclose(s * n, np.minimum(n, hi * T), rtol=1e-6, atol=1e-6), f"case {k}: not the water level of the bisection")
    s = extract.phase_shares(T * 1e6 * np.linspace(1, 3, 25), 0.01); x = s * T * np.linspace(1, 3, 25); ok(np.allclose(x / x.sum(), T), "a small share must be exactly on target")
    ok((extract.phase_shares(np.zeros(25), 0.5) == 1).all() and (extract.phase_shares(T, 0) == 1).all(), "no positions / off")


@test("X14", "extract --phase-balance: a subset with the same features, labels and groups, the same for any number of workers and with a cache; games: before --per-game")
def _():
    F = [f for f in dict.fromkeys(fen4(f) for f in check_eval.positions(2500, 21)) if extract.fen_fault(f) is None and sum(c.isalpha() for c in f.split()[0]) >= 6]
    rnd = random.Random(4); lines = [f"{f} [{y}] game=g{i // 7}" for i, f in enumerate(F) for y in ((0.0, 1.0, 0.5, 1.0) if i % 5 == 0 else (rnd.choice((0.0, 0.5, 1.0)),))]; rnd.shuffle(lines)
    def part(z, m):
        """the rows m (boolean) of a feature set, all arrays"""
        e = np.repeat(m, np.diff(z["indptr"])); n = len(m)
        return {k: np.r_[0, np.cumsum(np.diff(z["indptr"])[m])] if k == "indptr" else z[k][e] if k in ("indices", "data") else z[k] if len(z[k]) != n else z[k][m] for k in z.files}
    def equal(a, z): return set(a) == set(z.files) and all(np.array_equal(a[k], z[k], equal_nan=a[k].dtype.kind == "f") for k in a)
    def same(a, b): return a.files == b.files and all(np.array_equal(a[k], b[k], equal_nan=a[k].dtype.kind == "f") for k in a.files)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "a.epd"); open(p, "w").write("\n".join(lines) + "\n"); n = 0
        def run(*a, src=(p,)):
            nonlocal n
            n += 1; f = os.path.join(td, f"{n}.npz"); t = run_extract(f, list(src), *a); z = np.load(f); return t, z
        t0, z0 = run(); ok("--phase-balance" not in t0 and "target" not in t0, "off, but it reports phases")
        t, z = run("--phase-balance", "0.3")
        count = np.bincount([_phase(l) for l in lines], minlength=25); share = extract.phase_shares(count, 0.3)
        o = {"seed": 1, "phase_keep": share.tolist()}; stored = nonspecial(dict.fromkeys(fen4(l) for l in lines)); m = np.array([extract.phase_kept(f, o) for f in stored])
        ok(len(m) == len(z0["y"]) and 0 < m.sum() < len(m) and equal(part(z0, m), z), "not the drawn rows of the whole set, with their features, labels (means of repeated positions) and groups")
        got = np.bincount(np.minimum([_phase(l) for l in lines if extract.phase_kept(l, o)], 24), minlength=25); sd = np.sqrt(count * share * (1 - share)) * 2 + 1      # repeated lines: a larger spread
        ok((abs(got - count * share) < 5 * sd).all(), "the draw does not follow the shares")
        u = [extract.phase_kept(f, {"seed": 1, "phase_keep": [0.5] * 25}) == extract.phase_kept(f, {"seed": 2, "phase_keep": [0.5] * 25}) for f in F]; ok(0.4 < np.mean(u) < 0.6, "seeds are not independent")
        ok("target" in t and f"{len(lines)} positions counted" in t, t[-600:])
        w2 = run("--phase-balance", "0.3", "--workers", "2")[1]; ok(same(z, w2), "2 workers give another set")
        cd = os.path.join(td, "cache"); a = run("--cache-dir", cd)[1]; ok(same(a, z0), "cache, off")
        for sh in ("0.3", "0.6", "0.3"): ok(same(run("--cache-dir", cd, "--phase-balance", sh)[1], run("--phase-balance", sh)[1]), f"cache with another share ({sh})")
        ok(same(run("--cache-dir", cd, "--phase-balance", "0.3", "--seed", "5")[1], run("--phase-balance", "0.3", "--seed", "5")[1]), "cache with another seed")
        # the position decides, before the quiescence search
        q = run("--phase-balance", "0.5", "--qsearch", "--filter-in-check", "--limit", "400")[0]; ok(re.search(r"'phase_cut': [1-9]", q) is not None, q[-500:])
        # games: the draw comes first, then --per-game; the count sees every candidate
        g = _make_games(40, 23); gp = os.path.join(td, "g.jsonl"); open(gp, "w").write("\n".join(json.dumps(x) for x in g) + "\n")
        c = _expected_game_rows(g); zg = run(src=(gp,))[1]; t, zb = run("--phase-balance", "0.5", src=(gp,)); zc = run("--phase-balance", "0.5", "--per-game", "3", src=(gp,))[1]
        cnt = np.bincount([_phase(f) for _, f, _ in c], minlength=25)               # without the special positions, which the count of the script includes
        ok(int(re.search(r"(\d+) positions counted", t)[1]) == len(c), f"counted: {t[-500:]} instead of {len(c)}")
        o = {"seed": 1, "phase_keep": extract.phase_shares(cnt, 0.5).tolist()}; m = np.array([extract.phase_kept(f, o) for f in dict.fromkeys(fen4(f) for _, f, _ in c)])
        ok(len(m) == len(zg["y"]) and equal(part(zg, m), zb), "games: not the drawn rows of the whole set")
        pb, pc = (np.bincount(np.unique(x["group"], return_inverse=True)[1]) for x in (zb, zc))
        ok(pc.max() == 3 and np.array_equal(pc, np.minimum(pb, 3)), "--per-game is not applied to what the draw leaves")
        for bad in ("1", "-0.1", "2", "nan"):
            r = subprocess.run([sys.executable, os.path.join(HERE, "extract.py"), os.path.join(td, "x.npz"), p, "--phase-balance", bad], capture_output=True, text=True)
            ok(r.returncode != 0 and "--phase-balance" in r.stderr and "Traceback" not in r.stderr and not os.path.exists(os.path.join(td, "x.npz")), f"{bad}: {r.stderr[-300:]}")


@test("M5", "model.use_asm: tables, constants and fixed tables of another eval.asm, and back")
def _():
    keep = model.ASM; src = open(keep).read(); f = check_eval.positions(40, 6)[-1]; v0 = model.int_eval(f, model.load_tables()); off0 = model.pair_offset(f); b0 = model.IN["IN_BIAS"]
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "e.asm"); s = src
        for n, x in (("IN_BIAS", 7), ("KS2_TH", 12345)): s, k = re.subn(rf"(?m)^(%ifndef {n}\n%define {n}\s+)-?\d+", rf"\g<1>{x}", s); ok(k == 1, n)
        i, j = s.index(";;PAIRS-BEGIN"), s.index(";;PAIRS-END"); s = s[:i] + re.sub(r"(?m)^(\s*dw )(.*)$", lambda m: m[1] + ",".join("0" for _ in m[2].split(",")), s[i:j]) + s[j:]
        open(p, "w").write(s)
        try:
            import ks2
            model.use_asm(p); ok(model.IN["IN_BIAS"] == 7 and ks2.K["TH"] == 12345 and model.pair_offset(f) == (0, 0), "a value of the other file is missing")
        finally: model.use_asm(keep)
    ok(model.IN["IN_BIAS"] == b0 and model.pair_offset(f) == off0 and model.int_eval(f, model.load_tables()) == v0, "not restored")


@test("A2", "apply_params: one note of the last tune, a note for a build with other switches, another number of terms is refused")
def _():
    t = model.load_tables(); src = open(model.ASM).read(); n = lambda d: f"; (tuned by tuner/tune.py: 2026-01-0{d}, test)"
    s = apply_params.patch(apply_params.patch(src, t, n(1)), t, n(2)); ok(s.count("; (tuned by tuner/tune.py:") == 1 and n(2) in s, "notes pile up")
    tab = tune.tables_json({k: t[k] for k in ("pst_mg", "pst_eg", "evp_mg", "evp_eg", "bp_mg", "bp_eg", "tempo")}); keep = model.cfg_mask(); model.load_cfg(); sw = model.cfg_text(); x = 1 - model.CFG["EV_SPACE"]; model.set_cfg(keep)
    P = dict(tables=tab, loss=dict(asm_val=.05, rounded_val=.049), positions_train=1, positions_val=1, K=2.0, prior=1.0, free="all", switches=re.sub(r"EV_SPACE=\d", f"EV_SPACE={x}", sw))
    with tempfile.TemporaryDirectory() as td:
        def go(P):
            json.dump(P, open(os.path.join(td, "p.json"), "w"))
            return subprocess.run([sys.executable, os.path.join(HERE, "apply_params.py"), os.path.join(td, "p.json"), "--out-dir", td], capture_output=True, text=True)
        r = go(P); ok(r.returncode == 0 and f"defaults of the source: -DEV_SPACE={x}\n" in r.stdout, r.stdout + r.stderr)
        r = go(dict(P, switches=", ".join(w for w in sw.split(", ") if not w.startswith("EV_KZONE="))))       # written before the switch existed
        ok(r.returncode == 0 and "defaults of the source: -DEV_KZONE=0\n" in r.stdout, r.stdout + r.stderr[-200:])
        r = go(dict(P, switches=sw)); ok(r.returncode == 0 and "other switches" not in r.stdout, r.stdout)
        r = go(dict(P, tables=dict(tab, evp_mg=tab["evp_mg"][1:]))); ok(r.returncode != 0 and "another set of terms" in r.stderr, r.stderr[-200:])


def cli(script, *a):
    r = subprocess.run([sys.executable, os.path.join(HERE, script + ".py"), *map(str, a)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


@test("X10", "every script: a wrong path or argument stops it before the work, with a message and not with a traceback")
def _():
    with tempfile.TemporaryDirectory() as td:
        p = lambda *x: os.path.join(td, *x)
        fens = [fen4(f) for f in nonspecial(check_eval.positions(700, 8)) if sum(c.isalpha() for c in f.split()[0]) >= 6]
        open(p("a.epd"), "w").write("\n".join(f"{f} [{(i % 3) / 2}]" for i, f in enumerate(fens)) + "\n"); E = ENG[0]; bad = p("no", "x")
        rc, o = cli("extract", p("d"), p("a.epd"), "--boards"); ok(rc == 0 and os.path.exists(p("d.npz")) and "d.npz" in o, "OUT without .npz: " + o[-200:]); D = p("d.npz")
        for x in (("extract", bad, p("a.epd")), ("extract", p("n"), p("a.epd"), p("none")), ("extract", p("n"), "--sources", p("none")), ("extract", p("n"), p("a.epd"), "--switches", "EV_SPACE=x"),
                  ("tune", D, "--out", bad), ("tune", p("none")), ("tune", p("a.epd")), ("tune", D, "--norm-scale", "as"), ("tune", D, "--norm-scale", "-1"), ("tune", D, "--prior-sweep", "1,x"), ("tune", D, "--asm", bad),
                  ("fit_ks2", D, "--out", bad), ("fit_ks2", D), ("pp_report", D, "--out", bad), ("pp_report", bad), ("cand_report", D, "--out", bad), ("cand_report", D, "--cand", "cand,sibera"),
                  ("cand_report", D, "--cand", "group:foo"), ("cand_report", D, "--cand", "closed:cnt", "--pieces", "X"), ("pairs_report", bad),
                  ("fit_scale", "--engine", E), ("fit_scale", "--engine", E, "--data", p("a.epd"), "--out", bad), ("fit_scale", "--engine", bad, "--data", p("a.epd")), ("fit_scale", "--engine", E, "--data", bad),
                  ("fit_scale", "--engine", E, "--tb", td), ("fit_scale", "--engine", E, "--tb", bad), ("fit_scale", "--engine", E, "--tb", td, "--classes", "KXvK"), ("fit_special", "--tb", td), ("fit_special", "--tb", td, "--out", bad),
                  ("fit_init", "--engine", E, "--data", p("a.epd"), "--out", bad), ("fit_init", "--engine", bad, "--data", p("a.epd")), ("fit_init", "--engine", E, "--data", bad), ("fit_init", "--engine", E, "--data", p("a.epd"), "--val", 0),
                  ("fit_tables", "kzone", "--engine", E, "--data", p("a.epd"), "--out", bad), ("fit_tables", "kzone", "--engine", bad, "--data", p("a.epd"), "--out", p("w")), ("fit_tables", "kzone", "--engine", E, "--data", bad, "--out", p("w")),
                  ("fit_tables", "kzone", "--engine", E, "--data", p("a.epd"), "--out", p("w"), "--steps", 0),
                  ("fit_tables", "both", "--engine", E, "--data", p("a.epd"), "--out", bad), ("fit_tables", "both", "--engine", E, "--data", p("a.epd"), "--out", td), ("fit_tables", "mix", td, "--step", 50, "--out", td),
                  ("fit_tables", "mix", bad, "--step", 50, "--out", td), ("engine_report", "--engines", E, bad, "--data", p("a.epd")), ("engine_report", "--engines", E, "--data", bad),
                  ("eg_report", "--engine", bad, p("a.epd")), ("eg_report", "--engine", E, "--ab", bad, p("a.epd")), ("eg_report", "--engine", E, bad), ("check_eval", "--engine", bad), ("check_eval", "--engine", E, "--fens", bad),
                  ("check_eval", "--engine", E, "--asm", bad), ("resolve", "--engine", bad, p("a.epd"), "--out", p("r")), ("resolve", "--engine", E, p("a.epd"), "--out", bad), ("apply_params", bad), ("apply_params", p("a.epd"), "--src", bad),
                  ("selftest", "--engine", bad)):
            rc, o = cli(*x); ok(rc != 0 and "Traceback" not in o and "Warning" not in o and "newton" not in o and "epoch" not in o, f"{x[0]} {' '.join(map(str, x[1:]))}: exit code {rc}\n{o[-300:]}")
        ok(not os.path.exists(p("n.npz")), "extract.py wrote a file although an input is missing")


@test("C3", "fit_init / fit_scale --cache: the file is used again, also when its name has no .npz")
def _():
    with tempfile.TemporaryDirectory() as td:
        d = os.path.join(td, "a.epd"); open(d, "w").write("\n".join(f"{fen4(f)} [{(i % 3) / 2}]" for i, f in enumerate(check_eval.positions(900, 9))) + "\n")
        for s in ("fit_init", "fit_scale"):
            x = (s, "--engine", ENG[0], "--data", d, "--val", ".3", "--cache", os.path.join(td, s)); a, b = cli(*x), cli(*x)
            ok(a[0] == b[0] == 0 and "to reduce" in a[1] and "to reduce" not in b[1], f"{s}: {b[1][:300]}"); ok(a[1].splitlines()[-1] == b[1].splitlines()[-1], f"{s}: another result from the cache")


@test("A3", "apply_params --revert: only the file it patched, not after a later change of the source; --src has an original of its own")
def _():
    t = model.load_tables(); tab = tune.tables_json({k: t[k] for k in ("pst_mg", "pst_eg", "evp_mg", "evp_eg", "bp_mg", "bp_eg", "tempo")}); src = open(model.ASM).read()
    P = dict(tables=dict(tab, tempo=tab["tempo"] + 1), loss=dict(asm_val=.05, rounded_val=.049), positions_train=1, positions_val=1, K=2.0, prior=1.0, free="all"); main_backup = os.path.join(HERE, "eval.asm.orig")
    had = os.path.exists(main_backup) and open(main_backup).read()
    with tempfile.TemporaryDirectory() as td:
        j, f = os.path.join(td, "p.json"), os.path.join(td, "e.asm"); json.dump(P, open(j, "w")); open(f, "w").write(src); rd = lambda: open(f).read()
        ok(cli("apply_params", j, "--src", f)[0] == 0 and rd() != src, "not patched"); ok(cli("apply_params", "--revert", "--src", f)[0] == 0 and rd() == src, "not restored"); ok(cli("apply_params", "--revert", "--src", f)[0] == 0 and rd() == src, "second revert")
        cli("apply_params", j, "--src", f); mine = rd() + "; an edit\n"; open(f, "w").write(mine)
        rc, o = cli("apply_params", "--revert", "--src", f); ok(rc != 0 and rd() == mine and "Traceback" not in o, "a later change was dropped"); ok(cli("apply_params", "--revert", "--src", f, "--force")[0] == 0 and rd() == src, "--force")
    ok((os.path.exists(main_backup) and open(main_backup).read()) == had, "the original of src/eval.asm was touched")


@test("G4", "pp_report / cand_report --max-n: whole games, never more positions than asked for")
def _():
    from pp_report import whole_games
    g = np.random.default_rng(3).integers(0, 400, 9000)
    for m in (50, 900, 5000):
        r = whole_games(g, m, 1); k = np.unique(g[r]); ok(m * .8 - 40 < len(r) <= m and np.array_equal(r, np.where(np.isin(g, k))[0]), f"{len(r)} rows for {m}")


@test("R3", "resolve.py refuses an engine whose evaluation is not that of src/eval.asm (its quiescence search reads the source)")
def _():
    real, argv, cfg = check_eval.engine_evals, sys.argv, model.cfg_mask()
    with tempfile.TemporaryDirectory() as td:
        g = os.path.join(td, "g.jsonl"); open(g, "w").write("")
        try:
            check_eval.engine_evals = lambda e, f: [v + 1 for v in real(e, f)]; sys.argv = ["resolve.py", "--engine", ENG[0], g, "--out", os.path.join(td, "o.epd"), "--workers", "1"]
            try: resolve.main(); said = ""
            except SystemExit as e: said = str(e)
        finally: check_eval.engine_evals, sys.argv = real, argv; model.set_cfg(cfg)
        ok("another evaluation" in said and not os.path.exists(os.path.join(td, "o.epd")), f"accepted: {said}")


@test("T9", "tune.run_newton: the exact minimum (gradient zero, not above a long L-BFGS run), penalty and frozen parameters respected")
def _():
    d = synth(6000, 300, 21); v0, _t = model.initial_flat(); free = model.group_mask("n,b,mob,tempo"); s0 = tune.scores(d, v0)
    obj = tune.Objective(d, 2.0, v0, free, tune.prior_curvature(d, s0, 2.0, 5.0)); x0 = v0[obj.idx].copy(); g0 = np.abs(obj(x0)[1]).max()
    x, _v, it = tune.run_newton(obj, x0, lambda x: 0.0, None, lambda s: None)
    from scipy.optimize import minimize
    r = minimize(lambda x: tuple(1e5 * q for q in obj(x)), x0, jac=True, method="L-BFGS-B", options={"maxiter": 6000, "maxfun": 20000, "ftol": 1e-15, "gtol": 1e-9})
    ok(np.abs(obj(x)[1]).max() < 1e-4 * g0, f"gradient {np.abs(obj(x)[1]).max():.1e}, start {g0:.1e}")
    ok(obj(x)[0] <= r.fun / 1e5 + 1e-10, f"objective {obj(x)[0]:.10f} above that of L-BFGS {r.fun / 1e5:.10f}"); ok(it < 60, f"{it} iterations: stopped at the limit, not at the minimum")
    ok(np.array_equal(obj.full(x)[~free], v0[~free]), "a frozen parameter moved")


@test("T11", "newton.round_plane: close to the best integers (exhaustive search), never above plain rounding; tune.round_best on a value with large counts")
def _():
    import itertools, newton
    rng = np.random.default_rng(8); tot = np.zeros(3); grid = np.array(list(itertools.product(range(-3, 4), repeat=4)), float)
    for _k in range(60):
        A = rng.normal(size=(40, 4)) * np.array([1, 1, 6, 25]) + rng.normal(size=(40, 1)) * np.array([4, 0, 6, 25]); H = A.T @ A; x = rng.normal(0, 20, 4)
        cost = lambda z: float((z - x) @ H @ (z - x))
        E = np.rint(x) + grid - x; best = np.einsum("ij,jk,ik->i", E, H, E).min(); z = newton.round_plane(x, H)
        ok(np.array_equal(z, np.rint(z)), "not integers"); ok(cost(z) <= cost(np.rint(x)) + 1e-6, "worse than plain rounding"); tot += [best, cost(z), cost(np.rint(x))]
    ok(tot[1] < 1.3 * tot[0] and tot[1] < 0.6 * tot[2], f"best {tot[0]:.0f}, round_plane {tot[1]:.0f}, plain {tot[2]:.0f}")
    d = synth(4000, 200, 31); v0, t = model.initial_flat(); lo = model.term_range("pp_king_us_w")[0]; a = model.term_range("passed")[0]
    n = rng.integers(0, 4, d.n).astype(float); X = d.X.csr().tolil(); X[:, lo] = (n * 20 + rng.integers(-3, 4, d.n))[:, None]; X[:, a] = n[:, None]; d.X = X.tocsr(); d.ph[:] = 1.0
    v = v0.copy(); v[lo] += 0.45; v[a] += 0.3; d = tune.Data(d.X, d.ph, d.stm, d.y, d.cp, d.grp); d.y = expit(2.0 * tune.scores(d, v) / 400)
    w, T, f0, f1 = tune.round_best(d, v, t, 2.0); e = lambda q: float(np.std(tune.scores(d, q) - tune.scores(d, v)))
    ok(f1 < 0.1 * f0 and e(w) < 0.35 * e(tune.round_flat(v, t)[0]), f"loss {f0:.2e} -> {f1:.2e}, error {e(tune.round_flat(v, t)[0]):.2f} -> {e(w):.2f} cp")
    ok(np.array_equal(tune.round_best(d, v0.copy(), t, 2.0)[0], v0), "integers were changed")


@test("T12", "counts.Counts: products, rows, columns == scipy for sorted, mixed, repeated and no rows, from memory, a file and a packed file; a changed file stops")
def _():
    rng = np.random.default_rng(8); n, nf = 1000, 300; keep = counts.BLOCK, counts.THREADS
    S = sp.random(n, nf, 0.05, "csr", random_state=4, data_rvs=lambda k: rng.integers(-300, 300, k)).astype(np.int16)
    S = sp.vstack([S[:200], sp.csr_matrix((130, nf), dtype=np.int16), S[330:]], format="csr")              # empty positions, more than a block of them
    rows = {"all": None, "sorted": np.flatnonzero(rng.random(n) < 0.9), "few": np.array([3, 64, 999]), "mixed": rng.permutation(n)[:700], "repeated": rng.integers(0, n, 1500),
            "repeated, sorted": np.sort(rng.integers(0, n, 1500)), "mask": rng.random(n) < 0.3, "none": np.zeros(0, int), "one block": np.arange(64, 128), "empty ones": np.arange(200, 330)}
    with tempfile.TemporaryDirectory() as td:
        f, p = os.path.join(td, "a.npz"), os.path.join(td, "p.npz"); arr = dict(first=np.arange(7), data=S.data, indices=S.indices.astype(np.int16), indptr=S.indptr.astype(np.int64))
        np.savez(f, **arr); np.savez_compressed(p, **arr); got = {}
        for name in (f, p):
            z = np.load(name); a, b = counts.stored(name, z, "data"), counts.stored(name, z, "indices"); got[name] = counts.Counts(a, b, z["indptr"], nf)
            ok(isinstance(a, counts.FileArray) == (name == f), "which file is read in blocks")
        try:
            for (src, X), counts.BLOCK, counts.THREADS in itertools.product((("scipy", counts.Counts.of(S)), ("file", got[f]), ("packed", got[p])), (64, 999, 1000, 5000), (1, 3)):
                for name, r in rows.items():
                    Y, R = (X, S) if r is None else (X[r], S[r]); R = R.astype(float); what = f"{src}, {name}, block {counts.BLOCK}"; ok(Y.shape == R.shape, what)
                    W, w, G = rng.normal(size=(nf, 2)), rng.normal(size=nf), rng.normal(size=(R.shape[0], 3)); cols = rng.permutation(nf)[:40]
                    ok(np.array_equal(Y @ W, R @ W) and np.array_equal(Y @ w, R @ w), what + ": X @ W"); ok(np.allclose(Y.tdot(G), R.T @ G, rtol=1e-12, atol=1e-9), what + ": X' @ G")
                    ok((Y.csr() != R).nnz == 0 and (Y.csr(cols, np.float32) != R[:, cols]).nnz == 0, what + ": csr")
                    ok(np.array_equal(Y.lens(), np.diff(R.indptr)) and np.array_equal(Y.occurs(), np.bincount(R.indices, minlength=nf)), what + ": lens, occurs")
                    if R.shape[0] > 5:
                        q = rng.integers(0, R.shape[0], 90); ok(np.array_equal(Y[q] @ W, R[q] @ W), what + ": rows of rows")
        finally: counts.BLOCK, counts.THREADS = keep
        for change in (lambda: np.savez(f, **dict(arr, first=np.arange(9))), lambda: os.remove(f)):
            change()
            try: got[f] @ np.zeros((nf, 2)); raise AssertionError("a changed file was read")
            except SystemExit as e: ok("while it was in use" in str(e), str(e))
        np.savez(f, **arr); b = bytearray(open(f, "rb").read()); b[b.index(S.data.tobytes()[:64]) + 40] ^= 1; open(f, "wb").write(b)
        try: tune.load(f); raise AssertionError("a damaged file was loaded")
        except SystemExit as e: ok("is not a feature set" in str(e), str(e))


@test("T10", "tune.py --lam: K belongs to the blended target")
def _():
    d = synth(4000, 200, 5); rng = np.random.default_rng(3); v0, _t = model.initial_flat(); s = tune.scores(d, v0)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "l.npz"); cp = 0.4 * s + rng.normal(0, 30, d.n)
        np.savez(p, indptr=d.X.indptr, indices=d.X.indices, data=d.X.data, phase=np.rint(d.ph * 24), stm=d.stm, y=d.y, cp=cp, group=d.grp, sf=d.sf, cfg=np.array([model.cfg_mask()]),
                 ks2mg=d.ks2[0], ks2eg=d.ks2[1], pmg=d.po[0], peg=d.po[1])
        out = os.path.join(td, "l.json")
        r = subprocess.run([sys.executable, os.path.join(HERE, "tune.py"), p, "--out", out, "--free", "tempo", "--lam", "0.7", "--val", "0.2", "--epochs", "20"], capture_output=True, text=True)
        ok(r.returncode == 0, r.stdout[-300:] + r.stderr[-300:]); K = json.load(open(out))["K"]
        tr, _va = tune.split(tune.load(p), 0.2, 1); st = tune.scores(tr, v0); Kc = tune.fit_k(tr, tr.cp, tr.y); want = tune.fit_k(tr, st, 0.3 * tr.y + 0.7 * expit(Kc * tr.cp / 400))
        ok(abs(K / want - 1) < 1e-3, f"K {K:.4f}, the blended target wants {want:.4f}")


# ================================================================================================== C: integer constants
@test("C1", "intfit.search: finds the minimum on a ridge where coordinate descent stops")
def _():
    rng = np.random.default_rng(4); n = 4000; pawns = rng.integers(6, 17, n).astype(float); A = np.stack([pawns, -np.ones(n), rng.integers(0, 2, n)], 1); true = np.array([7, 71, 12])
    y = A @ true; names = ("a", "b", "c"); lim = {k: (-400, 400) for k in names}; c0 = dict.fromkeys(names, 0)
    resid = lambda c: (A @ np.array([c[k] for k in names]) - y) / np.sqrt(n); loss = lambda c: float(resid(c) @ resid(c))
    l1, c1 = intfit.descend(loss, c0, names, lim, (32, 16, 8, 4, 2, 1)); l2, c2 = intfit.search(resid, c0, names, lim, (32, 16, 8, 4, 2, 1))
    ok([c1[k] for k in names] != list(true), "the fixture must stop coordinate descent"); ok([c2[k] for k in names] == list(true), f"found {c2}")


@test("C2", "fit_special: planted EG2_* constants are found again (labels without a tablebase)")
def _():
    import contextlib, io, math, fit_special
    T = dict(EG2_QR=780, EG2_QEDGE=6, EG2_QCLOSE=31, EG2_RB=60, EG2_RN=15, EG2_REDGE=19, EG2_RNFAR=12); real, tbp, argv, cfg = model.eg2_consts, fit_special.tb_positions, sys.argv, model.cfg_mask()
    def fake(_tb, classes, n, seed):
        rnd = random.Random(f"{seed}{classes}"); out = []; t = model.load_tables(); model.eg2_consts = lambda: T
        while len(out) < n:
            w, b = classes[0].split("v")
            if rnd.random() < 0.5: w, b = b, w
            sq = rnd.sample(range(64), 4); B = chess.Board(None)
            for q, (col, p) in zip(sq, [(True, x) for x in w] + [(False, x) for x in b]): B.set_piece_at(q, chess.Piece("PNBRQK".index(p) + 1, col))
            B.turn = rnd.random() < 0.5
            if not B.is_valid() or B.is_check(): continue
            v = model.special_eval(B.fen(), t); out.append((B.fen(), 1 / (1 + math.exp(-model.K_TUNE * (v if B.turn else -v) / 400))))
        model.eg2_consts = real; return out
    with tempfile.TemporaryDirectory() as td:
        o = os.path.join(td, "s.json")
        try:
            fit_special.tb_positions = fake; sys.argv = ["fit_special.py", "--tb", ".", "--n", "800", "--out", o]
            with contextlib.redirect_stdout(io.StringIO()): fit_special.main()
        finally: fit_special.tb_positions, model.eg2_consts, sys.argv = tbp, real, argv; model.set_cfg(cfg)
        got = json.load(open(o)); ok(got == T, f"found {got}")


# ================================================================================================== N: eval scale normalisation (tune.py --norm-scale)
def _drift_npz(td, n=3000, seed=71, amp=1.4):
    """labels come from an eval whose TERMS (not the piece-square tables) are `amp` times larger: tuning has to grow the terms, i.e. mean|eval| drifts"""
    fens = []; seen = set()
    for f in check_eval.positions(int(n * 1.6), seed):
        k = fen4(f)
        if k in seen or model.fen_features(f).special: continue
        seen.add(k); fens.append(k)
    fens = fens[:n]
    pre = os.path.join(td, "pre.epd"); open(pre, "w").write("\n".join(f"{f}; [0.5]" for f in fens) + "\n")
    run_extract(os.path.join(td, "pre.npz"), [pre], "--min-pieces", "0"); d = tune.load(os.path.join(td, "pre.npz"))
    v0, _t = model.initial_flat(); v1 = v0.copy()
    for lo, hi in ((model.EVP0, model.NF), (model.NF + model.EVP0, 2 * model.NF)): v1[lo:hi] *= amp
    y = expit(tune.scores(d, v1) / 400.0)
    lab = os.path.join(td, "lab.epd"); open(lab, "w").write("\n".join(f"{f}; [{yy:.4f}]" for f, yy in zip(fens, y)) + "\n")
    out = os.path.join(td, "lab.npz"); run_extract(out, [lab], "--min-pieces", "0"); return out


def _run_tune(npz, out, *args):
    r = subprocess.run([sys.executable, os.path.join(HERE, "tune.py"), npz, "--out", out, "--optimizer", "lbfgs", "--epochs", "200", "--prior", "10", "--k", "1.0",
                        "--val", "0.2", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
    return r.returncode, r.stdout.decode(), (json.load(open(out)) if r.returncode == 0 else None)


def _mae_of_tables(npz, T):
    """mean|eval| of the tables of a params.json over the data: independent of tune.py's own bookkeeping (tables -> merged values -> scores)"""
    d = tune.load(npz); t = model.load_tables()
    tab = {k: (np.array(v, np.int64) if isinstance(v, list) else int(v)) for k, v in T.items()}
    w = model.merged_from_tables({**tab, "matmg": t["matmg"], "mateg": t["mateg"]})
    return float(np.mean(np.abs(tune.scores(d, model.flat(w, tab["tempo"])))))


@test("N1", "tune.scale_to: exact factor (scores() is linear), mean|eval| hits the target, tiny factors are skipped, scores(c*v) == c*scores(v)")
def _():
    d = synth(3000, seed=11); rng = np.random.default_rng(11); v = rng.normal(0, 30, model.NPAR)
    ok(np.allclose(tune.scores(d, 1.37 * v), 1.37 * tune.scores(d, v), rtol=1e-12, atol=1e-9), "scores() is not linear in the parameters")
    cur = float(np.mean(np.abs(tune.scores(d, v))))
    for tgt in (0.5 * cur, 0.93 * cur, 1.2 * cur, 2.0 * cur):
        v2, r, applied = tune.scale_to(d, v, tgt); m = float(np.mean(np.abs(tune.scores(d, v2))))
        ok(applied and abs(m / tgt - 1) < 1e-12 and abs(r - tgt / cur) < 1e-12, f"target {tgt:.2f}: got {m:.4f}, factor {r}")
    v3, r, applied = tune.scale_to(d, v, cur * 1.003, 0.005); ok(not applied and v3 is v, "a 0.3 % factor must be skipped with tol 0.005")
    v4, r, applied = tune.scale_to(d, v, cur * 1.003, 0.0); ok(applied, "tol 0 must always apply")
    v5, r, applied = tune.scale_to(d, np.zeros(model.NPAR), 100.0, 0.0); ok(r == 1.0, "an all-zero eval has no scale: factor must stay 1, not divide by zero")


@test("N2", "tune.py --norm-scale asm: the drift of an un-normalised retune is removed; JSON, apply_params note and independent mean|eval| agree")
def _():
    with tempfile.TemporaryDirectory() as td:
        npz = _drift_npz(td); asm = tune.load(npz); v_asm, _t = model.initial_flat()
        rc, out0, P0 = _run_tune(npz, os.path.join(td, "p0.json"), "--free", "full"); ok(rc == 0, out0[-500:])
        rc, out1, P1 = _run_tune(npz, os.path.join(td, "p1.json"), "--free", "full", "--norm-scale", "asm"); ok(rc == 0, out1[-500:])
        base = float(np.mean(np.abs(tune.scores(asm, v_asm))))
        m0, m1 = _mae_of_tables(npz, P0["tables"]), _mae_of_tables(npz, P1["tables"])
        ok(m0 / base > 1.02, f"the test world must make an un-normalised retune drift (>2 %), got {m0 / base:.4f}")
        ok(abs(m1 / base - 1) < 0.01, f"normalised retune: mean|eval| is {m1 / base:.4f} x the asm value (allowed +-1 % rounding)")
        S = P1["scale"]; ok(S["applied"] and abs(S["factor_applied"] * m0 / m1 - 1) < 0.05 and S["norm_scale"] == "asm", f"json scale block {S}")
        ok(P0["scale"]["applied"] is False, "no --norm-scale: nothing may be applied")
        ok(abs(P1["mean_abs_eval"]["tuned"] / P1["mean_abs_eval"]["asm"] - 1) < 0.01, "mean_abs_eval of the JSON must describe the normalised tables")
        ok("NOT normalised" in out1, "the price line (loss without the normalisation) is missing from the log")
        Z = P0["scale"]; ok(abs(Z["oscale_1024_to_asm"] - 1024 * Z["factor_to_asm_scale"]) <= 0.5 + 1e-9, "oscale_1024_to_asm is not round(1024 * factor_to_asm_scale)")
        ok(abs(Z["factor_to_asm_scale"] * m0 / base - 1) < 0.03, f"factor_to_asm_scale {Z['factor_to_asm_scale']:.4f} does not undo the measured drift {m0 / base:.4f} (train split vs all data: 3 % allowed)")
        for tag, P, expect_note in (("p0", P0, True), ("p1", P1, False)):
            r = subprocess.run([sys.executable, os.path.join(HERE, "apply_params.py"), os.path.join(td, f"{tag}.json"), "--out-dir", os.path.join(td, "o_" + tag), "--force"],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            txt = r.stdout.decode(); ok(r.returncode == 0, f"apply_params {tag}: {txt[-400:]}")
            ok(("mean |eval| of the tuned tables" in txt) == expect_note, f"apply_params {tag}: scale note {'missing' if expect_note else 'must not appear'}:\n{txt}")
        info(f"N2: un-normalised retune mean|eval| = {m0 / base:.4f} x asm, normalised = {m1 / base:.4f} x asm (rounded tables, independent computation)")


@test("N3", "tune.py --norm-scale: explicit cp target, --norm-tol skip keeps frozen parameters bit-identical, bad arguments stop")
def _():
    with tempfile.TemporaryDirectory() as td:
        npz = _drift_npz(td, n=2000, seed=72); t = model.load_tables()
        rc, out, P = _run_tune(npz, os.path.join(td, "a.json"), "--free", "full", "--norm-scale", "400"); ok(rc == 0, out[-500:])
        m = _mae_of_tables(npz, P["tables"]); ok(abs(m / 400 - 1) < 0.01, f"--norm-scale 400: mean|eval| {m:.1f}")
        rc, out, P = _run_tune(npz, os.path.join(td, "b.json"), "--free", "bp,tempo", "--norm-scale", "asm"); ok(rc == 0, out[-500:])
        ok(P["scale"]["applied"] is False and "not applied" in out, f"--free bp,tempo: the factor is ~1 and must be skipped (factor {P['scale']['factor_applied']:.5f})")
        T = P["tables"]; ok(T["pst_mg"] == t["pst_mg"].tolist() and T["evp_mg"] == t["evp_mg"].tolist() and T["evp_eg"] == t["evp_eg"].tolist(), "a skipped normalisation changed a frozen parameter")
        for bad in ("abc", "0", "-5"):
            r = subprocess.run([sys.executable, os.path.join(HERE, "tune.py"), npz, "--out", os.path.join(td, "c.json"), "--norm-scale", bad], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            ok(r.returncode != 0 and "--norm-scale" in r.stdout.decode(), f"--norm-scale {bad}: must stop with a message, rc {r.returncode}")


# ================================================================================================== D: data generation
def _read_games(p):
    return [json.loads(x) for x in open(p)]


def _moves(g):
    """a game as the plain list of its first position and its moves"""
    return (g["plies"][0][0], *[x[2] for x in g["plies"]])


@test("D1", "gen_data --nodes: every opening once, no game twice, the same games with 1 and 2 workers; match.py pairs repeat with fixed nodes")
def _():
    seed = 9470001; cache = [os.path.join(HERE, "..", "tests", f"openings_{s}.json") for s in (seed, seed + 1)]; had = [os.path.exists(c) for c in cache]
    def gen(out, *a):
        return subprocess.run([sys.executable, os.path.join(HERE, "gen_data.py"), "--engine", ENG[0], "--seed0", str(seed), "--games", "11", "--out", out, *a],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
    try:
        with tempfile.TemporaryDirectory() as td:
            G = []
            for w in ("1", "2"):
                r = gen(os.path.join(td, w), "--nodes", "400", "--rounds", "2", "--workers", w); ok(r.returncode == 0, r.stdout[-500:])
                G.append([_read_games(os.path.join(td, w, f"sp_{s}.jsonl")) for s in (seed, seed + 1)])
            ok(G[0] == G[1], "1 and 2 workers give other games")
            ok([len(x) for x in G[0]] == [11, 11], f"games per round: {[len(x) for x in G[0]]}")
            for x, c in zip(G[0], cache): ok([g["opening"] for g in x] == json.load(open(c))[:11], "not every opening once, in order")
            a = G[0][0] + G[0][1]; ok(len({_moves(g) for g in a}) == 22, "a game twice")
            ok({g["result_white"] for g in a} == {0.0, 0.5, 1.0}, "wins of both sides and draws expected")
            for g in a:                                                 # the recorded result: by the rules, or the side whose score ended the game
                b = chess.Board()
                for u in g["opening"]: b.push_uci(u)
                ok(b.fen() == g["plies"][0][0] and g["mode"] == ["nodes", 400], "start position / mode")
                for x in g["plies"]: b.push_uci(x[2])
                if g["adj"] is None: ok(b.is_game_over(claim_draw=True) and g["result_white"] == (0.5 if not b.is_checkmate() else float(b.turn == chess.BLACK)), f"result {g['result_white']}")
                elif g["adj"] == "win": ok(g["result_white"] == float(g["plies"][-1][1] > 0), f"result {g['result_white']}, last score {g['plies'][-1][1]}")
                else: ok(g["adj"] in ("draw", "len") and g["result_white"] == 0.5, f"{g['adj']}: {g['result_white']}")
            # what the option is for: a pair of match.py is one game twice, and extract.py says so
            p = os.path.join(td, "pairs.jsonl")
            r = subprocess.run([sys.executable, os.path.join(HERE, "..", "tests", "match.py"), ENG[0], ENG[0], "--nosprt", "--games", "4", "--nodes", "400", "--workers", "1", "--seed", str(seed),
                                "--book", "random", "--save-games", p], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)
            g = _read_games(p); ok(r.returncode == 0 and "WARNING" in r.stdout and len(g) == 4, r.stdout[-400:])
            ok(_moves(g[0]) == _moves(g[1]) and _moves(g[2]) == _moves(g[3]) and _moves(g[0]) != _moves(g[2]), "the two games of a pair differ: --nodes is not deterministic")
            ok("2 of 4 games repeat" in run_extract(os.path.join(td, "p.npz"), [p]), "extract.py does not report the pairs")
            one = os.path.join(td, "1", f"sp_{seed}.jsonl"); ok("repeat another" not in run_extract(os.path.join(td, "o.npz"), [one]), "a report without a repetition")
            for bad, msg in ((["--nodes", "400", "--tc", "1+0.01"], "exclude"), (["--nodes", "400", "--movetime", "50"], "exclude"), (["--nodes", "400", "--book", "auto"], "--book random"),
                             (["--nodes", "0"], "at least 1"), (["--nodes", "400"], "higher --seed0")):
                n = os.path.getsize(one); r = gen(os.path.join(td, "1"), "--rounds", "1", *bad)
                ok(r.returncode != 0 and msg in r.stdout and "Traceback" not in r.stdout and os.path.getsize(one) == n, f"{bad}: {r.stdout[-300:]}")
            import gzip, shutil
            z = os.path.join(td, "z"); os.mkdir(z); shutil.copyfileobj(open(one, "rb"), gzip.open(os.path.join(z, f"sp_{seed + 1}.jsonl.gz"), "wb"))
            r = gen(z, "--rounds", "2", "--nodes", "400"); ok(r.returncode != 0 and "higher --seed0" in r.stdout and len(os.listdir(z)) == 1, "a packed file of a later round: " + r.stdout[-300:])
            for bad, msg in (([ENG[0], ENG[0]], "--save-games"), ([ENG[0], ENG[0], "--optB", "Hash=8", "--save-games", p], "same engine")):
                r = subprocess.run([sys.executable, os.path.join(HERE, "..", "tests", "match.py"), *bad, "--single"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
                ok(r.returncode != 0 and msg in r.stdout, f"--single {bad[2:]}: {r.stdout[-300:]}")
    finally:
        for c, h in zip(cache, had):
            if not h and os.path.exists(c): os.remove(c)


# ================================================================================================== R: resolve
@test("R1", "resolve: ply sampling distinct, sorted, reproducible, all plies when the game is short; parse_info cp / mate / bounds")
def _():
    a = resolve.pick_plies(60, 10, 1, "x/sp_1.jsonl", 7)
    ok(len(a) == 10 and len(set(a)) == 10 and a == sorted(a) and all(0 <= i < 60 for i in a), f"bad sample {a}")
    ok(a == resolve.pick_plies(60, 10, 1, "other/sp_1.jsonl", 7), "the sample must depend on the file name, not its folder")
    ok(a != resolve.pick_plies(60, 10, 1, "x/sp_1.jsonl", 8) or a != resolve.pick_plies(60, 10, 2, "x/sp_1.jsonl", 7), "line / seed do not change the sample")
    ok(resolve.pick_plies(7, 10, 1, "g", 1) == list(range(7)), "a game with fewer plies than --per-game gives all of them")
    pi = resolve.parse_info
    ok(pi("info depth 12 seldepth 20 score cp -34 nodes 5 pv e2e4 e7e5") == (12, -34, "", ["e2e4", "e7e5"]), "cp line")
    ok(pi("info depth 9 score mate -3 nodes 5 pv a1a2")[1] == -resolve.MATE and pi("info depth 9 score mate 2 pv a1a2")[1] == resolve.MATE, "mate")
    ok(pi("info depth 9 score cp 20 lowerbound nodes 5 pv a1a2")[2] == "lowerbound", "bound")
    ok(pi("info depth 9 score cp 20 nodes 5") is None and pi("info string tmc 1 2 3") is None, "a line without pv / score must give None")
    b, n = resolve.play_pv("4k3/8/8/8/8/8/8/4K2R w K - 0 1", ["e1g1", "e8d8", "f1f8", "a1a2"])
    ok(n == 3 and b.board_fen() == "3k1R2/8/8/8/8/8/8/6K1", f"PV playback: {n} {b.board_fen()} (castling, then stop at the illegal move)")


@test("R2", "resolve (engine): skips fail / short games, labels from White's view, end positions quiet of check, side file = a separate search")
def _():
    rnd = random.Random(11); games = []
    for g in range(4):
        b = chess.Board(); pl = []
        while len(pl) < 34 and not b.is_game_over():
            m = rnd.choice(list(b.legal_moves)); pl.append([b.fen(), 0, m.uci(), int(b.is_capture(m)), int(b.gives_check(m))]); b.push(m)
        games.append({"plies": pl if g != 2 else pl[:12], "adj": "fail" if g == 1 else None, "result_white": [0.0, 1.0, 0.5, 1.0][g]})
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "g.jsonl"); open(p, "w").write("\n".join(json.dumps(g) for g in games) + "\n")
        out = os.path.join(td, "own.epd")
        cmd = [sys.executable, os.path.join(HERE, "resolve.py"), p, "--engine", ENG[0], "--out", out, "--depth", "5", "--per-game", "4", "--no-qsearch", "--workers", "1"]
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300); txt = r.stdout.decode()
        ok(r.returncode == 0, txt[-500:])
        lines = open(out).read().split("\n")[:-1]; inf = [l.split("\t") for l in open(out + ".info").read().split("\n")[:-1]]
        ok(len(lines) == len(inf) and 0 < len(lines) <= 8, f"{len(lines)} positions, {len(inf)} info lines (games 0 and 3 only, 4 plies each)\n{txt[-400:]}")
        ok({int(t[1]) for t in inf} <= {1, 4}, f"positions from a fail / short game: {sorted({t[1] for t in inf})}")
        ok("fail 1" in txt and "short 1" in txt, f"skip counts missing: {txt[-300:]}")
        e = resolve.Eng(ENG[0], "Hash=16;Threads=1")
        try:
            for l, t in zip(lines, inf):
                f = l.split(); fen = " ".join(f[:6]); g = games[int(t[1]) - 1]
                ok(f[6] == {1.0: "[1.0]", 0.0: "[0.0]", 0.5: "[0.5]"}[g["result_white"]], f"label {f[6]} is not the game result from White's view")
                bb = chess.Board(fen); ok(bb.is_valid() and not bb.is_check() and not bb.is_game_over(), f"end position not usable: {fen}")
                start = g["plies"][int(t[2])][0]
                e.send("ucinewgame"); e.send("isready"); e.wait("readyok", 30); e.send("position fen " + start); e.send("go depth 5")
                last = None
                while True:
                    x = e.readline(30)
                    if x.startswith("info") and " pv " in x and "bound" not in x: last = x.split()
                    if x.startswith("bestmove"): break
                pv = last[last.index("pv") + 1:]; sc = int(last[last.index("cp") + 1]) if "cp" in last else None
                c = chess.Board(start); k = 0
                for u in pv:
                    mv = chess.Move.from_uci(u)
                    if mv not in c.legal_moves: break
                    c.push(mv); k += 1
                ok(c.fen() == fen and k == int(t[3]), f"PV end differs from a separate search: {c.fen()} vs {fen} ({k} vs {t[3]} moves)")
                ok(sc is not None and int(t[4]) == (sc if start.split()[1] == "w" else -sc), f"side-file score {t[4]} is not the depth-5 score in White's view ({sc})")
        finally:
            e.quit()
        r2 = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300); t2 = r2.stdout.decode()
        ok(r2.returncode == 0 and "2 games already done" in t2 and len(open(out).read().split("\n")[:-1]) == len(lines), f"resume: {t2[-300:]}")
        import gzip
        z = os.path.join(td, "z"); os.mkdir(z); gzip.open(os.path.join(z, "g.jsonl.gz"), "wt").write(open(p).read())
        rz = subprocess.run([z if x == p else os.path.join(td, "z.epd") if x == out else x for x in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        iz = [l.split("\t") for l in open(os.path.join(td, "z.epd.info")).read().splitlines()]             # the file name draws other plies: as many searched, not as many kept
        ok(rz.returncode == 0 and "searched 8," in txt and "searched 8," in rz.stdout.decode() and 0 < len(iz) <= 8 and {int(t[1]) for t in iz} <= {1, 4}, f"a folder with a .jsonl.gz: {rz.stdout.decode()[-300:]}")
        want = [sorted(open(out + x).read().splitlines()) for x in ("", ".info", ".done")]                    # as after a kill: half a line in every file, the last game not in .done
        d = open(out + ".done").read().splitlines(True); open(out + ".done", "w").write("".join(d[:-1]) + d[-1][:-2])
        for x in ("", ".info"): open(out + x, "a").write(open(out + x).readline()[:30])
        r5 = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300); ok(r5.returncode == 0 and "1 games already done" in r5.stdout.decode(), r5.stdout.decode()[-300:])
        ok([sorted(open(out + x).read().splitlines()) for x in ("", ".info", ".done")] == want, "another output after a run that was cut off")
        r3 = subprocess.run(cmd[:-5] + ["--per-game", "3", "--workers", "1"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        ok(r3.returncode != 0 and "other arguments" in r3.stdout.decode(), "a resume with other arguments must stop with a message")
        out2 = os.path.join(td, "q.epd")
        r4 = subprocess.run(cmd[:cmd.index("--out")] + ["--out", out2, "--depth", "5", "--per-game", "4", "--workers", "1"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        ok(r4.returncode == 0, r4.stdout.decode()[-400:])
        q = [l.split("\t") for l in open(out2 + ".info").read().split("\n")[:-1]]; qe = open(out2).read().split("\n")[:-1]
        ok(len(q) == len(qe) > 0, "quiescence run: no positions")
        for l, t in zip(qe, q):
            b = chess.Board(" ".join(l.split()[:6])); f0 = b.fen()
            ok(int(t[5]) >= 0 and t[6] == f0, f"side file: quiescence plies / end FEN {t[5:]} vs {f0}")
            m = model.int_eval(f0, model.load_tables()); w = 1 if b.turn else -1
            ok(not b.is_check() and any(b.legal_moves) and (m is None or int(t[7]) == w * m), f"in check, at the end of the game or another evaluation than the source: {f0} {t[7]} {m}")
            p = [1 / (1 + 10 ** (-model.K_TUNE * int(x) / 400 / np.log(10))) for x in (t[4], t[7])]; ok(abs(p[0] - p[1]) <= 0.1 + 1e-9, f"evaluation {t[7]} far from the search score {t[4]}: {f0}")
        npz = os.path.join(td, "q.npz"); run_extract(npz, [out2])
        d = tune.load(npz)
        ok(d.n > 0 and len(np.unique(d.grp)) == len({t[1] for t in q}), f"groups {len(np.unique(d.grp))} != games {len({t[1] for t in q})} (game= tag)")


@test("R4", "quiescence leaf: sees mate, promotions and evasions; no underpromotion; the board keeps its history")
def _():
    leaf = lambda f, *a: extract.qsearch_leaf(chess.Board(f), *a)
    b = leaf("6k1/5ppp/8/8/8/8/r4PPP/1R4K1 b - - 0 1"); ok(b.fen().startswith("6k1/5ppp/8/8/8/8/r4PPP/1R4K1"), f"no capture, no promotion: must stay: {b.fen()}")
    b = leaf("6k1/5ppp/8/8/8/8/1q3PPP/1R4K1 w - - 0 1"); ok("q" not in b.fen().split()[0] or b.is_checkmate(), f"hanging queen: {b.fen()}")
    b = leaf("7k/P7/8/8/8/8/6pp/7K w - - 0 1"); ok("Q" in b.fen().split()[0] or b.move_stack, f"promotion not seen: {b.fen()}")
    b = leaf("8/P5k1/8/8/8/8/6K1/8 w - - 0 1"); ok(b.fen().split()[0].startswith("Q7"), f"promotion not seen: {b.fen()}")
    b = leaf("r5k1/5ppp/8/8/2p5/8/5PPP/R5K1 b - - 0 1"); ok(b.is_checkmate() and len(b.move_stack) == 1, f"the capture that mates: {b.fen()}")
    b = leaf("r5k1/5ppp/8/8/8/8/R4PPP/3r2K1 w - - 0 1"); ok(b.is_checkmate() and not b.move_stack, f"mate at the start: {b.fen()}")
    b = leaf("2r3k1/5ppp/8/8/8/2p5/5PPP/2R3K1 w - - 0 1"); ok(not b.move_stack, f"Rxc3 Rxc3 loses the rook, and then the back rank: {b.fen()}")
    f = "3r2k1/5ppp/8/8/8/2p5/3R1PPP/6K1 b - - 0 1"; b = leaf(f); ok([m.uci() for m in b.move_stack][:1] in (["d8d2"], ["c3d2"]), f"{[m.uci() for m in b.move_stack]}")
    b = leaf("4k3/8/8/8/8/8/4q3/4K3 w - - 0 1"); ok(b.fen().startswith("4k3/8/8/8/8/8/4K3/8 b") and b.is_check() is False, f"the evasion that takes the queen: {b.fen()}")
    b = leaf("4k3/8/8/8/7b/8/8/4K3 w - - 0 1"); ok(len(b.move_stack) == 1 and not b.is_check(), f"a quiet evasion must be played: {b.fen()}")
    rnd = random.Random(6); n = 0                                                          # against a plain search without a window
    def plain(b, ply, ev):
        c = b.is_check(); best = -30000 + ply if c else ev(b)
        if ply >= 4: return ev(b) if c else best
        for m in (list(b.legal_moves) if c else [m for m in b.legal_moves if (b.is_capture(m) and m.promotion in (None, 5)) or m.promotion == 5]):
            b.push(m); best = max(best, -plain(b, ply + 1, ev)); b.pop()
        return best
    old = extract.QS_PLIES; extract.QS_PLIES = 4; mat = lambda b: sum({1: 100, 2: 310, 3: 330, 4: 510, 5: 950, 6: 0}[p.piece_type] * (1 if p.color == b.turn else -1) for p in b.piece_map().values())
    try:
        while n < 150:
            b = chess.Board()
            for _ in range(rnd.randint(8, 110)):
                l = list(b.legal_moves)
                if not l: break
                b.push(rnd.choice(l))
            if b.is_game_over(): continue
            n += 1; pv = []; a, w = extract._qs(b, -1 << 20, 1 << 20, 0, pv, mat), plain(b, 0, mat); ok(a == w, f"value {a}, plain search {w}: {b.fen()}")
            f0, d = b.fen(), len(b.move_stack); x = extract.qsearch_leaf(b.copy(), mat); v = -30000 + len(x.move_stack) - d if x.is_checkmate() else mat(x)
            ok(b.fen() == f0 and v * (1 if x.turn == b.turn else -1) == a, f"the end of the line is not worth the value: {f0}")
    finally: extract.QS_PLIES = old


@test("R5", "resolve: going on after a killed run removes the lines of unfinished games; a missing output stops")
def _():
    F = "8/8/8/8/8/2k5/8/K6R w - - 0 1"; L = [(f"{F} [1.0] game=a:{i}\n", f"a\t{i}\t0\t3\t10\t0\t{F}\t12\n") for i in (1, 1, 2, 3)]
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "o.epd"); rd = lambda x: open(x).read()
        def put(a, b): open(p, "w").write(a); open(p + ".info", "w").write(b)
        A, B = "".join(x for x, _ in L), "".join(y for _, y in L)
        put(A, B); ok(resolve.mend(p, {("a", 1), ("a", 2), ("a", 3)}) == 0 and rd(p) == A and rd(p + ".info") == B, "a whole output was changed")
        put(A, B); ok(resolve.mend(p, {("a", 1), ("a", 2)}) == 1 and rd(p) == "".join(x for x, _ in L[:3]) and rd(p + ".info") == "".join(y for _, y in L[:3]), "a game without .done")
        put(A + L[0][0][:20], B); ok(resolve.mend(p, {("a", 1), ("a", 2), ("a", 3)}) == 1 and rd(p) == A, "half a line")
        put(A, B[:-5]); ok(resolve.mend(p, {("a", 1), ("a", 2)}) == 1 and rd(p).count("\n") == rd(p + ".info").count("\n") == 3, "half a line of .info")
        ok(sorted(os.listdir(td)) == ["o.epd", "o.epd.info"], str(os.listdir(td))); os.remove(p)
        try: resolve.mend(p, {("a", 1)}); ok(False, "a missing output was accepted")
        except SystemExit as e: ok("lost" in str(e), str(e))


@test("R6", "resolve (engine): a stopped engine is started again and the game is done again; two failures leave the game for the next run")
def _():
    resolve._init(dict(engine=ENG[0], hash=1, depth=3, per_game=1, seed=1, max_cp=2000, evalcfg=1, max_gap=1.0, k=model.K_TUNE)); real = resolve.work; job = ("a", 1, (chess.STARTING_FEN, 0.5, ""))
    try:
        want = resolve.work_safe(job); ok(len(want[2]) == 1, str(want)); resolve._eng.p.kill(); resolve._eng.p.wait(); ok(resolve.work_safe(job) == want, "not the same after a restart")
        def broken(j): raise RuntimeError("engine died")
        resolve.work = broken; ok(resolve.work_safe(job)[2] is None, "a second failure must leave the game out")
    finally: resolve.work = real; resolve._eng.quit()


# ================================================================================================== main
def main():
    global ENG, N
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", default=""); ap.add_argument("--n", type=int, default=1500); ap.add_argument("--only", default="", help="only the tests whose tag starts with PREFIX")
    a = ap.parse_args(); N = a.n
    import _eng
    ENG = _eng.need_engine(_eng.resolve(a.engine) if a.engine else _eng.ENGINE)
    c = check_eval.engine_cfg(ENG)
    if c is not None: model.set_cfg(c)
    sel = [t for t in TESTS if not a.only or t[0].startswith(a.only)]
    if any(t[0] in ("T0", "T7") for t in sel) and not any(t[0] == "P1" for t in sel):      # T0 / T7 use the real data set that P1 extracts
        sel = [t for t in TESTS if t[0] == "P1"] + sel
    if not sel:
        sys.exit(f"micro_tests: --only {a.only!r} matches no test (tags: {', '.join(t[0] for t in TESTS)})")
    for tag, name, fn in sel:
        try:
            fn(); print(f"PASS {tag:3s} {name}", flush=True)
        except (Exception, SystemExit) as e:
            FAILS.append(tag)
            msg = str(e) if isinstance(e, AssertionError) else "".join(traceback.format_exception_only(type(e), e)).strip()
            print(f"FAIL {tag:3s} {name}\n       -> {msg[:700]}", flush=True)
            if not isinstance(e, AssertionError): traceback.print_exc()
    for i in INFOS: print("INFO", i)
    print(f"\n{len(sel) - len(FAILS)} of {len(sel)} passed" + (f"; FAILED: {', '.join(FAILS)}" if FAILS else ""))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
