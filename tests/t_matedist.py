#!/usr/bin/env python3
"""Mate distance: does the engine announce the SHORTEST forced mate?  A diagnostic report (needs python-chess), not a gate.

Positions: random endgames (a few white pieces against a lone king, a king and a pawn or a minor piece) in which the side to move has a forced
mate in 1 or 2 moves (--maxn 3 also looks for mate in 3: slow, the reference is a plain python search).  The reference is exhaustive:
the shortest mate length N and the set of first moves that mate in N are computed with python-chess alone.  Every position is searched
by the engine in every mode:
  depth D   "go depth D"            (the main thread, Threads from --threads)
  movetime  "go movetime MS"
  clock     "go wtime T btime T"    (the time management of a real game, T ms on both clocks)
and the LAST info line before the bestmove is classified:
  shortest  score mate N and the best move is one of the first moves of a mate in N
  longer    a mate longer than N (the mate is announced and the search stops or ends, but a shorter one exists)
  nomate    no mate score at all
  wrong     a mate shorter than N (impossible), a mate announced for the side to be mated, or a best move that is not a first move of a
            mate in the announced length
The positions are split by the kind of the shortest mating first moves: forcing (a check or a capture among them) or quiet (none of them
is a check or a capture: late in the move order, so reductions and pruning act on them).
usage: python3 tests/t_matedist.py [--engine ./zeval] [--n 300] [--maxn 2] [--depths 4,6,8,12] [--movetimes 100,400] [--clocks 1000,5000]
                                   [--threads 1] [--seed 1] [--hash 16]
Exit code 0 = report printed (also with 'longer' / 'nomate'), 1 = a 'wrong' answer, 2 = engine error."""
import argparse, os, random, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _eng
from _eng import resolve, start, expect, finish, need_engine
import chess

WHITE_SETS = ["KQ", "KR", "KRR", "KQR", "KQQ", "KBB", "KBN", "KRB", "KRN", "KRP", "KQP", "KRRP", "KQB", "KQN", "KRBP"]
BLACK_SETS = ["K", "K", "K", "KP", "KB", "KN", "KPP"]


def random_position(rnd):
    while True:
        b = chess.Board(None)
        used = set()
        ok = True
        for spec, color in ((rnd.choice(WHITE_SETS), chess.WHITE), (rnd.choice(BLACK_SETS), chess.BLACK)):
            for ch in spec:
                for _ in range(60):
                    s = rnd.randrange(64)
                    if ch == "K" and color == chess.BLACK and rnd.random() < 0.6:        # the lone king near the edge: mates are frequent
                        s = rnd.choice([x for x in range(64) if min(x & 7, 7 - (x & 7), x >> 3, 7 - (x >> 3)) == 0])
                    if s in used or (ch == "P" and not 8 <= s < 56):
                        continue
                    used.add(s)
                    b.set_piece_at(s, chess.Piece(chess.PIECE_SYMBOLS.index(ch.lower()), color))
                    break
                else:
                    ok = False
        b.turn = rnd.random() < 0.5
        if ok and b.is_valid() and not b.is_game_over():
            return b


def mates_in(b, n):
    """the legal first moves of the side to move that force a mate within n of its own moves"""
    out = []
    for m in list(b.legal_moves):
        b.push(m)
        if b.is_checkmate():
            ok = True
        elif n > 1 and not b.is_game_over():
            ok = True
            for r in list(b.legal_moves):
                b.push(r)
                good = bool(mates_in(b, n - 1))
                b.pop()
                if not good:
                    ok = False
                    break
        else:
            ok = False
        b.pop()
        if ok:
            out.append(m)
    return out


def shortest(b, maxn):
    for n in range(1, maxn + 1):
        ms = mates_in(b, n)
        if ms:
            return n, ms
    return None, []


def run_mode(p, fen, go):
    w = lambda s: (p.stdin.write(s + "\n"), p.stdin.flush())
    w("ucinewgame"); w("position fen " + fen); w(go)
    lines = []
    expect(p, "bestmove", timeout=120, collect=lines)
    bm = [l for l in lines if l.startswith("bestmove")][-1].split()[1]
    last = None
    for l in lines:
        if l.startswith("info") and " score " in l and " pv " in l:
            last = l
    m = re.search(r"score mate (-?\d+)", last or "")
    d = re.search(r" depth (\d+)", last or "")
    return bm, (int(m.group(1)) if m else None), (int(d.group(1)) if d else 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="")
    ap.add_argument("--n", type=int, default=300, help="positions with a forced mate in at most --maxn moves")
    ap.add_argument("--maxn", type=int, default=2)
    ap.add_argument("--depths", default="4,6,8,12")
    ap.add_argument("--movetimes", default="100,400")
    ap.add_argument("--clocks", default="1000,5000")
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--hash", type=int, default=16)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    eng = need_engine(resolve(a.engine) if a.engine else _eng.ENGINE)
    rnd = random.Random(a.seed)
    items = []                                              # (fen, N, first moves, kind)
    tries = 0
    while len(items) < a.n:
        tries += 1
        b = random_position(rnd)
        n, ms = shortest(b, a.maxn)
        if n is None or (n == 1 and rnd.random() < 0.9):    # mate in 1 only as a sanity sample
            continue
        kind = "forcing" if any(b.gives_check(m) or b.is_capture(m) for m in ms) else "quiet"
        items.append((b.fen(), n, {m.uci() for m in ms}, kind))
    modes = [(f"depth {d}", f"go depth {d}") for d in a.depths.split(",") if d]
    modes += [(f"movetime {t}", f"go movetime {t}") for t in a.movetimes.split(",") if t]
    modes += [(f"clock {t}", f"go wtime {t} btime {t}") for t in a.clocks.split(",") if t]
    p = start(eng)
    p.stdin.write(f"uci\nsetoption name Hash value {a.hash}\nsetoption name Threads value {a.threads}\nisready\n"); p.stdin.flush()
    expect(p, "readyok")
    wrong = 0
    print(f"{len(items)} positions (reference mate length: " + ", ".join(f"{k} moves: {sum(1 for i in items if i[1] == k)}" for k in range(1, a.maxn + 1)) +
          f"; first moves of the shortest mate: {sum(1 for i in items if i[3] == 'quiet')} quiet, {sum(1 for i in items if i[3] == 'forcing')} forcing); "
          f"Threads {a.threads}, Hash {a.hash} MB")
    print(f"{'mode':16s} {'kind':8s} {'n':>4s} {'shortest':>9s} {'longer':>7s} {'nomate':>7s} {'wrong':>6s}   mean depth of the last info line")
    for name, go in modes:
        for kind in ("quiet", "forcing"):
            sub = [i for i in items if i[3] == kind]
            if not sub:
                continue
            cnt = {"shortest": 0, "longer": 0, "nomate": 0, "wrong": 0}
            dsum = 0
            for fen, n, firsts, _ in sub:
                bm, k, d = run_mode(p, fen, go)
                dsum += d
                if k is None:
                    cnt["nomate"] += 1
                elif k < n:                                 # a negative mate (scored as the side being mated) or a mate too short
                    cnt["wrong"] += 1
                elif k == n:
                    cnt["shortest" if bm in firsts else "wrong"] += 1
                else:
                    cnt["longer"] += 1
            wrong += cnt["wrong"]
            print(f"{name:16s} {kind:8s} {len(sub):4d} {100 * cnt['shortest'] / len(sub):8.1f}% {100 * cnt['longer'] / len(sub):6.1f}% "
                  f"{100 * cnt['nomate'] / len(sub):6.1f}% {cnt['wrong']:6d}   {dsum / len(sub):.1f}")
    p.stdin.write("quit\n"); p.stdin.flush()
    finish(p)
    print("WRONG ANSWERS" if wrong else "report done (no wrong answer)")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
