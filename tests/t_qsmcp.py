#!/usr/bin/env python3
"""QS_MCP check (quiescence not in check searches a move picked after the first QS_MCN only when it is a promotion, a recapture or a check).

The MCPVERIFY test build checks every decision of the rule after the make: the promotion against the move code and the piece on the
destination, the recapture against the move code, the check against the mailbox (attacked_88); a difference makes the engine exit with
code 31.  After a null move there is nothing to recapture: that is checked against chp.  With INCHKVERIFY the in-check hint that a searched
late move passes to the child is checked too (exit 4 / 5).  Part 1 runs that build on many positions, also with CYCLE 0.  Part 2: the test
build searches the tree of the default (QS_MCP 1).  Part 3: with QS_MCN 250 the rule never fires and the tree is the one of a QS_MCP=0
build (the hint changes nothing).
usage:  python3 tests/t_qsmcp.py [--random 300] [--nodes 100000] [--seed 5] [--same 40] [--depth 9]
        python3 tests/t_qsmcp.py --selftest      (builds the rule six ways broken; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as E

ROOT = V.ROOT
NEAR = [   # many captures; promotions that capture; recaptures; captures that give check
    "r1b1k2r/1P3ppp/2n2n2/2b1p3/2B1P3/2N2N2/1p3PPP/R1B1K2R w KQkq - 0 1", "1r1q1rk1/P4ppp/2n1bn2/3pp3/3PP3/2N1BN2/p4PPP/1R1Q1RK1 b - - 0 1",
    "r2q1rk1/pp1b1ppp/2n1pn2/3p4/2PP4/2N1PN2/PP1B1PPP/R2Q1RK1 w - - 0 1", "2kr3r/ppp2ppp/2n1bn2/2b1p1B1/4P3/2NB1N2/PPP2PPP/2KR3R w - - 0 1",
    "r3k2r/p1pp1pb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", "rnb1kbnr/pp1p1ppp/8/q1p1p3/3PP3/2N5/PPP2PPP/R1BQKBNR w KQkq - 0 1",
    "6k1/1P3ppp/8/8/8/8/1p3PPP/1R4K1 w - - 0 1", "3r2k1/2P2ppp/8/8/8/8/2p2PPP/3R2K1 b - - 0 1",
]

def build(flags, out, patch=None):
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for f in V.SRC:
            s = open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read()
            if patch and len(patch) == 3 and f == patch[2]:      # (regex, replacement, file): anywhere in that file
                s, k = re.subn(patch[0], patch[1], s)
                if k != 1:
                    raise SystemExit(f"selftest patch did not apply: {patch[0]!r}")
            elif patch and len(patch) == 2 and f == "p4_search.asm":
                rx, new = patch
                i = s.index("%if QS_MCP\n    mov edx, -1")
                j = s.index(".mck:", i)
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

VER = ["-DQS_MCP=1", "-DMCPVERIFY", "-DINCHKVERIFY"]

def selftest(seed):
    patches = [
        ("a promotion to the eighth rank not exempt", r"jae \.mcp1",                      "jae .mc1"),
        ("a promotion to the first rank not exempt",  r"jz \.mcp1",                       "jz .mc1"),
        ("a recapture not exempt",                    r"je \.mcp2",                       "je .mc2"),
        ("a check not exempt",                        r"test eax, eax\n(\s+)jnz \.mcp3",  r"test eax, 0\n\1jnz .mcp3"),
        ("the move itself taken as the one before",   r"\[r8-32\+16\]",                   "[r8+16]"),
    ]
    fens = positions(200, seed + 7)
    tmp = tempfile.mkdtemp()
    allok = True
    try:
        e = os.path.join(tmp, "good")
        build(VER, e)
        done, bad, _ = V.search(e, fens, 60000)
        print(f"selftest (unbroken build passes on {done} positions): {'ok' if not bad else 'FAILED'}")
        allok = allok and not bad
        for name, rx, new in patches:
            e = os.path.join(tmp, "broken")
            build(VER, e, (rx, new))
            done, bad, _ = V.search(e, fens, 60000)
            print(f"selftest ({name}): caught = {bool(bad)}")
            allok = allok and bool(bad)
        e = os.path.join(tmp, "null")
        build(VER + ["-DCYCLE=0"], e, (r"%if CYCLE \|\| QS_MCP \|\| REP_NULL\n", "%if CYCLE || REP_NULL\n", "p2_core.asm"))
        done, bad, _ = V.search(e, fens, 60000)
        print(f"selftest (CYCLE 0, an old move left in the record of a null move): caught = {bool(bad)}")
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
        ver, on, off, never = (os.path.join(tmp, x) for x in ("ver", "on", "off", "never"))
        build(VER, ver); build([], on); build(["-DQS_MCP=0"], off); build(["-DQS_MCP=1", "-DQS_MCN=250"], never)
        fens = positions(n, seed)
        nocyc = os.path.join(tmp, "nocyc"); build(VER + ["-DCYCLE=0"], nocyc)
        for label, e in (("", ver), (", CYCLE 0", nocyc)):
            print(f"part 1: {len(fens)} positions, go nodes {nodes} (MCPVERIFY, INCHKVERIFY{label})")
            done, bad, _ = V.search(e, fens, nodes)
            print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
            rc |= 1 if bad else 0
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + NEAR
        for label, x, y in (("part 2: the test build against the default", ver, on), ("part 3: QS_MCP=1 with QS_MCN 250 against QS_MCP=0", never, off)):
            A = E.go_depth(x, gold, depth); B = E.go_depth(y, gold, depth)
            diff = [i for i, (p, q) in enumerate(zip(A, B)) if p != q]
            ok = len(A) == len(B) == len(gold) and not diff
            print(f"{label}: depth {depth}, {len(gold)} positions, nodes {sum(p[0] for p in A)} / {sum(q[0] for q in B)}, "
                  f"{'identical' if ok else 'DIFFERENT at ' + str(diff[:5])}")
            rc |= 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
