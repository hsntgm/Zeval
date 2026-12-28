#!/usr/bin/env python3
"""The evaluation cache (src/eval.asm, EV_HASH) does not change the search, and every hit holds the value of a fresh evaluation.

Builds single-unit engines with tests/build1.sh (needs nasm + ld, Linux) and requires of each the node counts and best moves of
tests/golden_depth8.json (t_golden.py: IDENTICAL): the default, -DEV_HASH=0 (no cache), -DEV_HBITS=1 (2 entries, a replacement at nearly
every store) and -DEVHVERIFY (every hit is evaluated again; a difference ends the process with exit code 45).
The EVHVERIFY build then searches the endgame starts of tests/endgames.epd (bare kings and pawnless endings, whose special evaluations
depend on the side to move and must stay out of the cache) and also with EV_R50, EV_LAZY and EV_ENDG3 on (the rules of EV_ENDG3 read the
side to move: pawn against pawn, rook or queen against pawn, two knights against pawn).
Self-test: with -DEVHBREAK=1 (a hit without the sign of Black) the check must stop with exit code 45.  Prints the hit rate.
usage: python3 tests/t_evhash.py [--depth 10]     about 1 minute.   Exit code 0 = PASSED, 1 = a difference, 2 = nasm / ld missing."""
import argparse, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser(); ap.add_argument("--depth", type=int, default=10); a = ap.parse_args()
if not (shutil.which("nasm") and shutil.which("ld")):
    print("SKIP t_evhash: nasm / ld not found"); sys.exit(2)
ok = True


def check(good, what):
    global ok
    print(("PASS " if good else "FAIL ") + what, flush=True)
    ok = ok and good


def build(d, name, flags):
    exe = os.path.join(d, name)
    r = subprocess.run(["bash", os.path.join(HERE, "build1.sh"), exe] + flags, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode:
        print(f"FAIL {name}: build failed\n{r.stdout.decode()[-800:]}"); sys.exit(1)
    return exe


def search(exe, fens, depth, extra=""):
    text = "uci\n" + "".join(f"ucinewgame\nposition fen {f}\ngo depth {depth}\n" for f in fens) + extra + "quit\n"
    p = subprocess.run([exe], input=text, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=900)
    return p.returncode, p.stdout


def tree(out):
    """best move and node count of every search (the time and speed fields differ from run to run)"""
    res, n = [], ""
    for l in out.splitlines():
        f = l.split()
        if l.startswith("info depth") and "nodes" in f:
            n = f[f.index("nodes") + 1]
        elif l.startswith("bestmove"):
            res.append((f[1], n))
    return res


START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
with open(os.path.join(HERE, "endgames.epd")) as fh:
    ends = [" ".join(l.split(";")[0].split()[:4]) + " 0 1" for l in fh if l.strip() and not l.startswith("#")]
ends += ["8/8/3k4/8/8/3K4/4R3/5b2 w - - 0 1", "8/8/3k4/8/8/3K4/4R3/5n2 b - - 0 1", "8/8/3k4/8/3r4/3K4/4Q3/8 w - - 0 1",
         "8/8/3k4/8/8/3K4/4P3/8 w - - 0 1", "8/8/3k4/8/8/3KBN2/8/8 b - - 0 1"]
with tempfile.TemporaryDirectory() as d:
    exe = {}
    for name, flags in [("default", []), ("off", ["-DEV_HASH=0"]), ("tiny", ["-DEV_HBITS=1"]), ("verify", ["-DEVHVERIFY"])]:
        exe[name] = build(d, name, flags)
        out = subprocess.run([sys.executable, "-B", os.path.join(HERE, "t_golden.py"), exe[name]], stdout=subprocess.PIPE).stdout.decode()
        last = (out.strip().splitlines() or ["(no output)"])[-1]
        check("IDENTICAL" in last, f"{name:8s} {last}")
    rc0, o0 = search(exe["off"], ends, a.depth)
    rc1, o1 = search(exe["verify"], ends, a.depth)
    check(rc0 == 0 and rc1 == 0 and len(tree(o0)) == len(ends) and tree(o0) == tree(o1),
          f"{len(ends)} endgame starts, depth {a.depth}: exit codes {rc0} / {rc1}, the same trees")
    for flags in (["-DEV_R50=1"], ["-DEV_LAZY=1"]):
        rc, o = search(build(d, "v", ["-DEVHVERIFY"] + flags), ends[::4] + [START], a.depth)
        check(rc == 0, f"EVHVERIFY {' '.join(flags)}: exit code {rc}")
    kpkp = ["8/8/8/1p6/8/4K3/5P2/3k4 w - - 0 1", "8/5p2/8/8/1P6/8/3k4/5K2 b - - 0 1", "8/8/3k4/8/1p6/8/6K1/R7 w - - 0 1", "8/8/8/8/2k5/2p5/8/3K3R b - - 0 1",
            "8/8/8/8/8/1kp5/8/4K2Q w - - 0 1", "8/8/3k4/3p4/8/2N1N3/3K4/8 w - - 0 1"]
    rc, o = search(build(d, "e3", ["-DEVHVERIFY", "-DEV_ENDG3=1"]), kpkp + ends[::4] + [START], a.depth)
    check(rc == 0, f"EVHVERIFY -DEV_ENDG3=1: exit code {rc}")
    rc, o = search(build(d, "brk", ["-DEVHVERIFY", "-DEVHBREAK=1"]), [START], a.depth)
    check(rc == 45, f"self-test: the deliberate fault stops with exit code {rc} (45 expected)")
    rc, o = search(build(d, "prof", ["-DEVALPROF"]), [START], 13, "evalprof\n")
    f = [l for l in o.splitlines() if l.startswith("evalprof")][-1].split()
    i = f.index("evhash")
    print(f"     start position depth 13: {f[i + 2]} probes, {f[i + 4]} hits ({100.0 * int(f[i + 4]) / max(int(f[i + 2]), 1):.1f}%)")
print("ALL PASSED" if ok else "FAILED")
sys.exit(0 if ok else 1)
