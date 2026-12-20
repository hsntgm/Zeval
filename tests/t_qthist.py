#!/usr/bin/env python3
"""QT_HIST check (the quiet history split by threats: histtab[side][from attacked][to attacked][from][to], see p1_data.asm).

The QTVERIFY test build rebuilds every attack set that qt_cur returns and compares it, and in unit 0 checks it square by square against
the mailbox (exit 32); it checks the history index of a move against the mailbox wherever the board holds the position the move is played
from (exit 34), and LMR_HIST and EVALDIFF_HIST must find the attack set of their node in the cache (exit 33).
Part 1: that build (also with EVALDIFF_HIST 1) on many positions.  Part 2: the test build searches the tree of QT_HIST=1, and QT_HIST=1
another tree than the default.  Part 3: a build of NUNITS units with QTVERIFY at Threads=NUNITS (the helper units check their own cache).
usage:  python3 tests/t_qthist.py [--random 300] [--nodes 60000] [--seed 5] [--same 40] [--depth 9] [--units 4]
        python3 tests/t_qthist.py --selftest      (builds seven broken variants; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as E

ROOT = V.ROOT
NEAR = [   # open lines, x-rays, pins, checks, promotions, en passant, castling
    "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 4 5", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
    "6k1/1P3ppp/8/8/8/8/1p3PPP/1R4K1 w - - 0 1", "4k3/8/8/8/8/8/4q3/4K3 w - - 0 1",
    "r2q1rk1/pp1b1ppp/2n1pn2/3p4/2PP4/2N1PN2/PP1B1PPP/R2Q1RK1 b - - 0 1", "7k/P7/8/8/8/8/p7/7K b - - 0 1",
]
VER = ["-DQT_HIST=1", "-DQTVERIFY"]

def build(flags, out, patch=None, units=1):
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for f in V.SRC:
            s = open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read()
            if patch and f == "p4_search.asm":
                s, k = re.subn(patch[0], patch[1], s, count=1)
                if k != 1:
                    raise SystemExit(f"selftest patch did not apply: {patch[0]!r}")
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

def positions(n, seed):
    return NEAR + E.positions(n, seed)

def smp(engine, fens, threads, nodes):
    """every position with Threads=threads and go nodes; returns (bestmoves, exit code)"""
    inp = f"uci\nsetoption name Threads value {threads}\nisready\n" + "".join(
        f"ucinewgame\nposition fen {f}\ngo nodes {nodes}\nisready\n" for f in fens) + "quit\n"
    p = subprocess.run([engine], input=inp, capture_output=True, text=True, timeout=1200)
    return p.stdout.count("bestmove"), p.returncode

SELF = [   # (name, flags, regex, replacement)
    ("pawn attacks shifted the wrong way",       VER, r"shl rax, 7 ( *; white)", r"shl rax, 9\1"),
    ("the king's attacks left out",               VER, r"    or rax, \[king_att\+rcx\*8\]\n", ""),
    ("queens left out of the rook lines",         VER, r"    or r11, \[bbp\+rcx\*8\]             ; rooks and queens", "    mov r11, [bbp+rcx*8]"),
    ("the cache key not compared",                VER, r"(cmp rax, \[qtk\+rcx\*8\]\n)    jne \.new\n", r"\1"),
    ("from / to classes swapped in QTIDX",       VER, r"bt %1, %2\n(    adc %5, %5[^\n]*\n)    bt %1, %3", r"bt %1, %3\n\1    bt %1, %2"),
    ("LMR_HIST takes the child's attack set",     VER, r"lea r10d, \[rax-1\]               ; this node's ply", "lea r10d, [rax]"),
    ("EVALDIFF_HIST takes the node's own set",    VER + ["-DEVALDIFF_HIST=1"], r"dec ecx( *; the parent's ply)", r"nop\1"),
]

def selftest(seed):
    fens = positions(120, seed + 3)
    tmp = tempfile.mkdtemp()
    ok = True
    try:
        e = os.path.join(tmp, "good")
        build(VER + ["-DEVALDIFF_HIST=1"], e)
        done, bad, _ = V.search(e, fens, 30000)
        print(f"selftest (unbroken build passes on {done} positions): {'ok' if not bad else 'FAILED'}")
        ok &= not bad
        for name, flags, rx, new in SELF:
            e = os.path.join(tmp, "broken")
            build(flags, e, (rx, new))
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
    n = opt("--random", 300); nodes = opt("--nodes", 60000); seed = opt("--seed", 5); same = opt("--same", 40); depth = opt("--depth", 9)
    units = opt("--units", 4)
    if "--selftest" in a:
        sys.exit(selftest(seed))
    tmp = tempfile.mkdtemp()
    rc = 0
    try:
        ver, vered, on, off, mu = (os.path.join(tmp, x) for x in ("ver", "vered", "on", "off", "mu"))
        build(VER, ver); build(VER + ["-DEVALDIFF_HIST=1"], vered); build(["-DQT_HIST=1"], on); build([], off)
        fens = positions(n, seed)
        for label, e in (("QTVERIFY", ver), ("QTVERIFY, EVALDIFF_HIST 1", vered)):
            print(f"part 1: {len(fens)} positions, go nodes {nodes} ({label})")
            done, bad, _ = V.search(e, fens, nodes)
            print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
            rc |= 1 if bad else 0
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + NEAR
        A, B, C = E.go_depth(ver, gold, depth), E.go_depth(on, gold, depth), E.go_depth(off, gold, depth)
        ok = len(A) == len(B) == len(C) == len(gold) and A == B
        print(f"part 2: depth {depth}, {len(gold)} positions: the test build against QT_HIST=1 nodes {sum(x[0] for x in A)} / "
              f"{sum(x[0] for x in B)}, {'identical' if ok else 'DIFFERENT'}; QT_HIST=1 against the default "
              f"{'differs' if B != C else 'SAME TREE'} ({sum(x[0] for x in C)} nodes)")
        rc |= 0 if ok and B != C else 1
        build(VER, mu, units=units)
        k, code = smp(mu, fens[:40], units, 4 * nodes)
        okm = code == 0 and k == 40
        print(f"part 3: {units} units with QTVERIFY at Threads={units}, 40 positions, go nodes {4 * nodes}: {k}/40 bestmoves, "
              f"exit code {code}, {'ok' if okm else 'FAILED'}")
        rc |= 0 if okm else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
