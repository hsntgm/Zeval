#!/usr/bin/env python3
"""The tablebase root (a build with SYZYGY 1, the default of the bitboard build; src/p8_tb.asm, tb_root): the root moves ranked by DTZ (or WDL), against a reference ranking
built from python-chess's probe_dtz / probe_wdl.

When the root has at most SyzygyProbeLimit men (and not more than the tables found) and no castling rights, every legal root move
(of the go searchmoves list) is ranked; only the moves of the best rank are searched, the score printed while no mate is found is
the score of that rank, and every ranked move counts as a tablebase hit.  Ranking (c = fifty-move counter of the root, dtz = the
distance after the move counted from the root, a resetting move by its WDL value 1 / 101 / 0 / -101 / -1, a mating move 1):
  dtz > 0: 1000 when dtz + c <= 99 and no position since the last capture or pawn move occurred twice, else 1000 - (dtz + c)
  dtz < 0: -1000 when -2 dtz + c < 100, else -1000 + (-dtz + c);  0: 0
Printed score (b = 900 with Syzygy50MoveRule, else 1): rank >= b: 29799; 0 < rank < b: max(3, rank - 800) // 2; 0: 0; the negatives
for losses.  Without DTZ tables: ranks 1000 / 899 / 0 / -899 / -1000 by WDL, printed 29799 / 1 (29799 without the rule) / 0 / ...

Cases, each over random positions of every class of 3 .. 5 men ("go depth D", checked: the best move is of the best rank; the
score is the rank's score or a mate of the right sign; tbhits = the number of ranked moves when the search does not probe):
  dtz        fifty-move counter 0, 40, 85, 97 (the rank of a win starts to depend on dtz) with and without Syzygy50MoveRule;
             counter 97 also with Threads 2 (a multi-unit build: build/build.sh)
  rep        the root reached again by four reversible moves (a repetition since the last capture or pawn move)
  smoves     go searchmoves with part of the legal moves: only those are ranked
  wdl        a directory with the WDL files only: ranked by WDL (the search still probes after a win)
  partial    the tables of 4 men only, roots of 4 men: a root whose DTZ ranking needs a table of 3 men is ranked by WDL when
             that needs none, else not at all (no ranking score) - or, when a winning capture or pawn move decided a probe before
             the move into the missing table was tried, with the score of the complete tables
  off        SyzygyProbeLimit 3 / no tables: no ranking (the engine searches every move; tbhits 0 without tables)
  play       (--play N) N games from random won positions of 4 and 5 men (WDL 2 for the side to move), the engine on both sides
             with tables (go depth 6, the whole game as "position fen ... moves ..."): every game ends in a mate by the winner,
             never in a draw by the fifty-move rule, repetition or stalemate

usage: python3 tests/t_tbroot.py --tb DIR [--engine ./zeval] [--n 3] [--depth 7] [--play 200] [--workers W] [--seed S]
Exit code 0 = all passed, 1 = a check failed, 2 = engine error / not a SYZYGY build."""
import argparse, os, random, re, shutil, sys, tempfile
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _eng
from _eng import resolve, start, expect, finish, need_engine
from t_syzygy import disk_tables, men, place, random_positions, run, setpath

TBW = 29799
FAILS = []
TBDIR = None


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)


def dbz(w):
    return {2: 1, 1: 101, 0: 0, -1: -101, -2: -1}[w]


def has_repeated(b):
    """a position since the last capture or pawn move occurred twice (over the moves played from the FEN)"""
    import chess
    n = min(b.halfmove_clock, len(b.move_stack))
    c = b.copy()
    keys = [c._transposition_key()]
    for _ in range(n):
        c.pop()
        keys.append(c._transposition_key())
    return any(keys[a] == keys[x] for a in range(len(keys)) for x in range(a + 4, len(keys), 2))


def reference(t, b, moves, r50, dtz_ok=True):
    """-> (ranks {uci: rank}, printed score of the best rank, True: ranked by DTZ) or None when the tables lack a needed class.
    A DTZ ranking that misses a table falls back to WDL, as the engine does"""
    if dtz_ok:
        r = reference1(t, b, moves, r50, True)
        if r is not None:
            return r
    return reference1(t, b, moves, r50, False)


def reference1(t, b, moves, r50, dtz_ok):
    import chess
    c50, rep = b.halfmove_clock, has_repeated(b)
    ranks = {}
    n0 = len(b.move_stack)
    try:
        for m in moves:
            b.push(m)
            if dtz_ok:
                if b.halfmove_clock == 0:
                    d = dbz(-t.probe_wdl(b))
                else:
                    d = -t.probe_dtz(b)
                    d = d + 1 if d > 0 else d - 1 if d < 0 else 0
                if b.is_check() and d == 2 and not any(b.legal_moves):
                    d = 1
                r = (1000 if d + c50 <= 99 and not rep else 1000 - (d + c50)) if d > 0 else \
                    (-1000 if -d * 2 + c50 < 100 else -1000 + (-d + c50)) if d < 0 else 0
            else:
                r = {-2: -1000, -1: -899, 0: 0, 1: 899, 2: 1000}[-t.probe_wdl(b)]
            b.pop()
            ranks[m.uci()] = r
    except (KeyError, chess.syzygy.MissingTableError):
        while b.move_stack and len(b.move_stack) > n0:
            b.pop()
        return None
    top = max(ranks.values())
    if dtz_ok:
        bound = 900 if r50 else 1
        s = TBW if top >= bound else max(3, top - 800) // 2 if top > 0 else 0 if top == 0 else \
            -(max(3, -top - 800) // 2) if top > -bound else -TBW
    else:
        s = {1000: TBW, 899: 1 if r50 else TBW, 0: 0, -899: -1 if r50 else -TBW, -1000: -TBW}[top]
    return ranks, s, dtz_ok


def searches(args):
    """one engine: options, then for every (fen, moves, searchmoves): go depth D -> [(kind, value, bestmove, tbhits)]"""
    eng, opts, jobs, depth = args
    p = start(eng)
    w = lambda s: (p.stdin.write(s + "\n"), p.stdin.flush())
    w("uci")
    expect(p, "uciok")
    for o in opts:
        w(o)
    w("isready")
    expect(p, "readyok", timeout=300)
    res = []
    for fen, mv, sm in jobs:
        w("ucinewgame")
        w("position fen " + fen + (" moves " + " ".join(mv) if mv else ""))
        w(f"go depth {depth}" + (" searchmoves " + " ".join(sm) if sm else ""))
        lines = []
        bm = expect(p, "bestmove", timeout=600, collect=lines)
        info = [ln for ln in lines if ln.startswith("info depth") and " score " in ln]
        if not info:
            res.append(("none", 0, bm.split()[1], 0))
            continue
        m = re.search(r" score (cp|mate) (-?\d+)", info[-1])
        th = re.search(r" tbhits (\d+)", info[-1])
        res.append((m.group(1), int(m.group(2)), bm.split()[1], int(th.group(1))))
    w("quit")
    finish(p)
    return res


def run_jobs(eng, jobs, depth, workers, opts):
    chunks = [jobs[i::workers] for i in range(workers)]
    out = {}
    with Pool(workers) as pool:
        for part, res in zip([c for c in chunks if c], pool.map(searches, [(eng, opts, c, depth) for c in chunks if c])):
            for j, r in zip(part, res):
                out[j] = r
    return out


def verify(label, tbdir, jobs, out, r50, dtz_ok=True, probes=False, full=None):
    """full: the complete tables, for the roots that tbdir cannot rank: the engine may still rank one (a winning capture or pawn
    move decides a probe before a move into a missing table is tried, in the order of the move generator), and then its score
    must be the complete tables' one"""
    import chess, chess.syzygy
    bad_move, bad_score, bad_hits, n, mates, uniq, mid, nfail, bad_fail, nwdl, nranked = [], [], [], 0, 0, 0, 0, 0, [], 0, 0
    with chess.syzygy.open_tablebase(tbdir) as t:
        for j in jobs:
            fen, mv, sm = j
            b = chess.Board(fen)
            for x in mv:
                b.push_uci(x)
            moves = [m for m in b.legal_moves if not sm or m.uci() in sm]
            if not moves:
                continue
            ref = reference(t, b, moves, r50, dtz_ok)
            if ref is None:                             # a table is missing for some move: no ranking score, or the true one
                nfail += 1
                if out[j][0] == "cp" and abs(out[j][1]) == TBW:
                    nranked += 1
                    rf = None
                    if full:
                        with chess.syzygy.open_tablebase(full) as tf:
                            rf = reference(tf, b, moves, r50, dtz_ok)
                    if rf is None or rf[1] != out[j][1]:
                        bad_fail.append((fen, mv, out[j], rf and rf[1]))
                continue
            ranks, s, bydtz = ref
            nwdl += not bydtz
            kind, val, bm, hits = out[j]
            n += 1
            top = max(ranks.values())
            uniq += sum(1 for r in ranks.values() if r == top) == 1
            mid += s not in (0, TBW, -TBW)
            if ranks.get(bm) != top:
                bad_move.append((fen, mv, bm, ranks.get(bm), top))
            if kind == "mate":
                mates += 1
                if (val > 0) != (top > 0) or top == 0:
                    bad_score.append((fen, mv, kind, val, s))
            elif val != s:
                bad_score.append((fen, mv, kind, val, s))
            if not probes and bydtz and hits != len(moves):
                bad_hits.append((fen, mv, hits, len(moves)))
    check(not bad_move, f"{label}: {n} roots ({nwdl} ranked by WDL): the best move is of the best rank ({uniq} with one move of "
          f"that rank; "
          f"{len(bad_move)} not" + (f", e.g. {bad_move[:2]})" if bad_move else ")"))
    check(not bad_score, f"{label}: the printed score is that of the rank ({mates} mates, {mid} cursed or blessed; {len(bad_score)} not"
          + (f", e.g. {bad_score[:2]})" if bad_score else ")"))
    if nfail:
        check(not bad_fail, f"{label}: {nfail} roots with a missing table: no ranking, or ({nranked}) the score of the complete "
              f"tables ({len(bad_fail)} not"
              + (f", e.g. {bad_fail[:2]})" if bad_fail else ")"))
    if not probes:
        check(not bad_hits, f"{label}: tbhits = ranked moves, no probe in the search ({len(bad_hits)} not"
              + (f", e.g. {bad_hits[:2]})" if bad_hits else ")"))


def play(args):
    """one engine plays games from the FENs on both sides -> [(fen, outcome text, plies)]"""
    import chess
    eng, tbdir, fens = args
    p = start(eng)
    w = lambda s: (p.stdin.write(s + "\n"), p.stdin.flush())
    w("uci")
    expect(p, "uciok")
    w(setpath(tbdir))
    w("isready")
    expect(p, "readyok", timeout=300)
    res = []
    for f in fens:
        b = chess.Board(f)
        winner = b.turn
        w("ucinewgame")
        while True:
            if b.is_checkmate():
                res.append((f, "mate" if b.turn != winner else "mated", b.ply()))
                break
            if b.is_stalemate() or b.is_insufficient_material() or b.is_fifty_moves() or b.is_repetition(3) or b.ply() > 600:
                res.append((f, "draw", b.ply()))
                break
            w("position fen " + f + (" moves " + " ".join(m.uci() for m in b.move_stack) if b.move_stack else ""))
            w("go depth 6")
            bm = expect(p, "bestmove", timeout=600).split()[1]
            b.push_uci(bm)
    w("quit")
    finish(p)
    return res


def reversible(b, rnd):
    """four moves (a, b, back a, back b) that are no capture or pawn move and bring the position back, or None"""
    import chess
    quiet = lambda bd, m: not bd.is_capture(m) and bd.piece_type_at(m.from_square) != chess.PAWN
    ms = [m for m in b.legal_moves if quiet(b, m)]
    rnd.shuffle(ms)
    for a in ms[:6]:
        b.push(a)
        rs = [m for m in b.legal_moves if quiet(b, m)]
        rnd.shuffle(rs)
        for r in rs[:6]:
            b.push(r)
            back = chess.Move(a.to_square, a.from_square)
            if back in b.legal_moves:
                b.push(back)
                rback = chess.Move(r.to_square, r.from_square)
                if rback in b.legal_moves:
                    b.pop(); b.pop(); b.pop()
                    return [a.uci(), r.uci(), back.uci(), rback.uci()]
                b.pop()
            b.pop()
        b.pop()
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tb", required=True)
    ap.add_argument("--engine", default="")
    ap.add_argument("--n", type=int, default=3, help="positions per class and case")
    ap.add_argument("--depth", type=int, default=7)
    ap.add_argument("--play", type=int, default=200, help="games from won positions")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    import chess
    eng = need_engine(resolve(a.engine) if a.engine else _eng.ENGINE)
    tbdir = os.path.abspath(a.tb)
    W, Z = disk_tables(tbdir)
    if not W:
        sys.exit(f"no .rtbw files in {tbdir}")
    if not any("SyzygyPath" in ln for ln in run(eng, ["uci"])):
        print("ERROR: the engine has no SyzygyPath option (a bitboard build, or -DSYZYGY=1)", file=sys.stderr)
        sys.exit(2)
    rnd = random.Random(a.seed)
    base = []
    for name in sorted(W):
        if name in Z:
            base += [f for f in random_positions(name, a.n, a.seed) if any(chess.Board(f).legal_moves)]
    opts = lambda r50, extra=(): [setpath(tbdir), f"setoption name Syzygy50MoveRule value {'true' if r50 else 'false'}"] + list(extra)

    # ---- dtz: fifty-move counters
    for c50 in (0, 40, 85, 97):
        jobs = [(f.rsplit(" ", 2)[0] + f" {c50} 1", (), ()) for f in base]
        for r50 in (True, False):
            out = run_jobs(eng, jobs, a.depth, a.workers, opts(r50))
            verify(f"dtz, counter {c50}, {'rule50' if r50 else 'no rule50'}", tbdir, jobs, out, r50)
        if c50 == 97:                                   # the helper threads search the ranked list too (a multi-unit build)
            out = run_jobs(eng, jobs, a.depth, a.workers, opts(True, ["setoption name Threads value 2"]))
            verify(f"dtz, counter {c50}, rule50, Threads 2", tbdir, jobs, out, True)

    # ---- rep: the root again after four reversible moves
    jobs = []
    for f in base:
        mv = reversible(chess.Board(f), rnd)
        if mv:
            jobs.append((f, tuple(mv), ()))
    out = run_jobs(eng, jobs, a.depth, a.workers, opts(True))
    verify(f"rep ({len(jobs)} roots after a repetition)", tbdir, jobs, out, True)

    # ---- smoves: go searchmoves with half of the legal moves
    jobs = []
    for f in base:
        ms = sorted(m.uci() for m in chess.Board(f).legal_moves)
        if len(ms) >= 2:
            jobs.append((f, (), tuple(rnd.sample(ms, max(1, len(ms) // 2)))))
    out = run_jobs(eng, jobs, a.depth, a.workers, opts(True))
    verify("smoves", tbdir, jobs, out, True)

    # ---- wdl: WDL files only
    tmp = tempfile.mkdtemp(prefix="t_tbroot_")
    try:
        for x in W:
            place(os.path.join(tbdir, x + ".rtbw"), os.path.join(tmp, x + ".rtbw"))
        jobs = [(f, (), ()) for f in base]
        for r50 in (True, False):
            out = run_jobs(eng, jobs, a.depth, a.workers, [setpath(tmp), f"setoption name Syzygy50MoveRule value "
                                                           f"{'true' if r50 else 'false'}"])
            verify(f"wdl only, {'rule50' if r50 else 'no rule50'}", tbdir, jobs, out, r50, dtz_ok=False, probes=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---- partial: the tables of 4 men only (a capture into 3 men finds no table: the ranking fails, the search goes on)
    tmp = tempfile.mkdtemp(prefix="t_tbroot_")
    try:
        for x in W:
            if men(x) == 4:
                for ext in (".rtbw", ".rtbz"):
                    if os.path.exists(os.path.join(tbdir, x + ext)):
                        place(os.path.join(tbdir, x + ext), os.path.join(tmp, x + ext))
        jobs = [(f, (), ()) for f in base if chess.popcount(chess.Board(f).occupied) == 4]
        out = run_jobs(eng, jobs, a.depth, a.workers, [setpath(tmp)])
        verify("partial (4-men tables only)", tmp, jobs, out, True, probes=True, full=tbdir)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---- off: no ranking
    jobs = [(f, (), ()) for f in base[::4]]
    for o, what in (([setpath(tbdir), "setoption name SyzygyProbeLimit value 3"], "SyzygyProbeLimit 3"), ([], "no tables")):
        out = run_jobs(eng, jobs, a.depth, a.workers, o)
        hits = [out[j][3] for j in jobs if chess.popcount(chess.Board(j[0]).occupied) > 3]
        rootsc = [out[j] for j in jobs if chess.popcount(chess.Board(j[0]).occupied) > 3 and out[j][0] == "cp"
                  and out[j][1] in (TBW, -TBW)]
        check(not rootsc, f"off, {what}: no root of 4 or 5 men prints the ranking score +-29799 ({len(rootsc)} do)")
        if not o:
            check(all(h == 0 for h in hits), f"off, {what}: tbhits 0 ({sum(1 for h in hits if h)} not)")
    # ---- play: won positions are won
    if a.play:
        import chess.syzygy
        games = []
        with chess.syzygy.open_tablebase(tbdir) as t:
            names = sorted(x for x in W if men(x) >= 4 and x in Z)
            while len(games) < a.play:
                f = random_positions(rnd.choice(names), 1, rnd.random())[0]
                b = chess.Board(f)
                if any(b.legal_moves) and t.probe_wdl(b) == 2:
                    games.append(f)
        chunks = [games[i::a.workers] for i in range(a.workers)]
        with Pool(a.workers) as pool:
            res = [r for part in pool.map(play, [(eng, tbdir, c) for c in chunks if c]) for r in part]
        bad = [r for r in res if r[1] != "mate"]
        plies = sorted(r[2] for r in res)
        check(not bad, f"play: {len(res)} won positions, every game ends in a mate by the winner (longest {plies[-1]} plies; "
              f"{len(bad)} not" + (f", e.g. {bad[:2]})" if bad else ")"))
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
