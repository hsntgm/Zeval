#!/usr/bin/env python3
"""Thread units: does every unit - every per-thread copy of the search code, each with its own state block - search
exactly like unit 0, when it runs in a helper thread?

Linux only (needs nasm and ld; nm and objdump for the audit).  Builds a TEST binary (-DUNITTEST, not part of the release) in a temp dir:
zeval.asm assembled once per unit (nasm -DUNIT=k), linked together.  The test build adds the UCI option "Unit" (setoption name Unit value k):
"go" then runs the search in a freshly created helper thread (raw clone, own stack) of unit k; the main thread waits.  The position is
copied from unit 0 (unit_import), the root result copied back (unit_export).

  1. golden:     for every unit k: tests/t_golden.py with GOLDEN_OPTS="Unit=k" must give the recorded 60 positions / depth 8 (tests/golden_depth8.json)
                 (the node counts printed by unit k's own counter), 0 mismatches.
  2. self-test:  a build in which a helper unit does NOT receive the position (-DUNITBREAK) must fail the golden test, i.e. the test really
                 runs unit k's code on unit k's block.
  3. audit:      per helper object: the undefined symbols (what the unit takes from unit 0) must all be on the shared list, none may be one of
                 the thread-local symbols, and the thread-local symbols must be defined in the object itself.
  4. layout:     the state blocks of all units are distinct, do not overlap, and have the same size.
  5. lines:      units 1, N/2 and N-1 print the same info lines as unit 0, the whole pv included (depth, score, nodes, pv, bestmove;
                 20 golden positions and one with a promotion, at depth 9, ucinewgame before each): golden compares only the first pv move.  A unit k prints its
                 lines from its own board; the promotion letter must not come from unit 0's.  Self-test: -DUNITPVBREAK (the moves of a
                 unit k >= 1 printed as by unit 0, reading unit 0's board) must fail it.

usage:  python3 tests/t_units.py [--units 64] [--bb 0|1]           (default 64 units, magic-bitboard build)
Exit code 0 = everything passed.
"""
import json, os, re, subprocess, sys, tempfile, shutil

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
args = sys.argv[1:]
N = int(args[args.index("--units") + 1]) if "--units" in args else 64
BB = args[args.index("--bb") + 1] if "--bb" in args else "1"
GOLD = "golden_depth8.json" if BB == "1" else "golden_depth8_0x88.json"
BBFLAGS = [f"-DBB={BB}"] + ([] if BB == "1" else ["-DDEV8SEARCH"])      # golden_depth8_0x88.json = the 0x88 engine with the DEV8SEARCH search

TL = "board stm castle epsq halfm ksq hashk mgsc egsc phase gply cnt bbp bbc ply seldep itdepth nodes rootbest rootscore rpvlen rpv sevals pvlen killers histtab pvtab ustack".split()
if BB == "0": TL = [t for t in TL if t not in ("bbp", "bbc")]

def sh(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode: print("FAILED:", " ".join(cmd), "\n", r.stdout[-800:], r.stderr[-1500:]); sys.exit(2)
    return r.stdout

def build(tmp, name, extra, units=None):
    units = units or N
    asm_path = os.path.join(tmp, "zeval.asm")
    parts = ["p1_data.asm", "eval.asm", "p2_core.asm", "p2b_bb_data.inc", "p2b_bb.asm", "p3_cmd.asm", "p4_search.asm", "p5_main.asm", "p6_win.asm", "p7_units.asm", "p8_tb.asm", "p9_numa.asm"]
    with open(asm_path, "wb") as o:
        for p in parts: o.write(open(os.path.join(ROOT, "src", p), "rb").read())
    objs = []
    for k in range(units):
        ob = os.path.join(tmp, f"{name}_u{k}.o")
        sh(["nasm", "-f", "elf64", f"-DUNIT={k}", f"-DNUNITS={units}"] + BBFLAGS + ["-DUNITTEST"] + extra + [asm_path, "-o", ob]); objs.append(ob)
    exe = os.path.join(tmp, name)
    sh(["ld"] + objs + ["-o", exe])
    return exe, objs

def golden(exe, unit):
    env = dict(os.environ, GOLDEN_OPTS=f"Unit={unit}")
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "t_golden.py"), exe, os.path.join(HERE, GOLD)], capture_output=True, text=True, env=env, timeout=600)
    except subprocess.TimeoutExpired:
        return False, "timeout (600 s): the golden run hung"
    last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "(no output) " + r.stderr[-200:]
    return r.returncode == 0, last

LINE_RE = re.compile(r"^info depth (\d+) .*?score (\w+ -?\d+) .*?nodes (\d+) .*? pv (.*)$")

def lines(exe, unit, fens, depth):
    """the info lines (depth, score, nodes, pv) and the bestmove of a search of every position by unit 'unit'; ucinewgame before each"""
    p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    def send(s): p.stdin.write(s + "\n"); p.stdin.flush()
    def until(tok, out=None):
        while True:
            l = p.stdout.readline()
            if not l: raise RuntimeError(f"unit {unit}: the engine ended before '{tok}'")
            m = LINE_RE.match(l.strip())
            if out is not None and m: out.append(m.groups())
            if l.startswith(tok):
                if out is not None: out.append(l.strip())
                return
    res = []
    try:
        send("uci"); until("uciok"); send(f"setoption name Unit value {unit}")
        for f in fens:
            r = []; send("ucinewgame"); send("isready"); until("readyok")
            send(f"position fen {f}"); send(f"go depth {depth}"); until("bestmove", r); res.append(r)
        send("quit"); p.wait(30)
    finally:
        if p.poll() is None: p.kill()
    return res

def same_lines(exe, units, fens, depth=9):
    """-> (ok, text): units print the same lines as unit 0"""
    ref = lines(exe, 0, fens, depth)
    for k in units:
        got = lines(exe, k, fens, depth)
        for i, (a, b) in enumerate(zip(ref, got)):
            if a != b:
                d = next(j for j, (x, y) in enumerate(zip(a, b)) if x != y) if any(x != y for x, y in zip(a, b)) else min(len(a), len(b))
                return False, f"unit {k}, position {i + 1}: {b[d] if d < len(b) else '-'} (unit 0: {a[d] if d < len(a) else '-'})"
    return True, f"{len(fens)} positions, {sum(len(r) for r in ref)} lines each"

bad = 0
def check(ok, msg):
    global bad
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: bad += 1

tmp = tempfile.mkdtemp(prefix="t_units_")
try:
    exe, objs = build(tmp, "zeval_ut", [])
    # 1. golden for every unit (0 = unit 0 in a helper thread as well)
    for k in range(N):
        ok, last = golden(exe, k)
        check(ok, f"golden, search in a helper thread of unit {k}: {last}")
    # 2. self-test (a broken variant must be caught)
    exeb, _ = build(tmp, "zeval_break", ["-DUNITBREAK"])
    ok, last = golden(exeb, 1 if N > 1 else 0)
    check(not ok or N == 1, f"self-test: a unit that does not receive the position FAILS the golden test ({last})" if N > 1 else "self-test skipped (1 unit)")
    # 3. audit of the helper objects
    shared_ok = None
    for k in range(1, N):
        und = set(l.split()[-1] for l in sh(["nm", "-u", objs[k]]).splitlines() if l.strip())
        defd = set(l.split()[-1] for l in sh(["nm", objs[k]]).splitlines() if len(l.split()) == 3 and l.split()[1] in "bBtTdD")
        leak = sorted(und & set(TL)); missing = sorted(set(TL) - defd)
        check(not leak and not missing, f"audit unit {k}: {len(und)} undefined symbols taken from unit 0, thread-local symbols shared: {leak or 'none'}, not defined locally: {missing or 'none'}")
        if shared_ok is None: shared_ok = und
        else: check(und == shared_ok, f"audit unit {k}: same shared symbols as unit 1" if und == shared_ok else f"audit unit {k}: shared symbols differ from unit 1: {sorted(und ^ shared_ok)}")
    if shared_ok: print("     shared symbols the helper units use:", " ".join(sorted(shared_ok)))
    # 4. layout of the state blocks
    syms = {}
    for l in sh(["nm", exe]).splitlines():
        m = re.match(r"([0-9a-f]+) \w (tlb_(\d+))$", l)
        if m: syms[int(m[3])] = int(m[1], 16)
    byunit = [syms[k] for k in sorted(syms)]
    gaps = [b - a for a, b in zip(byunit, byunit[1:])]
    check(len(syms) == N and len(set(byunit)) == N, f"layout: {len(syms)} state blocks at distinct addresses")
    # unit 0's object also holds the shared tables, so only the blocks of the helper units 1.. are compared with each other
    helper_gaps = gaps[1:-1] if len(gaps) > 2 else gaps[1:]
    check(all(g >= 0x40000 for g in gaps) and len(set(helper_gaps)) <= 1,
          f"layout: no overlap (block >= 266 KB), helper blocks equally spaced (spacing {sorted(set(helper_gaps))} bytes, unit 0 -> 1: {gaps[0] if gaps else '-'})")
    # 5. whole info lines, pv included (golden compares the first pv move only)
    if N > 1:
        fens = json.load(open(os.path.join(HERE, GOLD)))["fens"][:20] + ["8/8/P7/8/8/6k1/8/6K1 w - - 0 1"]        # the last one: its pv promotes a pawn from a square that is empty at the root
        units = sorted({1, N // 2, N - 1} - {0})
        ok, txt = same_lines(exe, units, fens)
        check(ok, f"lines: units {units} print the same info lines as unit 0, pv included ({txt})")
        exep, _ = build(tmp, "zeval_pvbreak", ["-DUNITPVBREAK"], units=2)
        ok, txt = same_lines(exep, [1], fens)
        check(not ok, f"self-test: a unit that prints its moves from unit 0's board FAILS the line test ({txt})")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASSED" if not bad else f"{bad} FAILED")
sys.exit(1 if bad else 0)
