#!/usr/bin/env python3
"""Speed of the tablebase build: time to depth with the tables against the same engine with SyzygyProbeLimit 0 (the tables are
loaded, nothing is probed, the root is not ranked).

Position sets (random, from the classes found in --tb): "5 men" (3 .. 5 men: the root is ranked, the search probes nothing),
"6 men" and "7 men" (a 5-men position plus one or two men, the side to move has a capture: the search enters the tables).  Each
set runs in one engine process per setting ("go depth D" per position after ucinewgame) and reports: positions, nodes, time,
nps, tbhits, tbhits per 1000 nodes, the time with the tables relative to SyzygyProbeLimit 0, and (Linux) the minor / major page
faults of the process during the set (a first read of a page of a mapped table file is a fault: major when the page is not in
the page cache).  A TBPROF test build (sh tests/build1.sh OUT -DSYZYGY=1 -DTBPROF; one thread) adds from its console command
"tbprof": cycles per probe, cycles of the check_time call after a probe, moves made and table reads per probe, cycles per root
ranking.

usage: python3 tests/t_tbspeed.py --tb DIR [--engine ./zeval] [--depth 12] [--n 40] [--threads 1] [--hash 64] [--seed 1]
Only a report (exit code 0); exit code 2 = engine error / not a SYZYGY build."""
import argparse, os, random, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _eng
from _eng import resolve, start, expect, finish, need_engine
from t_syzygy import PT, disk_tables, men, random_positions, run, setpath


def extra_men(W, n, k, seed):
    """n random positions of 5 + k men (a random 5-men position plus k men of random colour, either side to move, no castling)
    where the side to move has a capture"""
    import chess
    rnd = random.Random(f"{seed}-{k}")
    names = sorted(x for x in W if men(x) == 5)
    out = []
    while len(out) < n:
        b = chess.Board(rnd.choice(random_positions(rnd.choice(names), 1, rnd.random())))
        for _ in range(k):
            free = [s for s in range(64) if b.piece_at(s) is None]
            pt = rnd.choice("QRBNPP")
            sq = rnd.choice(free)
            if pt == "P" and not 8 <= sq < 56:
                sq = rnd.choice([s for s in free if 8 <= s < 56])
            b.set_piece_at(sq, chess.Piece(PT[pt], rnd.random() < 0.5))
        b.ep_square = None
        if b.is_valid() and any(b.is_capture(m) for m in b.legal_moves):
            out.append(b.fen())
    return out


def faults(pid):
    try:
        f = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
        return int(f[7]), int(f[9])
    except OSError:
        return None


def tbprof(p):
    w = lambda s: (p.stdin.write(s + "\n"), p.stdin.flush())
    w("tbprof")
    w("isready")
    lines = []
    expect(p, "readyok", timeout=60, collect=lines)
    for ln in lines:
        if ln.startswith("tbprof "):
            t = ln.split()
            return {t[i]: int(t[i + 1]) for i in range(1, len(t) - 1, 2)}
    return None


def measure(eng, tbdir, fens, depth, opts):
    p = start(eng)
    w = lambda s: (p.stdin.write(s + "\n"), p.stdin.flush())
    w("uci")
    expect(p, "uciok")
    for o in [setpath(tbdir)] + opts:
        w(o)
    w("isready")
    expect(p, "readyok", timeout=300)
    pr0 = tbprof(p)
    f0 = faults(p.pid)
    nodes = ms = hits = 0
    wall = time.time()
    for f in fens:
        w("ucinewgame")
        w("position fen " + f)
        w(f"go depth {depth}")
        lines = []
        expect(p, "bestmove", timeout=3600, collect=lines)
        info = [ln for ln in lines if ln.startswith("info depth") and " nodes " in ln]
        if info:
            g = lambda k: int(re.search(rf" {k} (\d+)", info[-1]).group(1))
            nodes += g("nodes")
            ms += g("time")
            hits += g("tbhits")
    wall = time.time() - wall
    f1 = faults(p.pid)
    pr1 = tbprof(p)
    w("quit")
    finish(p)
    r = {"nodes": nodes, "ms": ms, "wall": wall, "hits": hits}
    if f0 and f1:
        r["minflt"], r["majflt"] = f1[0] - f0[0], f1[1] - f0[1]
    if pr0 and pr1:
        r["prof"] = {k: pr1[k] - pr0[k] for k in pr1}
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tb", required=True)
    ap.add_argument("--engine", default="")
    ap.add_argument("--depth", type=int, default=12)
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--hash", type=int, default=64)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    import chess
    eng = need_engine(resolve(a.engine) if a.engine else _eng.ENGINE)
    tbdir = os.path.abspath(a.tb)
    W, _ = disk_tables(tbdir)
    if not W:
        sys.exit(f"no .rtbw files in {tbdir}")
    if not any("SyzygyPath" in ln for ln in run(eng, ["uci"])):
        print("ERROR: the engine has no SyzygyPath option (a bitboard build, or -DSYZYGY=1)", file=sys.stderr)
        sys.exit(2)
    rnd = random.Random(a.seed)
    five = []
    names = sorted(W)
    while len(five) < a.n:
        f = random_positions(rnd.choice(names), 1, rnd.random())[0]
        if any(chess.Board(f).legal_moves):
            five.append(f)
    sets = [("5 men", five), ("6 men", extra_men(W, a.n, 1, a.seed)), ("7 men", extra_men(W, a.n, 2, a.seed))]
    base = [f"setoption name Threads value {a.threads}", f"setoption name Hash value {a.hash}"]
    print(f"depth {a.depth}, {a.n} positions per set, Threads {a.threads}, Hash {a.hash} MB")
    print(f"{'set':7} {'setting':10} {'nodes':>11} {'ms':>8} {'nps':>9} {'tbhits':>9} {'hits/kn':>8} {'time':>6} "
          f"{'minflt':>7} {'majflt':>7}")
    for name, fens in sets:
        res = {}
        for tag, opts in (("limit 0", ["setoption name SyzygyProbeLimit value 0"]), ("tables", [])):
            r = res[tag] = measure(eng, tbdir, fens, a.depth, base + opts)
            nps = r["nodes"] * 1000 // max(1, r["ms"])
            rel = f"{r['ms'] / max(1, res['limit 0']['ms']):.2f}" if tag == "tables" else "1.00"
            print(f"{name:7} {tag:10} {r['nodes']:11d} {r['ms']:8d} {nps:9d} {r['hits']:9d} "
                  f"{1000 * r['hits'] / max(1, r['nodes']):8.2f} {rel:>6} {r.get('minflt', '-'):>7} {r.get('majflt', '-'):>7}")
        pr = res["tables"].get("prof")
        if pr:
            n = max(1, pr["probes"])
            print(f"        tbprof: {pr['probes']} probes ({pr['fails']} failed), {pr['cycles'] // n} cycles / probe, "
                  f"{pr['checkcycles'] // max(1, pr['slow'])} cycles / check_time, {pr['moves'] / n:.2f} moves and {pr['reads'] / n:.2f} "
                  f"reads / probe (root rankings included), {pr['slow']} slow probes (check_time), {pr['roots']} root rankings, "
                  f"{pr['rootcycles'] // max(1, pr['roots'])} cycles / ranking")


if __name__ == "__main__":
    main()
