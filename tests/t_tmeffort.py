#!/usr/bin/env python3
"""TM_EFFORT 2 (time management): the time factor follows the share of the best move in all nodes of the search.

Builds single-unit engines with tests/build1.sh (needs nasm + ld, Linux):
  1. go depth is not affected: tests/golden_depth8.json with -DTM_EFFORT=2.
  2. -DTM_EFFORT=2 -DTMCDBG prints for every iteration the nodes of the best root move, of all root moves and of the search, and the factor before
     and after the rule.  Searches with a clock, with 1 and 3 threads: the root moves hold every node but one per attempt at the root (so the attempts
     of a missed window are counted too), the best move holds at most all of them, and the factor is the one of the formula.
  3. The same for a -DTUNE build with other values of T103 (TM_EFFB) and T104 (TM_EFFS), also ones that give the least factor.
  4. Self-test: a source that keeps only the last attempt of a move must fail check 2.
usage: python3 tests/t_tmeffort.py     about 1 minute.   Exit code 0 = PASSED, 1 = a difference, 2 = nasm / ld missing."""
import json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
if not (shutil.which("nasm") and shutil.which("ld")):
    print("SKIP t_tmeffort: nasm / ld not found"); sys.exit(2)
with open(os.path.join(HERE, "golden_depth8.json")) as fh: FENS = json.load(fh)["fens"][::4]
with open(os.path.join(ROOT, "src", "p1_data.asm"), encoding="utf-8") as fh: src = fh.read()
B, S = (int(re.search(rf"%define {n} (\d+)", src)[1]) for n in ("TM_EFFB", "TM_EFFS"))
MAX_TRIES = 25                  # attempts at the root in one iteration: the window doubles until it is open
ok = True


def check(good, what):
    global ok
    print(("PASS " if good else "FAIL ") + what, flush=True); ok = ok and good


def build(exe, flags, root=ROOT):
    r = subprocess.run(["bash", os.path.join(root, "tests", "build1.sh"), exe] + flags, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode: print(f"FAIL build {flags}\n{r.stdout.decode()[-800:]}"); sys.exit(1)
    return exe


def lines(exe, opts=()):
    """the numbers of the "tme" lines, one list per search"""
    p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1); r = []
    p.stdin.write("uci\n" + "".join(f"setoption name {n} value {v}\n" for n, v in opts))
    for f in FENS:
        p.stdin.write(f"position fen {f}\ngo wtime 12000 btime 12000 winc 100 binc 100\n"); p.stdin.flush(); r.append([])
        for l in p.stdout:
            if l.startswith("info string tme "): r[-1].append([int(x) for x in l.split()[3:]])
            if l.startswith("bestmove"): break
    p.stdin.write("quit\n"); p.stdin.flush(); p.wait(10)
    return r


def faults(runs, b, s):
    """what is wrong with the lines, or "" ; the number of lines, the iterations with more than one attempt"""
    n = more = 0
    for r in runs:
        root = 0
        for d, best, moves, nodes, f0, f1 in r:
            n += 1; tries = nodes - moves - root; root = nodes - moves
            if not 0 < best <= moves < nodes: return f"depth {d}: best move {best}, root moves {moves}, search {nodes}", n, more
            if d > 4:                                                     # the first line holds the attempts of depth 1 to 4
                if not 1 <= tries <= MAX_TRIES: return f"depth {d}: {tries} nodes of the iteration belong to no root move", n, more
                more += tries > 1
            want = f0 * max(b - s * (best * 1024 // nodes) // 1024, 1) // 1024
            if f1 != want: return f"depth {d}: factor {f0} -> {f1}, the formula gives {want}", n, more
    return ("" if n > 100 and more > 20 else "too few lines to judge"), n, more


with tempfile.TemporaryDirectory() as d:
    exe = build(os.path.join(d, "e2"), ["-DTM_EFFORT=2"])
    out = subprocess.run([sys.executable, "-B", os.path.join(HERE, "t_golden.py"), exe], stdout=subprocess.PIPE).stdout.decode().strip().splitlines() or ["(no output)"]
    check("IDENTICAL" in out[-1], f"go depth: {out[-1]}")
    dbg = build(os.path.join(d, "dbg"), ["-DTM_EFFORT=2", "-DTMCDBG"]); tun = build(os.path.join(d, "tun"), ["-DTM_EFFORT=2", "-DTMCDBG", "-DTUNE"])
    for name, e, opts, b, s in [("1 thread", dbg, [], B, S), ("T103 1500, T104 600", tun, [("T103", 1500), ("T104", 600)], 1500, 600),
                                ("T103 700, T104 2400 (least factor)", tun, [("T103", 700), ("T104", 2400)], 700, 2400)]:
        why, n, more = faults(lines(e, opts), b, s)
        check(not why, f"{name}: {n} iterations, {more} with more than one attempt" + (f": {why}" if why else ""))
    smp = os.path.join(d, "smp"); shutil.copytree(os.path.join(ROOT, "src"), os.path.join(smp, "src")); shutil.copytree(os.path.join(ROOT, "build"), os.path.join(smp, "build"))
    r = subprocess.run(["sh", "build/build.sh"], cwd=smp, env=dict(os.environ, NUNITS="4", NASMFLAGS="-DTM_EFFORT=2 -DTMCDBG"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    exe = os.path.join(smp, "dist", "zeval")
    if not os.path.isfile(exe): check(False, "build with 4 units: " + r.stdout.decode()[-300:])
    else:
        why, n, more = faults(lines(exe, [("Threads", 3)]), B, S)
        check(not why, f"3 threads: {n} iterations, {more} with more than one attempt" + (f": {why}" if why else ""))
    bad = os.path.join(d, "bad"); shutil.copytree(os.path.join(ROOT, "src"), os.path.join(bad, "src")); os.mkdir(os.path.join(bad, "tests"))
    shutil.copy(os.path.join(HERE, "build1.sh"), os.path.join(bad, "tests"))
    f = os.path.join(bad, "src", "p4_search.asm")
    with open(f, encoding="utf-8") as fh: t = fh.read()
    a = "    add [effnd+rdx*8], rax\n"; assert t.count(a) == 1
    with open(f, "w", encoding="utf-8") as fh: fh.write(t.replace(a, "    mov [effnd+rdx*8], rax\n"))
    why, n, more = faults(lines(build(os.path.join(d, "badexe"), ["-DTM_EFFORT=2", "-DTMCDBG"], bad)), B, S)
    check("belong to no root move" in why, f"self-test: only the last attempt counted: {why or 'not found'}")
print("ALL PASSED" if ok else "FAILED")
sys.exit(0 if ok else 1)
