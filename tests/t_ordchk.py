#!/usr/bin/env python3
"""ORD_CHK check (ordering bonus of a quiet move that gives direct check, see p1_data.asm).

The QCVERIFY test build checks every check-square answer of score_moves in unit 0 against the mailbox: the moved piece, standing on its
destination with the origin empty, attacks the enemy king (pawn and knight offsets, rays for the sliders), and no square counts when the side
to move is in check (exit 42).
Part 1: that build together with BANDVERIFY (the ordering scores stay in their bands with the larger ORD_QMAX), with ORD_CHK 8000, 32000,
ORD_CHKSEE 0, QT_HIST 0 and PAWN_HIST 1, on many positions.  Part 2: the test build searches the tree of ORD_CHK 8000; ORD_CHK 8000,
ORD_CHK 8000 with ORD_CHKSEE 0 and the default search three different trees.  Part 3: a build of NUNITS units with QCVERIFY at
Threads=NUNITS (the helpers search with the bonus, unit 0 checks).
usage:  python3 tests/t_ordchk.py [--random 200] [--nodes 50000] [--seed 5] [--same 40] [--depth 9] [--units 4]
        python3 tests/t_ordchk.py --selftest      (builds six broken variants; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as E
import t_qthist as Q
import t_ccorr as C

ROOT = V.ROOT
ON = ["-DORD_CHK=8000"]
VER = ON + ["-DQCVERIFY", "-DBANDVERIFY"]

SELF = [   # (name, flags, (file, regex, replacement[, n]))
    ("the pawn squares of the other side",        VER, ("p4_search.asm", r"(    shl esi, 6                      ; patt_to\[side to move\])",
                                                         r"    xor esi, 8\n\1")),
    ("the bishop squares stored for the king",    VER, ("p4_search.asm", r"    mov \[qcsq\+24\], r8", "    mov [qcsq+48], r8")),
    ("the occupancy of one colour",               VER, ("p4_search.asm", r"    or r10, \[bbc\+8\]                 ; occupancy of both colours\n",
                                                         "")),
    ("the origin taken for the destination",      VER, ("p4_search.asm", r"    mov eax, edx\n    and eax, 7\n    add eax, edx\n"
                                                         r"    shr eax, 1                      ; to, 0..63",
                                                         "    mov eax, ecx\n    and eax, 7\n    add eax, ecx\n    shr eax, 1")),
    ("the check squares kept from another node",  VER, ("p4_search.asm", r"    mov dword \[qcsm\], 0             ; and the check squares\n", "")),
    ("check squares while in check",              VER, ("p4_search.asm", r"(qc_cur:\n(?:.*\n){20})    jc \.chk\n", r"\1")),
]

def selftest(seed):
    fens = Q.positions(120, seed + 3)
    tmp = tempfile.mkdtemp()
    ok = True
    try:
        e = os.path.join(tmp, "good")
        C.build(VER, e)
        done, bad, _ = V.search(e, fens, 30000)
        print(f"selftest (unbroken build passes on {done} positions): {'ok' if not bad else 'FAILED'}")
        ok &= not bad
        for name, flags, patch in SELF:
            e = os.path.join(tmp, "broken")
            C.build(flags, e, patch)
            done, bad, _ = V.search(e, fens, 30000)
            caught = bool(bad)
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
        for label, flags in (("", []), (", ORD_CHK 32000", ["-DORD_CHK=32000"]), (", ORD_CHKSEE 0", ["-DORD_CHKSEE=0"]),
                             (", QT_HIST 0", ["-DQT_HIST=0"]), (", PAWN_HIST 1", ["-DPAWN_HIST=1"])):
            e = os.path.join(tmp, "v")
            C.build(VER + flags, e)
            print(f"part 1: {len(fens)} positions, go nodes {nodes} (QCVERIFY, BANDVERIFY{label})")
            done, bad, _ = V.search(e, fens, nodes)
            print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
            rc |= 1 if bad else 0
        ver, on, nosee, dflt, mu = (os.path.join(tmp, x) for x in ("ver", "on", "nosee", "dflt", "mu"))
        C.build(ON + ["-DQCVERIFY"], ver); C.build(ON, on); C.build(ON + ["-DORD_CHKSEE=0"], nosee); C.build([], dflt)
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + Q.NEAR
        A, B, D, F = (E.go_depth(x, gold, depth) for x in (ver, on, nosee, dflt))
        ok = len(A) == len(B) == len(D) == len(F) == len(gold) and A == B and B != D and B != F and D != F
        print(f"part 2: depth {depth}, {len(gold)} positions: the test build against ORD_CHK 8000 nodes {sum(x[0] for x in A)} / "
              f"{sum(x[0] for x in B)}, {'identical' if A == B else 'DIFFERENT'}; ORD_CHKSEE 0 {sum(x[0] for x in D)}, default "
              f"{sum(x[0] for x in F)}: {'three trees' if ok else 'NOT three different trees'}")
        rc |= 0 if ok else 1
        C.build(VER, mu, units=units)
        k, code = Q.smp(mu, fens[:40], units, 4 * nodes)
        okm = code == 0 and k == 40
        print(f"part 3: {units} units with QCVERIFY at Threads={units}, 40 positions, go nodes {4 * nodes}: {k}/40 bestmoves, "
              f"exit code {code}, {'ok' if okm else 'FAILED'}")
        rc |= 0 if okm else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
