#!/usr/bin/env python3
"""PAWN_HIST check (quiet history by pawn structure: phtab[bucket][piece][to], see p1_data.asm).

The PHVERIFY test build rebuilds every bucket that ph_cur returns from pawn bitboards made from the mailbox (exit 39), checks that score_moves
reads the bucket of its own position (exit 41), and after every clear of the tables that the pawn history of every unit is 0, also of a unit
that chdirty does not mark (exit 40).
Part 1: that build together with BANDVERIFY (the ordering scores stay in their bands with the larger ORD_QMAX), also with PH_BITS 6 and 12,
QT_HIST 0 and CORR_CC 3, on many positions.  Part 2: the test build searches the tree of PAWN_HIST 1; PAWN_HIST 1, PAWN_HIST 1 with PH_BITS 11
and the default search three different trees.  Part 3: builds of NUNITS units with PHVERIFY at Threads=NUNITS, also with CH_SHARED 1.  Part 4:
ucinewgame clears phtab: a search after another search and ucinewgame equals the same search in a fresh engine.
usage:  python3 tests/t_pawnhist.py [--random 200] [--nodes 50000] [--seed 5] [--same 40] [--depth 9] [--units 4]
        python3 tests/t_pawnhist.py --selftest      (builds six broken variants; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as E
import t_qthist as Q
import t_ccorr as C

ROOT = V.ROOT
VER = ["-DPAWN_HIST=1", "-DPHVERIFY", "-DBANDVERIFY"]

SELF = [   # (name, flags, (file, regex, replacement[, n])); a flag list with -DCH_SHARED=1 runs 4 units at Threads=4
    ("white and black pawns swapped",              VER, ("p4_search.asm", r"mov rax, \[bbp\+72\]               ; black pawns",
                                                          "mov rax, [bbp+8]")),
    ("one bit too many of the hash",               VER, ("p4_search.asm", r"(ph_cur:\n(?:.*\n){7})    shr rax, 64-PH_BITS",
                                                          r"\1    shr rax, 63-PH_BITS")),
    ("a wrong bucket stride",                      VER, ("p4_search.asm", r"(ph_cur:\n(?:.*\n){8})    imul eax, eax, 1536", r"\1    imul eax, eax, 1534")),
    ("the bucket kept from another node",          VER, ("p4_search.asm", r"    mov dword \[phsm\], 0             ; the pawn history bucket too\n", "")),
    ("phtab not cleared by ucinewgame",            ["-DPAWN_HIST=1"], ("p5_main.asm", r"(    lea rdi, \[rax \+ \(phtab - tlb_0\)\]\n    mov ecx, )"
                                                          r"\(\(1 << PH_BITS\) \* 768 \* 2\) / 8", r"\g<1>1")),
    ("a CH_SHARED helper not marked for the clear", VER + ["-DCH_SHARED=1"], ("p7_units.asm", r"\(CH_SHARED == 0 \|\| CORR_CC \|\| PAWN_HIST\)",
                                                          "(CH_SHARED == 0 || CORR_CC)", 2)),
]

def selftest(seed):
    fens = Q.positions(120, seed + 3)
    gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:8]
    tmp = tempfile.mkdtemp()
    ok = True
    try:
        e = os.path.join(tmp, "good")
        C.build(VER, e)
        done, bad, _ = V.search(e, fens, 30000)
        okc = C.cleared(e, gold, 8)
        C.build(VER + ["-DCH_SHARED=1"], e + "s", units=4)
        k, code = Q.smp(e + "s", fens[:20], 4, 60000); oks = code == 0 and k == 20
        print(f"selftest (unbroken build passes on {done} positions, clear test {'ok' if okc else 'FAILED'}, 4 units with CH_SHARED "
              f"{'ok' if oks else 'FAILED'}): {'ok' if not bad and okc and oks else 'FAILED'}")
        ok &= not bad and okc and oks
        for name, flags, patch in SELF:
            e = os.path.join(tmp, "broken")
            if "-DCH_SHARED=1" in flags:
                C.build(flags, e, patch, units=4)
                k, code = Q.smp(e, fens[:20], 4, 60000); caught = code != 0 or k != 20
            elif "-DPHVERIFY" in flags:
                C.build(flags, e, patch)
                done, bad, _ = V.search(e, fens, 30000); caught = bool(bad)
            else:
                C.build(flags, e, patch)
                caught = not C.cleared(e, gold, 8)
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
    n = opt("--random", 200); nodes = opt("--nodes", 50000); seed = opt("--seed", 5); same = opt("--same", 40); depth = opt("--depth", 9)
    units = opt("--units", 4)
    if "--selftest" in a:
        sys.exit(selftest(seed))
    tmp = tempfile.mkdtemp()
    rc = 0
    try:
        fens = Q.positions(n, seed)
        for label, flags in (("", []), (", PH_BITS 6", ["-DPH_BITS=6"]), (", PH_BITS 12", ["-DPH_BITS=12"]), (", QT_HIST 0", ["-DQT_HIST=0"]),
                             (", CORR_CC 3", ["-DCORR_CC=3"])):
            e = os.path.join(tmp, "v")
            C.build(VER + flags, e)
            print(f"part 1: {len(fens)} positions, go nodes {nodes} (PHVERIFY, BANDVERIFY{label})")
            done, bad, _ = V.search(e, fens, nodes)
            print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
            rc |= 1 if bad else 0
        ver, on, on11, dflt, mu, mus = (os.path.join(tmp, x) for x in ("ver", "on", "on11", "dflt", "mu", "mus"))
        C.build(VER, ver); C.build(["-DPAWN_HIST=1"], on); C.build(["-DPAWN_HIST=1", "-DPH_BITS=11"], on11); C.build([], dflt)
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + Q.NEAR
        A, B, D, F = (E.go_depth(x, gold, depth) for x in (ver, on, on11, dflt))
        ok = len(A) == len(B) == len(D) == len(F) == len(gold) and A == B and B != D and B != F and D != F
        print(f"part 2: depth {depth}, {len(gold)} positions: the test build against PAWN_HIST 1 nodes {sum(x[0] for x in A)} / "
              f"{sum(x[0] for x in B)}, {'identical' if A == B else 'DIFFERENT'}; PH_BITS 11 {sum(x[0] for x in D)}, default "
              f"{sum(x[0] for x in F)}: {'three trees' if ok else 'NOT three different trees'}")
        rc |= 0 if ok else 1
        C.build(VER, mu, units=units); C.build(VER + ["-DCH_SHARED=1"], mus, units=units)
        for label, e in (("", mu), (", CH_SHARED 1", mus)):
            k, code = Q.smp(e, fens[:40], units, 4 * nodes)
            okm = code == 0 and k == 40
            print(f"part 3: {units} units with PHVERIFY{label} at Threads={units}, 40 positions, go nodes {4 * nodes}: {k}/40 bestmoves, "
                  f"exit code {code}, {'ok' if okm else 'FAILED'}")
            rc |= 0 if okm else 1
        okc = C.cleared(on, gold[:10], depth - 1)
        print(f"part 4: PAWN_HIST 1, {len(gold[:10]) - 1} searches after another search and ucinewgame: {'same as fresh' if okc else 'DIFFERENT'}")
        rc |= 0 if okc else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
