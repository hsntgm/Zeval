#!/usr/bin/env python3
"""Move ordering score classes (the ORD_* constants and their checks in p1_data.asm, score_moves in p4_search.asm).

The readers of the ordering score find a class by its band: LMR_HIST and CH_PRUNE the quiet moves (ORD_QBAND), LMR_BADCAP and ORDSTAT the bad
captures (ORD_BADLIM), the staged picker the moves at or above ORD_KILL1.  The BANDVERIFY test build checks after every score_moves that each
score lies in the band of its class (exit 38).
Part 1: that build, also with CONTHIST 0, SEE_BADLAST 0, CAPHIST 0, SEE_ORD 0, STAGED 0, on many positions.  Part 2: it searches the tree of
the default.  Part 3: the assembler checks: a quiet band that grows past ORD_QBAND, bad captures above ORD_BADLIM and LMR_BADCAP without
SEE_BADLAST each stop the build with an error; the default assembles without a message.
usage:  python3 tests/t_ordband.py [--random 150] [--nodes 40000] [--seed 5] [--same 40] [--depth 9]
        python3 tests/t_ordband.py --selftest      (builds four broken variants; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as E
import t_qthist as Q
import t_ccorr as C

ROOT = V.ROOT
VARIANTS = [[], ["-DCONTHIST=0"], ["-DSEE_BADLAST=0"], ["-DCAPHIST=0"], ["-DSEE_ORD=0"], ["-DSTAGED=0"]]

def assemble(flags, patch=None):
    """the assembler's messages (empty: assembled without one)"""
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for f in V.SRC:
            s = open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read()
            if patch and f == patch[0]:
                s, k = re.subn(patch[1], patch[2], s)
                if k != 1:
                    raise SystemExit(f"patch did not apply: {patch[1]!r}")
            parts.append(s)
        cat = os.path.join(tmp, "c.asm")
        open(cat, "w", encoding="utf-8", errors="surrogateescape").write("".join(parts))
        p = subprocess.run(["nasm", "-f", "elf64", "-DUNIT=0", "-DNUNITS=1"] + flags + [cat, "-o", os.path.join(tmp, "c.o")],
                           capture_output=True, text=True)
        return (p.stderr + p.stdout).strip() or ("" if p.returncode == 0 else f"exit code {p.returncode}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

STATIC = [   # (name, flags, patch, text the error must contain)
    ("a quiet score larger than the band",       [], ("p1_data.asm", r"%define ORD_QMAX   \(4 \* HIST_LIM \+ ORD_CHK\)", "%define ORD_QMAX   (5 * HIST_LIM + ORD_CHK)"),
                                                  "band of LMR_HIST"),
    ("bad captures above ORD_BADLIM",            [], ("p1_data.asm", r"%define ORD_BAD    \(-0x40000\)", "%define ORD_BAD    (-0x30000)"),
                                                  "above ORD_BADLIM"),
    ("LMR_BADCAP without SEE_BADLAST",           ["-DLMR_BADCAP=1", "-DSEE_BADLAST=0"], None, "needs SEE_BADLAST 1"),
]

SELF = [   # (name, (file, regex, replacement)): broken scores that BANDVERIFY must catch
    ("a queen promotion off its score",          ("p4_search.asm", r"    mov dword \[r9\+rbx\*4\], ORD_QPROMO\n", "    mov dword [r9+rbx*4], ORD_QPROMO + 1\n")),
    ("a quiet score with a doubled history",     ("p4_search.asm", r"(    movsx eax, word \[histtab\+rax\*2\]\n%if CONTHIST\n    add eax, eax)",
                                                  r"\1\n    add eax, eax")),
    ("the killers swapped",                      ("p4_search.asm", r"    mov dword \[r9\+rbx\*4\], ORD_KILL2\n", "    mov dword [r9+rbx*4], ORD_KILL1\n")),
    ("good captures without their base",         ("p4_search.asm", r"    add esi, ORD_GOOD\n", "    add esi, ORD_KILL1\n")),
]

def selftest(seed):
    fens = Q.positions(120, seed + 3)
    tmp = tempfile.mkdtemp()
    ok = True
    try:
        e = os.path.join(tmp, "good")
        C.build(["-DBANDVERIFY"], e)
        done, bad, _ = V.search(e, fens, 30000)
        print(f"selftest (unbroken build passes on {done} positions): {'ok' if not bad else 'FAILED'}")
        ok &= not bad
        for name, patch in SELF:
            e = os.path.join(tmp, "broken")
            msg = assemble(["-DBANDVERIFY"], patch)
            if msg:
                print(f"selftest ({name}): the build does not assemble ({msg[:80]}), not a test of BANDVERIFY"); ok = False; continue
            C.build(["-DBANDVERIFY"], e, patch)
            done, bad, _ = V.search(e, fens, 30000)
            print(f"selftest ({name}): caught = {bool(bad)}")
            ok &= bool(bad)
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
    n = opt("--random", 150); nodes = opt("--nodes", 40000); seed = opt("--seed", 5); same = opt("--same", 40); depth = opt("--depth", 9)
    if "--selftest" in a:
        sys.exit(selftest(seed))
    tmp = tempfile.mkdtemp()
    rc = 0
    try:
        fens = Q.positions(n, seed)
        for k, flags in enumerate(VARIANTS):
            e = os.path.join(tmp, f"v{k}")
            C.build(["-DBANDVERIFY"] + flags, e)
            label = " ".join(flags) or "default"
            print(f"part 1: {len(fens)} positions, go nodes {nodes} (BANDVERIFY, {label})")
            done, bad, _ = V.search(e, fens, nodes)
            print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
            rc |= 1 if bad else 0
        dflt = os.path.join(tmp, "dflt")
        C.build([], dflt)
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + Q.NEAR
        A, B = E.go_depth(os.path.join(tmp, "v0"), gold, depth), E.go_depth(dflt, gold, depth)
        ok = len(A) == len(B) == len(gold) and A == B
        print(f"part 2: depth {depth}, {len(gold)} positions: the test build against the default nodes {sum(x[0] for x in A)} / "
              f"{sum(x[0] for x in B)}, {'identical' if ok else 'DIFFERENT'}")
        rc |= 0 if ok else 1
        msg = assemble([])
        print(f"part 3: the default assembles {'without a message' if not msg else 'WITH: ' + msg[:120]}")
        rc |= 1 if msg else 0
        for name, flags, patch, want in STATIC:
            msg = assemble(flags, patch)
            okc = want in msg and "error" in msg
            print(f"part 3: {name}: {'stopped by the check' if okc else 'NOT STOPPED (' + msg[:100] + ')'}")
            rc |= 0 if okc else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
