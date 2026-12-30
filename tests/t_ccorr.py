#!/usr/bin/env python3
"""CORR_CC check (continuation correction: cctab[earlier move][last move], the rows taken from chp, see p1_data.asm).

The CCVERIFY test build rebuilds the entry of every pair that EVADJ reads and that the end of a node updates from ustack, independently
of chp (the mover at +28, the move at +16; 0 when the node is fewer plies from the root than the pair spans or a move of the pair is a null
move), and exits with code 36 on a difference.  After every clear of the tables (ucinewgame) it checks that the table of every unit is 0,
also of a unit that chdirty does not mark (exit 37).
Part 1: that build with CORR_CC 1, 3 and 3 with CORR_X 0 on many positions.  Part 2: the test build searches the tree of the default
(CORR_CC 3); the default, CORR_CC 1 and CORR_CC 0 search three different trees.  Part 3: builds of NUNITS units with CCVERIFY at Threads=NUNITS, also with CH_SHARED 1
(the helpers' rows point into the main thread's chtab, their cctab is their own).  Part 4: ucinewgame clears cctab: a search after another search and ucinewgame
equals the same search in a fresh engine.
usage:  python3 tests/t_ccorr.py [--random 200] [--nodes 60000] [--seed 5] [--same 40] [--depth 9] [--units 4]
        python3 tests/t_ccorr.py --selftest      (builds eight broken variants; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as E
import t_qthist as Q

ROOT = V.ROOT
VER3 = ["-DCORR_CC=3", "-DCCVERIFY"]

def build(flags, out, patch=None, units=1):
    """patch = (file, regex, replacement[, n]): applied to that source file exactly n times (default 1)"""
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for f in V.SRC:
            s = open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read()
            if patch and f == patch[0]:
                n = patch[3] if len(patch) > 3 else 1
                s, k = re.subn(patch[1], patch[2], s)
                if k != n:
                    raise SystemExit(f"selftest patch did not apply: {patch[1]!r}")
            parts.append(s)
        cat = os.path.join(tmp, "c.asm")
        open(cat, "w", encoding="utf-8", errors="surrogateescape").write("".join(parts))
        objs = []
        for u in range(units):
            o = os.path.join(tmp, f"u{u}.o")
            subprocess.check_call(["nasm", "-f", "elf64", f"-DUNIT={u}", f"-DNUNITS={units}"] + flags + [cat, "-o", o]); objs.append(o)
        subprocess.check_call(["ld"] + objs + ["-o", out])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def nodes_of(out):
    """node total of the last info line before each bestmove"""
    res, last = [], None
    for l in out.splitlines():
        m = re.search(r" nodes (\d+)", l)
        if l.startswith("info") and " depth " in l and m:
            last = int(m.group(1))
        elif l.startswith("bestmove"):
            res.append(last or 0); last = None
    return res

def session(engine, fens, depth):
    """node totals of go depth on each fen in turn, ucinewgame before each; waits for every bestmove before the next command"""
    p = subprocess.Popen([engine], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    def wait(t):
        out = []
        while True:
            l = p.stdout.readline()
            if not l:
                return None
            out.append(l)
            if l.startswith(t):
                return "".join(out)
    try:
        p.stdin.write("uci\n"); wait("uciok")
        res = []
        for f in fens:
            p.stdin.write(f"ucinewgame\nposition fen {f}\ngo depth {depth}\n")
            out = wait("bestmove")
            if out is None:
                return None
            res += nodes_of(out)
        p.stdin.write("quit\n"); p.wait(timeout=60)
        return res if p.returncode == 0 else None
    finally:
        if p.poll() is None:
            p.kill()

def cleared(engine, fens, depth):
    """True when the search of every fens[i + 1] after fens[i] and ucinewgame equals its search in a fresh engine"""
    ok = True
    for a, b in zip(fens, fens[1:]):
        x, y = session(engine, [b], depth), session(engine, [a, b], depth)
        if x is None or y is None or len(x) != 1 or len(y) != 2 or x[0] != y[1]:
            print(f"  not the same after ucinewgame: {b} ({x} / {y})"); ok = False
    return ok

SELF = [   # (name, flags, (file, regex, replacement)); a flag list with -DCH_SHARED=1 runs 4 units at Threads=4
    ("the column taken from the earlier row",        VER3, ("p4_search.asm", r"mov rdi, \[chp\+rcx\*8\+8\]          ; the row of the last move",
                                                            "mov rdi, [chp+rcx*8]")),
    ("a wrong reciprocal of 3",                      VER3, ("p4_search.asm", r"imul edi, edi, 43691", "imul edi, edi, 43690")),
    ("the column index used as a byte offset",       VER3, ("p4_search.asm", r"shr edi, 16                     ; 2 \* column", "shr edi, 17")),
    ("ply - 3 instead of ply - 4",                   VER3, ("p4_search.asm", r"CCPTR -16, 4", "CCPTR -8, 4")),
    ("no test of the earlier row for chdummy",       VER3, ("p4_search.asm", r"(mov rcx, \[chp\+rcx\*8\+\(%1\)\]       ; the row of the earlier move\n)"
                                                            r"    cmp rcx, chdummy\n    je %%z\n", r"\1")),
    ("chpm left at 0",                               VER3, ("p4_search.asm", r"    mov qword \[chp-8\], chdummy      ; CORR_CC: ply -3 \(chpm\)\n", "")),
    ("cctab not cleared by ucinewgame",              ["-DCORR_CC=3"], ("p5_main.asm", r"(    lea rdi, \[rax \+ \(cctab - tlb_0\)\]\n    mov ecx, )\(768\*768\*2\)/8",
                                                            r"\g<1>1")),
    ("a CH_SHARED helper not marked for the clear",  VER3 + ["-DCH_SHARED=1"], ("p7_units.asm", r"%if CONTHIST && \(CH_SHARED == 0 \|\| CORR_CC \|\| PAWN_HIST\)",
                                                            "%if CONTHIST && CH_SHARED == 0", 2)),     # both smp_start variants
]

def selftest(seed):
    fens = Q.positions(120, seed + 3)
    gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:8]
    tmp = tempfile.mkdtemp()
    ok = True
    try:
        e = os.path.join(tmp, "good")
        build(VER3, e)
        done, bad, _ = V.search(e, fens, 30000)
        okc = cleared(e, gold, 8)
        build(VER3 + ["-DCH_SHARED=1"], e + "s", units=4)
        k, code = Q.smp(e + "s", fens[:20], 4, 60000); oks = code == 0 and k == 20
        print(f"selftest (unbroken build passes on {done} positions, clear test {'ok' if okc else 'FAILED'}, 4 units with CH_SHARED "
              f"{'ok' if oks else 'FAILED'}): {'ok' if not bad and okc and oks else 'FAILED'}")
        ok &= not bad and okc and oks
        for name, flags, patch in SELF:
            e = os.path.join(tmp, "broken")
            if "-DCH_SHARED=1" in flags:
                build(flags, e, patch, units=4)
                k, code = Q.smp(e, fens[:20], 4, 60000); caught = code != 0 or k != 20
                print(f"selftest ({name}): caught = {caught}")
                ok &= caught
                continue
            build(flags, e, patch)
            if "-DCCVERIFY" in flags:
                done, bad, _ = V.search(e, fens, 30000); caught = bool(bad)
            else:
                caught = not cleared(e, gold, 8)
            print(f"selftest ({name}): caught = {caught}")
            ok &= caught
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("SELFTEST PASSED" if ok else "SELFTEST FAILED")
    return 0 if ok else 1

def main():
    a = sys.argv[1:]
    def opt(name, default):
        if name in a:
            i = a.index(name); v = type(default)(a[i + 1]); del a[i:i + 2]; return v
        return default
    n = opt("--random", 200); nodes = opt("--nodes", 60000); seed = opt("--seed", 5); same = opt("--same", 40); depth = opt("--depth", 9)
    units = opt("--units", 4)
    if "--selftest" in a:
        sys.exit(selftest(seed))
    tmp = tempfile.mkdtemp()
    rc = 0
    try:
        v3, v1, v3x, on3, on1, dflt, mu, mus = (os.path.join(tmp, x) for x in ("v3", "v1", "v3x", "on3", "on1", "dflt", "mu", "mus"))
        build(VER3, v3); build(["-DCORR_CC=1", "-DCCVERIFY"], v1); build(VER3 + ["-DCORR_X=0"], v3x)
        build([], on3); build(["-DCORR_CC=1"], on1); build(["-DCORR_CC=0"], dflt)
        fens = Q.positions(n, seed)
        for label, e in (("CCVERIFY, CORR_CC 3", v3), ("CCVERIFY, CORR_CC 1", v1), ("CCVERIFY, CORR_CC 3, CORR_X 0", v3x)):
            print(f"part 1: {len(fens)} positions, go nodes {nodes} ({label})")
            done, bad, _ = V.search(e, fens, nodes)
            print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
            rc |= 1 if bad else 0
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + Q.NEAR
        A, B, C, D = (E.go_depth(x, gold, depth) for x in (v3, on3, on1, dflt))
        ok = len(A) == len(B) == len(C) == len(D) == len(gold) and A == B and B != C and B != D and C != D
        print(f"part 2: depth {depth}, {len(gold)} positions: the test build against the default nodes {sum(x[0] for x in A)} / "
              f"{sum(x[0] for x in B)}, {'identical' if A == B else 'DIFFERENT'}; CORR_CC 1 {sum(x[0] for x in C)}, CORR_CC 0 "
              f"{sum(x[0] for x in D)}: {'three trees' if ok else 'NOT three different trees'}")
        rc |= 0 if ok else 1
        build(VER3, mu, units=units); build(VER3 + ["-DCH_SHARED=1"], mus, units=units)
        for label, e in (("", mu), (", CH_SHARED 1", mus)):
            k, code = Q.smp(e, fens[:40], units, 4 * nodes)
            okm = code == 0 and k == 40
            print(f"part 3: {units} units with CCVERIFY{label} at Threads={units}, 40 positions, go nodes {4 * nodes}: {k}/40 bestmoves, "
                  f"exit code {code}, {'ok' if okm else 'FAILED'}")
            rc |= 0 if okm else 1
        okc = cleared(on3, gold[:10], depth - 1)
        print(f"part 4: the default, {len(gold[:10]) - 1} searches after another search and ucinewgame: {'same as fresh' if okc else 'DIFFERENT'}")
        rc |= 0 if okc else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
