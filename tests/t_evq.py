#!/usr/bin/env python3
"""QS_EVQ check (quiescence in check skips quiet evasions once one evasion avoids a decided loss).

EVQUIET (src/p4_search.asm) calls a move of a position in check quiet when it is no capture, no en passant and no queen promotion.  The
EVQVERIFY test build classifies every move that quiescence examines in check and compares with the generator: quiet must mean "not in the
list of gen mode 1 (captures, en passant, queen promotions)", and a capture outside that list must be an under-promotion; a difference
makes the engine exit with code 30.  Part 1 runs that build on many positions (a third of them in check at the root, and positions where a
check by a double pawn push or a pawn on the seventh rank is near).  Part 2 checks that the test build searches the tree of the default
(QS_EVQ 1; same node count and best move on --same positions at --depth).
usage:  python3 tests/t_evq.py [--random 300] [--nodes 100000] [--seed 5] [--same 40] [--depth 9]
        python3 tests/t_evq.py --selftest      (builds EVQUIET five ways broken; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as E

ROOT = V.ROOT
NEAR = [   # a check by a double push that en passant answers, promotions and capturing promotions in reach, checks on both sides
    "8/8/8/2k5/4p3/8/3P4/4K3 w - - 0 1", "4k3/3p4/8/4P3/2K5/8/8/8 b - - 0 1", "8/8/8/8/1k1p4/8/2P5/4K3 w - - 0 1",
    "r3k3/1P6/8/8/8/8/1p6/R3K3 w - - 0 1", "1r2k3/P7/8/8/8/8/p7/1R2K3 b - - 0 1", "2r1k3/1P6/8/8/8/8/6p1/4K2R w K - 0 1",
    "4k3/6P1/8/8/3q4/8/1p6/4K2Q w - - 0 1", "1n2k3/P1P5/8/8/8/8/p1p5/1N2K3 w - - 0 1", "4k3/8/8/3pP3/8/8/8/R3K3 w - d6 0 1",
]

def build(flags, out, patch=None):
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for f in V.SRC:
            s = open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read()
            if patch and f == "p4_search.asm":
                rx, new = patch
                i = s.index("%macro EVQUIET 1")
                j = s.index("%endmacro", i)
                body, k = re.subn(rx, new, s[i:j], count=1)
                if k != 1:
                    raise SystemExit(f"selftest patch did not apply: {rx!r}")
                s = s[:i] + body + s[j:]
            parts.append(s)
        cat = os.path.join(tmp, "c.asm")
        open(cat, "w", encoding="utf-8", errors="surrogateescape").write("".join(parts))
        subprocess.check_call(["nasm", "-f", "elf64", "-DUNIT=0", "-DNUNITS=1"] + flags + [cat, "-o", os.path.join(tmp, "c.o")])
        subprocess.check_call(["ld", os.path.join(tmp, "c.o"), "-o", out])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def positions(n, seed):
    return NEAR + E.positions(n, seed)

def selftest(seed):
    patches = [
        ("a capture called quiet",            r"jne %%n(\s+; a capture)",                  r"jne %1\1"),
        ("a piece move not called quiet",     r"jne %1(\s+; a piece other than a pawn)",   r"jne %%n\1"),
        ("en passant called quiet",           r"jnz %%n(\s+; a pawn that changes file)",   r"jnz %1\1"),
        ("a pawn push not called quiet",      r"jnz %1(\s+; a push that does not reach)",  r"jnz %%n\1"),
        ("a queen promotion called quiet",    r"cmp eax, 3 << 14",                         r"cmp eax, 4 << 14"),
    ]
    fens = positions(200, seed + 7)
    tmp = tempfile.mkdtemp()
    allok = True
    try:
        e = os.path.join(tmp, "good")
        build(["-DQS_EVQ=1", "-DEVQVERIFY"], e)
        done, bad, _ = V.search(e, fens, 60000)
        print(f"selftest (unbroken build passes on {done} positions): {'ok' if not bad else 'FAILED'}")
        allok = allok and not bad
        for name, rx, new in patches:
            e = os.path.join(tmp, "broken")
            build(["-DQS_EVQ=1", "-DEVQVERIFY"], e, (rx, new))
            done, bad, _ = V.search(e, fens, 60000)
            print(f"selftest ({name}): caught = {bool(bad)}")
            allok = allok and bool(bad)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("SELFTEST", "PASSED" if allok else "FAILED")
    return 0 if allok else 1

def main():
    a = sys.argv[1:]
    def opt(name, default):
        if name in a:
            i = a.index(name); v = type(default)(a[i + 1]); del a[i:i + 2]; return v
        return default
    n = opt("--random", 300); nodes = opt("--nodes", 100000); seed = opt("--seed", 5); same = opt("--same", 40); depth = opt("--depth", 9)
    if "--selftest" in a:
        sys.exit(selftest(seed))
    tmp = tempfile.mkdtemp()
    rc = 0
    try:
        ver, on = os.path.join(tmp, "ver"), os.path.join(tmp, "on")
        build(["-DQS_EVQ=1", "-DEVQVERIFY"], ver); build([], on)
        fens = positions(n, seed)
        print(f"part 1: {len(fens)} positions, go nodes {nodes} (EVQVERIFY)")
        done, bad, _ = V.search(ver, fens, nodes)
        print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
        rc |= 1 if bad else 0
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + NEAR
        A = E.go_depth(ver, gold, depth); B = E.go_depth(on, gold, depth)
        diff = [i for i, (x, y) in enumerate(zip(A, B)) if x != y]
        ok = len(A) == len(B) == len(gold) and not diff
        print(f"part 2: depth {depth}, {len(gold)} positions, EVQVERIFY against the default: nodes {sum(x[0] for x in A)} / {sum(x[0] for x in B)}, "
              f"{'identical' if ok else 'DIFFERENT at ' + str(diff[:5])}")
        rc |= 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
