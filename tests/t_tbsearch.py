#!/usr/bin/env python3
"""The tablebase probe in the search (a build with SYZYGY 1, the default of the bitboard build; src/p4_search.asm at .nott): limits, scores and soundness against python-chess.

The search probes a position of at most tb_card men right after a capture or a pawn move (fifty-move counter 0), without castling
rights, not at the root; with exactly tb_card men only from depth tb_pdx on.  A win scores TBW - ply (TBW = 29799), a loss
-(TBW - ply); with Syzygy50MoveRule a cursed win / blessed loss scores +2 / -2.  So a score of exactly TBW - 1 = 29798 at the root
can only come from a child (ply 1) that the tables call lost for its side to move.

  limits    tbinfo's tb_card / tb_pdx follow SyzygyPath, SyzygyProbeLimit and SyzygyProbeDepth (a limit above the tables found
            probes the largest tables at every depth); no path: tb_card 0
  tbhits    "info ... tbhits n": 0 without tables and with SyzygyProbeLimit 0, > 0 with tables, also with Threads 2 (the
            counters of the helper threads are added)
  sound     N random positions per class of 3 .. 5 men (fifty-move counter 0), "go depth D": a score in the tablebase band
            (29672 .. 29799) or a mate must agree with python-chess's probe_wdl of the root (a win: WDL 2, or >= 1 without the
            fifty-move rule; a loss: -2 / <= -1).  Such a root is ranked by DTZ (tests/t_tbroot.py) and prints the score of the
            ranking (29799 for a win); its search then probes nothing: the probe in the search is checked by the positions of 6 men
  complete  the same positions and random positions of 6 men with a capture into the tables: when a capture or pawn move leads to
            a position that python-chess calls lost for the side to move there (-2; <= -1 without the fifty-move rule), the score
            is at least 29798 or a mate; a score of exactly 29798 has a best move that leads to such a position
  limit     with SyzygyProbeLimit 4, and with SyzygyProbeDepth 100 (5-men tables only at depth >= 100): a score of exactly
            29798 has a best move to a position of at most 4 men
  hash      Hash 1 MB, depth D + 2: the stored probe results (depth + 6) crowd a small table; still sound and complete
  movetime  go movetime 100 on positions of 6 men with the tables: every answer within 250 ms
  cursed    (--cursed N) positions of 6 men whose only winning capture leads to a cursed win: with Syzygy50MoveRule never
            29798 (the line is a draw, +2), without it 29798 or a mate
Each case runs with Syzygy50MoveRule true and false, and the sound / complete checks also with Threads 2 (a multi-unit build:
build/build.sh; the one-unit build of tests/build1.sh searches with one thread).

usage: python3 tests/t_tbsearch.py --tb DIR [--engine ./zeval] [--n 6] [--six 400] [--cursed 60] [--depth 8] [--workers W]
                                   [--seed S]
Exit code 0 = all passed, 1 = a check failed, 2 = engine error / not a SYZYGY build."""
import argparse, os, random, re, shutil, sys, tempfile
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _eng
from _eng import resolve, start, expect, finish, need_engine
from t_syzygy import PT, disk_tables, men, place, random_positions, run, setpath, tbinfo

TBW = 29799
FAILS = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)


def searches(args):
    """one engine: options, then 'go depth D' for every FEN -> [(fen, score kind, value, bestmove, tbhits)]"""
    eng, opts, fens, depth = args
    p = start(eng)
    w = lambda s: (p.stdin.write(s + "\n"), p.stdin.flush())
    w("uci")
    expect(p, "uciok")
    for o in opts:
        w(o)
    w("isready")
    expect(p, "readyok", timeout=300)
    res = []
    for f in fens:
        w("ucinewgame")
        w("position fen " + f)
        w(f"go depth {depth}")
        lines = []
        bm = expect(p, "bestmove", timeout=600, collect=lines)
        info = [ln for ln in lines if ln.startswith("info depth") and " score " in ln]
        if not info:                                    # no legal move: no search
            res.append((f, "none", 0, bm.split()[1], 0))
            continue
        m = re.search(r" score (cp|mate) (-?\d+)", info[-1])
        th = re.search(r" tbhits (\d+)", info[-1])
        res.append((f, m.group(1), int(m.group(2)), bm.split()[1], int(th.group(1)) if th else -1))
    w("quit")
    finish(p)
    return res


def opts_for(tbdir, r50, threads=1, extra=()):
    return [setpath(tbdir), f"setoption name Syzygy50MoveRule value {'true' if r50 else 'false'}",
            f"setoption name Threads value {threads}"] + list(extra)


def movetime(eng, tbdir, fens, ms):
    """the slowest answer (ms, wall clock from go to bestmove) of 'go movetime ms' over the FENs"""
    import time
    p = start(eng)
    w = lambda s: (p.stdin.write(s + "\n"), p.stdin.flush())
    w("uci")
    expect(p, "uciok")
    w(setpath(tbdir))
    w("isready")
    expect(p, "readyok", timeout=300)
    worst = 0
    for f in fens:
        w("position fen " + f)
        t = time.time()
        w(f"go movetime {ms}")
        expect(p, "bestmove", timeout=60)
        worst = max(worst, int((time.time() - t) * 1000))
    w("quit")
    finish(p)
    return worst


def six_men(tb, n, seed, tbdir=None):
    """random positions of 6 men (either side to move, fifty-move counter 0) where the side to move has a capture into a
    position of 5 men; with tbdir only those where a capture leads to a blessed loss (WDL -1 for the side to move there) and none
    to a loss (-2): a cursed win that the fifty-move rule makes a draw"""
    import chess, chess.syzygy
    rnd = random.Random(f"{seed}-six" + ("-cursed" if tbdir else ""))
    t = chess.syzygy.open_tablebase(tbdir) if tbdir else None
    names = sorted(x for x in tb if men(x) == 5)
    out = []
    while len(out) < n:
        base = chess.Board(rnd.choice(random_positions(rnd.choice(names), 1, rnd.random())))
        free = [s for s in range(64) if base.piece_at(s) is None]
        pt = rnd.choice("QRBNP")
        sq = rnd.choice(free)
        if pt == "P" and not 8 <= sq < 56:
            continue
        base.set_piece_at(sq, chess.Piece(PT[pt], not base.turn))
        base.ep_square = None
        if not base.is_valid() or not any(base.is_capture(m) for m in base.legal_moves):
            continue
        if t:
            ws = set()
            for m in base.legal_moves:
                if base.is_capture(m):
                    base.push(m)
                    try:
                        ws.add(t.probe_wdl(base))
                    except (KeyError, chess.syzygy.MissingTableError):
                        pass
                    base.pop()
            if -1 not in ws or -2 in ws:
                continue
        out.append(base.fen())
    if t:
        t.close()
    return out


def analyse(tbdir, rows, r50, lim=5, check_root=True):
    """python-chess verdicts for the searched positions -> (unsound, incomplete, bad29798, total band / mate claims)"""
    import chess, chess.syzygy
    lost = (lambda w: w == -2) if r50 else (lambda w: w <= -1)
    unsound, incomplete, bad, claims, nexp, ncursed = [], [], [], 0, 0, 0
    with chess.syzygy.open_tablebase(tbdir) as t:
        def wdl(b):
            try:
                return t.probe_wdl(b)
            except (KeyError, chess.syzygy.MissingTableError):
                return None
        for fen, kind, val, bm, _ in rows:
            b = chess.Board(fen)
            win = (kind == "mate" and val > 0) or (kind == "cp" and TBW - 127 <= val <= TBW)
            loss = (kind == "mate" and val < 0) or (kind == "cp" and -TBW <= val <= -(TBW - 127))
            n = chess.popcount(b.occupied)
            if check_root and n <= 5 and (win or loss):
                claims += 1
                w = wdl(b)
                if w is not None and ((win and not (w == 2 or (not r50 and w >= 1))) or
                                      (loss and not (w == -2 or (not r50 and w <= -1)))):
                    unsound.append((fen, kind, val, w))
            # completeness: a zeroing move into a lost position (as the search sees it: at most lim men)
            best = cursed = False
            for m in b.legal_moves:
                if not (b.is_capture(m) or b.piece_type_at(m.from_square) == chess.PAWN):
                    continue
                b.push(m)
                c = chess.popcount(b.occupied)
                if c <= lim and not b.has_castling_rights(chess.WHITE) and not b.has_castling_rights(chess.BLACK):
                    w = wdl(b)
                    if w is not None and lost(w):
                        best = True
                    if w == -1:
                        cursed = True
                b.pop()
            nexp += best
            ncursed += cursed
            if best and not ((kind == "cp" and val >= TBW - 1) or (kind == "mate" and val > 0)):
                incomplete.append((fen, kind, val))
            if kind == "cp" and val == TBW - 1:
                m = chess.Move.from_uci(bm)
                ok = m in b.legal_moves
                if ok:
                    b.push(m)
                    w = wdl(b) if chess.popcount(b.occupied) <= lim else None
                    ok = w is not None and lost(w)
                    b.pop()
                if not ok:
                    bad.append((fen, bm))
    return unsound, incomplete, bad, claims, nexp, ncursed


def run_set(eng, tbdir, fens, depth, workers, opts, label, r50, lim=5, check_root=True):
    chunks = [fens[i::workers] for i in range(workers)]
    rows = []
    with Pool(workers) as pool:
        for part in pool.imap_unordered(searches, [(eng, opts, c, depth) for c in chunks if c]):
            rows += part
    u, inc, bad, claims, nexp, ncursed = analyse(tbdir, rows, r50, lim, check_root)
    nb = sum(1 for r in rows if r[1] == "cp" and r[2] == TBW - 1)
    hits = sum(r[4] for r in rows)
    if check_root:
        check(not u, f"{label}: sound: {claims} band / mate scores of positions of <= 5 men agree with probe_wdl ({len(u)} do not"
              + (f", e.g. {u[:2]})" if u else ")"))
    check(not inc, f"{label}: complete: {nexp} positions with a winning capture or pawn move into the tables ({ncursed} with one "
          f"into a blessed loss), all found ({len(inc)} missed"
          + (f", e.g. {inc[:2]})" if inc else ")"))
    check(not bad, f"{label}: {nb} scores of exactly 29798, each with a best move into a lost position of <= {lim} men"
          + (f" ({len(bad)} not, e.g. {bad[:2]})" if bad else ""))
    return rows, hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tb", required=True)
    ap.add_argument("--engine", default="")
    ap.add_argument("--n", type=int, default=6, help="positions per class of 3 .. 5 men")
    ap.add_argument("--six", type=int, default=400, help="positions of 6 men")
    ap.add_argument("--cursed", type=int, default=60, help="positions of 6 men with a capture into a cursed win only")
    ap.add_argument("--depth", type=int, default=8)
    ap.add_argument("--movetime", type=int, default=40, help="positions of 6 men searched with go movetime 100")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    eng = need_engine(resolve(a.engine) if a.engine else _eng.ENGINE)
    tbdir = os.path.abspath(a.tb)
    W, _ = disk_tables(tbdir)
    if not W:
        sys.exit(f"no .rtbw files in {tbdir}")
    out = run(eng, ["uci"])
    if not any("SyzygyPath" in ln for ln in out):
        print("ERROR: the engine has no SyzygyPath option (a bitboard build, or -DSYZYGY=1)", file=sys.stderr)
        sys.exit(2)
    mx = max(men(x) for x in W)

    # ---- limits
    for cmds, want, what in (([], (0, 0), "no path"), ([setpath(tbdir)], (mx, 1), "tables, defaults"),
                             ([setpath(tbdir), "setoption name SyzygyProbeLimit value 4"], (min(4, mx), 1), "limit 4"),
                             ([setpath(tbdir), "setoption name SyzygyProbeLimit value 2"], (0, 1), "limit 2"),
                             ([setpath(tbdir), "setoption name SyzygyProbeDepth value 7"], (mx, 7), "depth 7"),
                             (["setoption name SyzygyProbeDepth value 7", setpath(tbdir)], (mx, 7), "depth 7 before the path"),
                             ([setpath(tbdir), setpath("")], (0, 0), "path cleared")):
        h, _ = tbinfo(run(eng, cmds + ["tbinfo"]))
        check(h is not None and len(h) == 8 and tuple(h[6:8]) == want, f"limits: {what}: tb_card / tb_pdx {want} (tbinfo {h})")
    small = [x for x in W if men(x) <= 4]
    tmp = tempfile.mkdtemp(prefix="t_tbsearch_")
    try:
        for x in small:
            for ext in (".rtbw", ".rtbz"):
                if os.path.exists(os.path.join(tbdir, x + ext)):
                    place(os.path.join(tbdir, x + ext), os.path.join(tmp, x + ext))
        h, _ = tbinfo(run(eng, [setpath(tmp), "tbinfo"]))
        check(h is not None and tuple(h[6:8]) == (4, 0), f"limits: tables of 4 men, limit 5: tb_card 4 at every depth (tbinfo {h})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---- tbhits
    kq = ["4k3/7p/8/3r4/3Q4/8/P7/4K3 w - - 0 1"]       # 6 men: the root is not ranked (tests/t_tbroot.py), Qxd5 wins
    for opts, want, what in ((["setoption name Threads value 1"], False, "no tables"),
                             ([setpath(tbdir), "setoption name SyzygyProbeLimit value 0"], False, "SyzygyProbeLimit 0"),
                             ([setpath(tbdir)], True, "tables"),
                             ([setpath(tbdir), "setoption name Threads value 2"], True, "tables, Threads 2")):
        r = searches((eng, opts, kq, 8))[0]
        check((r[4] > 0) == want and r[4] >= 0, f"tbhits: {what}: {r[4]} (score {r[1]} {r[2]})")
        if want:
            check(r[1] == "cp" and r[2] == TBW - 1 and r[3] == "d4d5", f"tbhits: {what}: Qxd5 scores 29798 ({r[1]} {r[2]} {r[3]})")
        else:
            check(not (r[1] == "cp" and r[2] > TBW - 128), f"tbhits: {what}: no tablebase score ({r[1]} {r[2]})")

    # ---- sound / complete / limit
    fens = []
    for name in sorted(W):
        fens += random_positions(name, a.n, a.seed)
    six = six_men(W, a.six, a.seed)
    cursed = six_men(W, a.cursed, a.seed, tbdir) if a.cursed else []
    print(f"{len(fens)} positions of 3 .. {mx} men, {len(six)} of 6 men, {len(cursed)} of 6 men with a capture into a cursed win only, "
          f"depth {a.depth}", flush=True)
    for r50 in (True, False):
        tag = "rule50" if r50 else "no rule50"
        _, hits = run_set(eng, tbdir, fens, a.depth, a.workers, opts_for(tbdir, r50), f"{tag}, <= 5 men", r50)
        check(hits > 0, f"{tag}: tbhits over all searches {hits}")
        run_set(eng, tbdir, six, a.depth, a.workers, opts_for(tbdir, r50), f"{tag}, 6 men", r50, check_root=False)
        if cursed:
            rows, _ = run_set(eng, tbdir, cursed, a.depth, a.workers, opts_for(tbdir, r50), f"{tag}, cursed wins", r50,
                              check_root=False)
            if r50:
                n2 = sum(1 for r in rows if r[1] == "cp" and r[2] == 2)
                print(f"     {tag}, cursed wins: {n2} of {len(rows)} score exactly +2 (the cursed win is the best line)")
    sub = fens[::3]
    run_set(eng, tbdir, sub, a.depth, a.workers, opts_for(tbdir, True, 2), "rule50, Threads 2, <= 5 men", True)
    run_set(eng, tbdir, six[::2], a.depth, a.workers, opts_for(tbdir, True, 2), "rule50, Threads 2, 6 men", True, check_root=False)
    if mx >= 5:
        run_set(eng, tbdir, six, a.depth, a.workers, opts_for(tbdir, True, 1, ["setoption name SyzygyProbeLimit value 4"]),
                "limit 4, 6 men", True, lim=4, check_root=False)
        run_set(eng, tbdir, six, a.depth, a.workers, opts_for(tbdir, True, 1, ["setoption name SyzygyProbeDepth value 100"]),
                "depth 100, 6 men", True, lim=4, check_root=False)
    # ---- a small hash: the entries of the probes (depth + 6) crowd the table, the results stay sound and complete
    run_set(eng, tbdir, six, a.depth + 2, a.workers, opts_for(tbdir, True, 1, ["setoption name Hash value 1"]),
            f"Hash 1 MB, depth {a.depth + 2}, 6 men", True, check_root=False)
    # ---- the clock: go movetime with probes in the search
    worst = movetime(eng, tbdir, six[:a.movetime], 100)
    check(worst < 100 + 150, f"movetime 100 on {len(six[:a.movetime])} positions of 6 men with the tables: the slowest answer "
          f"after {worst} ms (< 250)")
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
