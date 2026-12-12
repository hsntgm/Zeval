#!/usr/bin/env python3
"""ROOT_INFO: the UCI output of a root with a single move and of a root without a legal move (Linux: nasm, ld).

Builds with tests/build1.sh (one unit, in a temporary folder):
  -DROOT_INFO=0      a single legal move under a time limit is answered at once, without an info line; no legal move: only "bestmove 0000"
  default (ROOT_INFO 1)   a single legal move is searched: under a clock for at most ROOT1_MS (500) ms, with go movetime for its whole time;
                     info lines whose pv starts with the move, the same bestmove; go depth searches it as before; checkmate prints "info depth 0 score mate 0",
                     stalemate "info depth 0 score cp 0", then "bestmove 0000"; the golden search (golden_depth8.json) is unchanged
  -DROOT1_MS=200     the cap follows ROOT1_MS
usage: python3 tests/t_rootinfo.py          Exit code 0 = all passed, 1 = a check failed, 2 = a build failed.
"""
import os, shutil, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _eng import start, expect, finish

SINGLE = "r3Q1k1/2P2ppp/p2p4/4n3/1PP4q/B4NPb/P2N3P/6K1 b - - 0 29"          # one legal move: a8e8
MATED = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"
STALE = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"
FAILS = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)


def build(out, flags):
    r = subprocess.run(["sh", os.path.join(HERE, "build1.sh"), out] + flags, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode or not os.path.isfile(out):
        print(r.stdout[-2000:])
        print(f"ERROR: build {' '.join(flags) or '(default)'} failed")
        sys.exit(2)


def search(eng, fen, go):
    """(lines up to bestmove, milliseconds from 'go' to 'bestmove')"""
    p = start([eng])
    p.stdin.write(f"uci\nisready\nposition fen {fen}\n"); p.stdin.flush()
    expect(p, "readyok", 30)
    lines = []
    t0 = time.time(); p.stdin.write(go + "\n"); p.stdin.flush()
    expect(p, "bestmove", 60, collect=lines)
    dt = (time.time() - t0) * 1000
    p.stdin.write("quit\n"); p.stdin.flush(); finish(p, 10)
    return lines, dt


def pv_lines(lines):
    return [l for l in lines if l.startswith("info") and " pv " in l]


def main():
    tmp = tempfile.mkdtemp(prefix="t_rootinfo_")
    try:
        dflt, ri, ri200 = (os.path.join(tmp, n) for n in ("z0", "z1", "z2"))      # dflt: ROOT_INFO 0 (the old behaviour), ri: the default
        build(dflt, ["-DROOT_INFO=0"]); build(ri, []); build(ri200, ["-DROOT1_MS=200"])

        lines, dt = search(dflt, SINGLE, "go wtime 60000 btime 60000")
        check(not pv_lines(lines) and lines[-1].startswith("bestmove a8e8") and dt < 300,
              f"ROOT_INFO 0, single move, clock: answered at once without an info line ({dt:.0f} ms, {lines[-1]})")
        for fen, name in ((MATED, "checkmate"), (STALE, "stalemate")):
            lines, _ = search(dflt, fen, "go wtime 1000 btime 1000")
            check(lines == ["bestmove 0000"], f"ROOT_INFO 0, {name}: only 'bestmove 0000' ({lines})")

        for go, lo, hi in (("go wtime 60000 btime 60000", 400, 750), ("go wtime 300 btime 300", 0, 550),     # clock: at most ROOT1_MS
                           ("go movetime 1500", 1400, 1750), ("go movetime 100", 50, 350)):              # movetime: its whole time
            lines, dt = search(ri, SINGLE, go)
            pv = pv_lines(lines)
            check(pv and all(l.split(" pv ")[1].split()[0] == "a8e8" for l in pv) and lines[-1].startswith("bestmove a8e8") and lo <= dt < hi,
                  f"ROOT_INFO, single move, {go}: {len(pv)} info lines, pv and bestmove a8e8, {dt:.0f} ms (expected {lo}..{hi})")
        lines, _ = search(ri, SINGLE, "go depth 6")
        check(any(l.startswith("info depth 6 ") for l in pv_lines(lines)) and lines[-1].startswith("bestmove a8e8"),
              "ROOT_INFO, single move, go depth 6: searched to depth 6")
        lines, _ = search(ri, MATED, "go wtime 1000 btime 1000")
        check(lines == ["info depth 0 score mate 0", "bestmove 0000"], f"ROOT_INFO, checkmate: {lines}")
        lines, _ = search(ri, STALE, "go movetime 200")
        check(lines == ["info depth 0 score cp 0", "bestmove 0000"], f"ROOT_INFO, stalemate: {lines}")
        lines, dt = search(ri200, SINGLE, "go wtime 60000 btime 60000")
        check(pv_lines(lines) and 150 <= dt < 450, f"ROOT_INFO, ROOT1_MS 200, single move, clock: {dt:.0f} ms")

        r = subprocess.run([sys.executable, os.path.join(HERE, "t_golden.py"), ri, os.path.join(HERE, "golden_depth8.json")],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        last = (r.stdout.strip().splitlines() or ["(no output) " + r.stderr.strip()[-200:]])[-1]
        check(r.returncode == 0, f"ROOT_INFO, golden_depth8.json: {last}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASSED" if not FAILS else f"FAILED ({len(FAILS)})")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
