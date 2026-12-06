#!/usr/bin/env python3
"""Eval bound: no static evaluation may reach the decided band of the tablebase build (|eval| >= MATEB - MAXPLY - 1 = 29671).

The tablebase build (SYZYGY 1) scores a tablebase win as MATEB - 1 - ply and treats every |score| >= MATEB - MAXPLY - 1 as decided
(DECB, src/p1_data.asm): the TT stores such scores relative to the node and no pruning or eval estimate uses them.  That is right only
if no evaluation ever reaches the band.  Today the evaluation stays below about 20000, but a switch that is off now (EV_IMBAL,
EV_PIECES2, EV_INIT, EV_CORR ...) could raise it tomorrow; this test makes that visible.

Every build is the test build -DEVBOUND (src/eval.asm: every evaluation checks the bound and ends the process with exit code 19) of
an evaluation flag set: the default, -DEVAL_FULL=0, and every set of candidates/FLAGS.txt that changes an evaluation switch (EV_* or
EVAL_FULL).  Each build evaluates (console "eval") the endgame starts of tests/endgames.epd, random legal positions of every material
mix up to heavy material, positions with a lone king against much material (the bare-king evaluation) and with many queens, and
then searches part of them (UCI "go nodes"), so that the evaluations inside the search (quiescence, pruning) are checked too.
Self-test: a build with -DEVBOUND_LIM=2000 must stop with exit code 19 (the check works).

usage: python3 tests/t_evbound.py [--positions 3000] [--search 60] [--nodes 20000] [--only NAME]      (Linux: nasm, ld; python-chess)
Exit code 0 = no evaluation reached the band, 1 = one did (the build and position are printed), 2 = a tool failed."""
import argparse, os, random, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FAILS = []
EXTREME = ["QQQQQQQQ/QQQQQQQQ/QQQQQQQQ/8/8/8/8/K6k w - - 0 1", "qqqqqqqq/qqqqqqqq/qqqqqqqq/8/8/8/8/K6k w - - 0 1",
           "k7/8/8/8/8/QQQQQQQQ/QQQQQQQQ/RRBBNNKR w - - 0 1", "rrbbnnkr/qqqqqqqq/qqqqqqqq/8/8/8/8/K7 b - - 0 1",
           "4k3/8/8/8/8/8/PPPPPPPP/QQQQKQQQ w - - 0 1", "qqqqkqqq/pppppppp/8/8/8/8/8/4K3 w - - 0 1",
           "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", "8/8/8/8/8/8/1q6/k1K5 w - - 0 1"]      # many queens, bare kings, a near-mate


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)


def build(out, flags):
    p = subprocess.run(["sh", os.path.join(HERE, "build1.sh"), out] + flags.split(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True)
    if p.returncode:
        print(p.stdout)
        raise SystemExit(f"ERROR: build {flags} failed")


def eval_sets():
    sets = [("default", ""), ("EVAL_FULL0", "-DEVAL_FULL=0")]
    for line in open(os.path.join(ROOT, "candidates", "FLAGS.txt")):
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        name, flags = line.split(":", 1)
        if "-DEV_" in flags or "-DEVAL_FULL" in flags:
            sets.append((name.strip(), flags.strip()))
    return sets


def positions(n, seed):
    import chess
    rnd = random.Random(seed)
    fens = []
    ep = os.path.join(HERE, "endgames.epd")
    if os.path.exists(ep):
        for line in open(ep):
            f = " ".join(line.split("#")[0].split()[:4])
            if f:
                fens.append(f + " 0 1")
    pts = [chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN]
    fens += EXTREME
    base = len(fens)
    while len(fens) < base + n:
        bd = chess.Board(None)
        sq = rnd.sample(range(64), 34)
        bd.set_piece_at(sq[0], chess.Piece(chess.KING, chess.WHITE))
        bd.set_piece_at(sq[1], chess.Piece(chess.KING, chess.BLACK))
        k = 2
        heavy = rnd.random() < 0.3
        for col in (chess.WHITE, chess.BLACK):
            if rnd.random() < 0.15:
                continue                                    # a lone king
            for _ in range(rnd.randint(0, 15)):
                pt = chess.QUEEN if heavy and rnd.random() < 0.6 else rnd.choice(pts)
                s = sq[k]
                k += 1
                if pt == chess.PAWN and not 8 <= s < 56:
                    continue
                bd.set_piece_at(s, chess.Piece(pt, col))
        bd.turn = rnd.random() < 0.5
        if bd.is_valid():
            fens.append(bd.fen())
    return fens


def run(engine, fens, search, nodes):
    cmds = ["uci"]
    for f in fens:
        cmds += ["position fen " + f, "eval"]
    for f in fens[:search]:
        cmds += ["position fen " + f, f"go nodes {nodes}", "isready"]
    cmds.append("quit")
    p = subprocess.run([engine], input=("\n".join(cmds) + "\n").encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       timeout=3600)
    out = p.stdout.decode(errors="replace").splitlines()
    evals = [ln for ln in out if ln.startswith("eval ")]
    top = max((abs(int(ln.split()[1])) for ln in evals if ln.split()[1].lstrip("-").isdigit()), default=0)
    return p.returncode, len(evals), top


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--positions", type=int, default=3000)
    ap.add_argument("--search", type=int, default=60)
    ap.add_argument("--nodes", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--only")
    a = ap.parse_args()
    fens = positions(a.positions, a.seed)
    tmp = tempfile.mkdtemp(prefix="t_evbound_")
    try:
        eng = os.path.join(tmp, "z")
        build(eng, "-DEVBOUND -DEVBOUND_LIM=2000")
        rc, n, _ = run(eng, fens, 0, 0)
        check(rc == 19, f"self-test: a limit of 2000 stops the engine with exit code 19 (exit code {rc} after {n} evaluations)")
        for name, flags in eval_sets():
            if a.only and name != a.only:
                continue
            build(eng, "-DEVBOUND " + flags)
            rc, n, top = run(eng, fens, a.search, a.nodes)
            ok = rc == 0 and n == len(fens)
            where = ""
            if not ok and n < len(fens):
                where = f"; stopped at position {n + 1}: {fens[n]}"
            check(ok, f"{name} ({flags or 'no flags'}): {n} evaluations and {a.search} searches below the band (largest |eval| {top}), exit code {rc}{where}")
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
