#!/usr/bin/env python3
"""CAPT_HIST check (capture history split by the threat on the destination, see p1_data.asm).

The CTVERIFY test build checks the threat bit of every index that cap_index returns in unit 0 (ordering, SEE limit, CAP_LMR, updates) against
the mailbox: the square of the index is attacked by the side not to move (exit 43).
Part 1: that build together with QTVERIFY (the attack set itself) and BANDVERIFY, also with CAPHIST 1, CAP_LMR 1, STAGED 0 and ORD_CHK 8000, on
many positions.  Part 2: the test build searches the tree of CAPT_HIST 1, which is not the tree of the default.  Part 3: a build of NUNITS units
with CTVERIFY at Threads=NUNITS.  Part 4: ucinewgame clears the table: a search after another search and ucinewgame equals the same search in a
fresh engine.
usage:  python3 tests/t_capthist.py [--random 200] [--nodes 50000] [--seed 5] [--same 40] [--depth 9] [--units 4]
        python3 tests/t_capthist.py --selftest      (builds six broken variants; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as E
import t_qthist as Q
import t_ccorr as C

ROOT = V.ROOT
ON = ["-DCAPT_HIST=1"]
VER = ON + ["-DCTVERIFY", "-DQTVERIFY", "-DBANDVERIFY"]

P4 = "p4_search.asm"
FETCH = r"    call qt_cur                     ; \(keeps every other register\)\n    mov \[qtcur\], rax\n"
SELF = [   # (name, flags, (file, regex, replacement[, n]))
    ("the threat bit lost",                       VER, (P4, r"    and eax, 8                      ; bit 3", "    and eax, 0                      ; bit 3")),
    ("the threat bit inverted",                   VER, (P4, r"(    bt rdi, rax\n)(    sbb eax, eax\n    and eax, 8)", r"\1    cmc\n\2")),
    ("the 0x88 square taken for 0..63",           VER, (P4, r"    movzx eax, byte \[sq64\+rcx\]\n    mov rdi, \[qtcur\]", "    mov eax, ecx\n    mov rdi, [qtcur]")),
    ("the set kept from another node (scoring)",  VER, (P4, r"    mov dword \[qtsm\], 0             ; the attack set is fetched.*\n", "")),
    ("the set not fetched for the captures",      VER, (P4, r"    jne \.cts\n", "    jmp .cts\n")),
    ("the set not fetched for an update",         VER, (P4, r"(cap_update:\n%if CAPT_HIST\n)" + FETCH, r"\1")),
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
        for label, flags in (("", []), (", CAPHIST 1", ["-DCAPHIST=1"]), (", CAP_LMR 1", ["-DCAP_LMR=1"]), (", STAGED 0", ["-DSTAGED=0"]),
                             (", ORD_CHK 8000", ["-DORD_CHK=8000"])):
            e = os.path.join(tmp, "v")
            C.build(VER + flags, e)
            print(f"part 1: {len(fens)} positions, go nodes {nodes} (CTVERIFY, QTVERIFY, BANDVERIFY{label})")
            done, bad, _ = V.search(e, fens, nodes)
            print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
            rc |= 1 if bad else 0
        ver, on, dflt, mu = (os.path.join(tmp, x) for x in ("ver", "on", "dflt", "mu"))
        C.build(VER, ver); C.build(ON, on); C.build([], dflt)
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + Q.NEAR
        A, B, F = (E.go_depth(x, gold, depth) for x in (ver, on, dflt))
        ok = len(A) == len(B) == len(F) == len(gold) and A == B and B != F
        print(f"part 2: depth {depth}, {len(gold)} positions: the test build against CAPT_HIST 1 nodes {sum(x[0] for x in A)} / "
              f"{sum(x[0] for x in B)}, {'identical' if A == B else 'DIFFERENT'}; default {sum(x[0] for x in F)}: "
              f"{'another tree' if B != F else 'THE SAME TREE'}")
        rc |= 0 if ok else 1
        C.build(VER, mu, units=units)
        k, code = Q.smp(mu, fens[:40], units, 4 * nodes)
        okm = code == 0 and k == 40
        print(f"part 3: {units} units with CTVERIFY at Threads={units}, 40 positions, go nodes {4 * nodes}: {k}/40 bestmoves, "
              f"exit code {code}, {'ok' if okm else 'FAILED'}")
        rc |= 0 if okm else 1
        okc = C.cleared(on, gold[:10], depth - 1)
        print(f"part 4: CAPT_HIST 1, {len(gold[:10]) - 1} searches after another search and ucinewgame: {'same as fresh' if okc else 'DIFFERENT'}")
        rc |= 0 if okc else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
