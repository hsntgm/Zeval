#!/usr/bin/env python3
"""Colour-mirror scan of the static eval over large position sets.

Invariant: eval(P) == eval(mirror(P)) for every position P (mirror = flip ranks, swap colours, swap side to move, castling rights and the
e.p. square; the engine's `eval` command prints the side-to-move view, so both values must be equal).  t_eval.py checks the same invariant
on about 1500 random positions; that is enough for a term that is asymmetric everywhere, but not for a rule that misfires only in rare
cases (an exact tie such as eg = 0, a corner of the scale rules, a special endgame).  This script runs the check on millions of positions:
the EPD files of the tuner, the games that tests/match.py --save-games writes, and random endgames.

When to run it: after every change of src/eval.asm that touches the taper, the scale factor, the special endgames or any rule that picks a
"strong side"; after a change of an off-by-default evaluation switch, with that switch on; before a release on all data at hand.
A non-zero count is a bug (the default build of Zeval 1.2 gives 0 on 5.2 million positions).  tuner/check_eval.py --fens OUT then shows
whether the tuner's model has the same asymmetry.

usage: python3 tests/t_mirror.py [--engine ./zeval] [FILE ...] [--endgame N] [--limit N] [--workers N] [--out asym.txt] [--show 10]
  FILE        positions: text / EPD lines (the first four fields are read), .tsv (FEN in the first column), .jsonl of tests/match.py
              --save-games (every position of every game); duplicates are scanned once
  --endgame N N random legal positions per material set of a fixed list (special endgames, scale rules, few pawns; needs python-chess)
  --limit N   at most N positions (an even sample of the input), 0 = all
  --workers N engine processes at the same time (default: number of CPUs)
  --out F     write every asymmetric position:  FEN <tab> eval <tab> eval of the mirror, largest difference first
  --opt N=V   UCI option set before the scan (repeatable)
Without FILE and --endgame: 300 random endgames per material set (about 21000 positions).   Exit code 0 = no asymmetry, 1 = asymmetry found, 2 = engine error.
"""
import argparse, json, os, random, re, subprocess, sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _eng
from _eng import resolve

CHUNK = 50000
SETS = ["KPk", "KPPk", "KPkp", "KPPkp", "KPPPk", "KPPkpp", "KNPk", "KBPk", "KBNk", "KBBk", "KNNk", "KBkn", "KRkp", "KQkp", "KRkb", "KRkn",
        "KRkr", "KQkq", "KQkr", "KQkbb", "KQknn", "KQkrb", "KQkrn", "KRPkr", "KRPPkr", "KRPkb", "KRPkn", "KBPkb", "KBPPkb", "KBPkn", "KNPkb",
        "KQPkq", "KRBkr", "KRNkr", "KRRkr"]


def mirror(fen):
    p = fen.split()[:4]
    p[0] = "/".join(r.swapcase() for r in p[0].split("/")[::-1])
    p[1] = "b" if p[1] == "w" else "w"
    if p[2] != "-":
        p[2] = "".join(sorted(p[2].swapcase(), key="KQkq".index))
    if p[3] != "-":
        p[3] = p[3][0] + ("6" if p[3][1] == "3" else "3")
    return " ".join(p)


def read_positions(paths):
    seen = {}
    for path in paths:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if path.endswith(".jsonl"):
                    try:
                        fens = [pl[0] for pl in json.loads(line).get("plies", [])]
                    except (ValueError, AttributeError, IndexError, TypeError):
                        continue
                elif path.endswith(".tsv"):
                    fens = [line.split("\t")[0]]
                else:
                    fens = [line]
                for f in fens:
                    t = f.split()
                    if len(t) >= 4 and t[0].count("/") == 7 and t[1] in ("w", "b"):
                        seen.setdefault(" ".join(t[:4]), None)
    return list(seen)


def endgames(n, seed):
    import chess
    rnd = random.Random(seed)
    out = []
    for ms in SETS:
        for m in (ms, ms.swapcase()):
            got = tries = 0
            while got < n and tries < 50 * n:
                tries += 1
                b = chess.Board(None)
                ok = True
                for c, s in zip(m, rnd.sample(range(64), len(m))):
                    pc = chess.Piece.from_symbol(c)
                    if pc.piece_type == chess.PAWN and chess.square_rank(s) in (0, 7):
                        ok = False
                        break
                    b.set_piece_at(s, pc)
                if not ok:
                    continue
                b.turn = rnd.random() < 0.5
                if b.is_valid() and not b.is_game_over():
                    out.append(" ".join(b.fen().split()[:4]))
                    got += 1
    return out


def scan(engine, fens, opts):
    """(fen, eval, eval of the mirror) for every asymmetric position of fens"""
    cmds = ["uci"] + [f"setoption name {k} value {v}" for k, v in opts]
    for f in fens:
        cmds += [f"position fen {f}", "eval", f"position fen {mirror(f)}", "eval"]
    cmds.append("quit")
    r = subprocess.run(engine, input=("\n".join(cmds) + "\n").encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       timeout=600 + len(fens) // 100)
    ev = [int(m.group(1)) for m in re.finditer(r"^eval (-?\d+)\s*$", r.stdout.decode(), re.M)]
    if len(ev) != 2 * len(fens):
        raise RuntimeError(f"engine printed {len(ev)} eval lines for {2 * len(fens)} positions (exit code {r.returncode})")
    return [(fens[i], ev[2 * i], ev[2 * i + 1]) for i in range(len(fens)) if ev[2 * i] != ev[2 * i + 1]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--engine", default="")
    ap.add_argument("--endgame", type=int, default=0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--out", default="")
    ap.add_argument("--show", type=int, default=10)
    ap.add_argument("--opt", action="append", default=[])
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    engine = resolve(a.engine) if a.engine else _eng.ENGINE
    opts = [o.split("=", 1) for o in a.opt]
    endgame = a.endgame or (0 if a.files else 300)
    fens = read_positions(a.files) + (endgames(endgame, a.seed) if endgame else [])
    if a.limit and len(fens) > a.limit:
        step = len(fens) / a.limit
        fens = [fens[int(i * step)] for i in range(a.limit)]
    if not fens:
        sys.exit("t_mirror: no positions")
    chunks = [fens[i:i + CHUNK] for i in range(0, len(fens), CHUNK)]
    try:
        with ThreadPoolExecutor(max(1, a.workers)) as ex:
            bad = [x for part in ex.map(lambda c: scan(engine, c, opts), chunks) for x in part]
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        sys.stderr.write(f"ERROR: {e}\n")
        sys.exit(2)
    bad.sort(key=lambda x: -abs(x[1] - x[2]))
    if a.out:
        with open(a.out, "w") as fo:
            for f, x, y in bad:
                fo.write(f"{f}\t{x}\t{y}\n")
    hist = Counter(min(abs(x - y), 10) for _, x, y in bad)
    hist_text = ", ".join(f"{'10+' if k == 10 else k}: {v}" for k, v in sorted(hist.items()))
    print(f"{'PASS' if not bad else 'FAIL'} mirror: {len(fens)} positions, {len(bad)} asymmetric"
          + (f", largest difference {abs(bad[0][1] - bad[0][2])} cp  (cp: count  {hist_text})" if bad else ""))
    for f, x, y in bad[:a.show]:
        print(f"   {x:6d} {y:6d}   {f}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
