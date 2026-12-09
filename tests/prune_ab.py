#!/usr/bin/env python3
"""A / B measurements for a pruning or search-speed change: same tree, CPU time to depth, pawn endings.  A diagnostic tool, not a CI gate
(tools/ci_invariants.sh uses only 'same').  Threads 1, Hash 64 MB, a fresh table for every position (ucinewgame), so a fixed-depth search
is deterministic and two builds can be compared node for node.

usage:
  prune_ab.py same A B [C ...] [--depth 10] [--first 1] [--last 60]
        Every build searches the positions to the fixed depth; score, nodes and first pv move of every iteration and the best move must be
        the same as those of A.  For a switch that claims to change only the speed (PREPRUNE, SEE_PQD, ...).  Exit 0 = the same tree.
  prune_ab.py ttd A B [C ...] [--depth 13] [--first 41] [--last 60] [--reps 9]
        CPU time to a fixed depth: --reps runs of every build, interleaved (the order turns each run, so a slow phase of the machine
        hits every build), CPU time of the engine process (user + system), not wall-clock time.  Prints the nodes, the median CPU time
        with its quartiles, and the median of the per-run ratios against A.  The node counts must not differ between runs (else a warning).
  prune_ab.py pawn A [B ...] --ref R [--depth 14] [--ref-depth 22] [--n 150]
        The pawn endings of tests/endgames.epd (lines marked '# pawn'): the best move of each build at --depth against the best move of R
        (usually the build without the change) at --ref-depth.  A pruning that drops quiet moves can miss a pawn sacrifice or a waiting
        move: fewer agreements than R at the same depth show it.  The reference favours a build that searches like it: run the check
        both ways (each build as the reference); only a loss in both directions counts.

A build (A, B, ...) is an engine path, or build:FLAGS for a single-unit Linux build of this checkout made with tests/build1.sh, e.g.
  build:                       the default build
  build:-DSEE_PQD=0            the default build with one switch changed ("build:-DX=1 -DY=2" for several)
Positions of 'same' and 'ttd': tests/golden_depth8.json, numbered 1 .. 60 (--first / --last, inclusive).
Rules (docs/README.md, section 1.5): positions 1 .. 40 to choose a parameter, 41 .. 60 for the numbers that are reported; time always as
CPU time.  The CPU time of a process needs Linux or macOS (os.wait4), or psutil on Windows.
Exit codes: 0 done (same: the same tree), 1 same: a difference, 2 a build or an engine failed.
"""
import argparse, json, os, re, shlex, statistics, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _eng import resolve, start, expect, EngineGone

TMP = None


def die(msg):
    sys.stderr.write("ERROR: " + msg + "\n")
    sys.exit(2)


BUILT = {}


def engine_of(spec):
    """an engine command (list) for a build spec; build:FLAGS is assembled once into a temporary folder"""
    global TMP
    if spec in BUILT:
        return BUILT[spec]
    if not spec.startswith("build:"):
        cmd = resolve(spec)
        if not (os.path.isfile(cmd[0]) or len(cmd) > 1):
            die(f"engine not found: {spec}")
        return cmd
    if TMP is None:
        TMP = tempfile.mkdtemp(prefix="prune_ab_")
    out = os.path.join(TMP, f"zeval_{len(os.listdir(TMP))}")
    r = subprocess.run(["sh", os.path.join(HERE, "build1.sh"), out] + shlex.split(spec[6:]), capture_output=True, text=True)
    if r.returncode or not os.path.isfile(out):
        die(f"build of '{spec}' failed\n{r.stderr[-800:]}")
    BUILT[spec] = [out]
    return [out]


def cpu_of(pid):
    """user + system CPU seconds of a finished child (reaps it)"""
    _, _, ru = os.wait4(pid, 0)
    return ru.ru_utime + ru.ru_stime


def search(cmd, fens, depth, timeout=900.0):
    """fixed-depth searches of fens; returns (records, total nodes, CPU seconds or None).  records[i] = ['d<depth> <kind> <score> n<nodes> <move>', ...,
    'bestmove <move>'] for position i (the iterations as tests/t_golden.py keeps them)."""
    p = start(cmd)
    ps = None
    if not hasattr(os, "wait4"):
        try:
            import psutil
            ps = psutil.Process(p.pid)
        except ImportError:
            pass
    send = lambda s: (p.stdin.write(s + "\n"), p.stdin.flush())
    recs, nodes = [], 0
    try:
        send("uci"); expect(p, "uciok", 30)
        send("setoption name Threads value 1"); send("setoption name Hash value 64")
        for fen in fens:
            send("ucinewgame"); send("isready"); expect(p, "readyok", 60)
            send(f"position fen {fen}"); send(f"go depth {depth}")
            lines = []; expect(p, "bestmove", timeout, collect=lines)
            rec, last = [], 0
            for l in lines:
                m = re.match(r"info depth (\d+) .*?score (\w+) (-?\d+).*? nodes (\d+).*? pv (\S+)", l)
                if m:
                    rec.append(f"d{m[1]} {m[2]} {m[3]} n{m[4]} {m[5]}"); last = int(m[4])
                elif l.startswith("bestmove"):
                    rec.append(" ".join(l.split()[:2]))
            recs.append(rec); nodes += last
        cpu = None
        if ps is not None:
            t = ps.cpu_times(); cpu = t.user + t.system
        send("quit")
        if hasattr(os, "wait4"):
            cpu = cpu_of(p.pid)
        else:
            p.wait(timeout=30)
        return recs, nodes, cpu
    except (EngineGone, BrokenPipeError, OSError) as e:
        try: p.kill()
        except OSError: pass
        die(f"{' '.join(cmd)}: {e}")


def golden_fens(first, last):
    fens = json.load(open(os.path.join(HERE, "golden_depth8.json")))["fens"]
    if not 1 <= first <= last <= len(fens):
        die(f"positions {first} .. {last}: the set has 1 .. {len(fens)}")
    return fens[first - 1:last]


def cmd_same(a):
    fens = golden_fens(a.first, a.last)
    engs = [(s, engine_of(s)) for s in a.builds]
    ref, nref, _ = search(engs[0][1], fens, a.depth)
    print(f"positions {a.first} .. {a.last}, depth {a.depth}: {engs[0][0]}  {nref:,} nodes")
    bad_any = False
    for spec, cmd in engs[1:]:
        got, n, _ = search(cmd, fens, a.depth)
        bad = [i for i, (x, y) in enumerate(zip(ref, got)) if x != y]
        for i in bad[:3]:
            print(f"  position {a.first + i}:  A {ref[i][-2:]}\n  {'':{len(str(a.first + i)) + 11}}B {got[i][-2:]}")
        print(f"{spec}  {n:,} nodes: " + ("the same tree" if not bad else f"DIFFERENT in {len(bad)} of {len(fens)} positions"))
        bad_any |= bool(bad)
    return 1 if bad_any else 0


def cmd_ttd(a):
    fens = golden_fens(a.first, a.last)
    engs = [(s, engine_of(s)) for s in a.builds]
    if not hasattr(os, "wait4"):
        try: import psutil  # noqa: F401
        except ImportError: die("ttd needs os.wait4 (Linux, macOS) or psutil (pip install psutil)")
    cpu = {s: [] for s, _ in engs}; nod = {s: set() for s, _ in engs}
    print(f"positions {a.first} .. {a.last}, depth {a.depth}, {a.reps} interleaved runs of every build (CPU time of the engine process)")
    for r in range(a.reps):
        order = engs[r % len(engs):] + engs[:r % len(engs)]
        for s, cmd in order:
            _, n, c = search(cmd, fens, a.depth)
            cpu[s].append(c); nod[s].add(n)
        print(f"  run {r + 1}/{a.reps}: " + "  ".join(f"{cpu[s][-1]:.2f}" for s, _ in engs) + " s", flush=True)
    base = engs[0][0]; n0 = min(nod[base])
    for s, _ in engs:
        q = statistics.quantiles(cpu[s], n=4) if len(cpu[s]) > 1 else [cpu[s][0]] * 3
        ratio = statistics.median(c / b for c, b in zip(cpu[s], cpu[base]))
        n = min(nod[s])
        warn = "  WARNING: the node count changed between runs" if len(nod[s]) > 1 else ""
        print(f"{s}\n    nodes {n:,} ({100 * (n / n0 - 1):+.1f} %)   CPU median {statistics.median(cpu[s]):.2f} s, quartiles {q[0]:.2f} .. {q[2]:.2f}"
              f"   per-run ratio to A: median {100 * (ratio - 1):+.1f} %{warn}")
    return 0


def cmd_pawn(a):
    fens = []
    for l in open(os.path.join(HERE, "endgames.epd")):
        body, _, tag = l.partition("#")
        if body.strip() and tag.strip() == "pawn":
            fens.append(body.strip())
    fens = fens[:a.n]
    ref, _, _ = search(engine_of(a.ref), fens, a.ref_depth)
    print(f"{len(fens)} pawn endings; reference {a.ref} at depth {a.ref_depth}")
    for spec in [a.ref] + a.builds:
        got, n, _ = search(engine_of(spec), fens, a.depth)
        agree = sum(x[-1] == y[-1] for x, y in zip(ref, got))
        print(f"{spec}  depth {a.depth}: the reference move in {agree} / {len(fens)}, {n:,} nodes")
    return 0


def main():
    ap = argparse.ArgumentParser(description="A / B measurements of a pruning change (see the module docstring)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("same"); p.add_argument("builds", nargs="+"); p.add_argument("--depth", type=int, default=10)
    p.add_argument("--first", type=int, default=1); p.add_argument("--last", type=int, default=60)
    p = sub.add_parser("ttd"); p.add_argument("builds", nargs="+"); p.add_argument("--depth", type=int, default=13)
    p.add_argument("--first", type=int, default=41); p.add_argument("--last", type=int, default=60); p.add_argument("--reps", type=int, default=9)
    p = sub.add_parser("pawn"); p.add_argument("builds", nargs="*"); p.add_argument("--ref", required=True)
    p.add_argument("--depth", type=int, default=14); p.add_argument("--ref-depth", type=int, default=22); p.add_argument("--n", type=int, default=150)
    a = ap.parse_args()
    if a.cmd == "same" and len(a.builds) < 2:
        ap.error("same needs at least two builds")
    t0 = time.time()
    try:
        rc = {"same": cmd_same, "ttd": cmd_ttd, "pawn": cmd_pawn}[a.cmd](a)
    finally:
        if TMP:
            for f in os.listdir(TMP): os.remove(os.path.join(TMP, f))
            os.rmdir(TMP)
    verdict = {"same": "SAME TREE" if rc == 0 else "DIFFERENT"}.get(a.cmd, "done")
    print(f"{verdict} ({time.time() - t0:.0f} s)")
    sys.exit(rc)


if __name__ == "__main__":
    main()
