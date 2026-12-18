#!/usr/bin/env python3
"""CHKX check (which checking moves give the node in check its extra ply) and SE_NOSP.

CHKX 1 asks disc_chk (src/p2b_bb.asm) whether another piece than the moved one gives the check.  The CHKXVERIFY test build answers the same
question from the mailbox after every checking move and exits with code 28 on a difference.  INCHKVERIFY is on too: the in-check hint of the
child must still be right when the parent passes 2 (exit code 4 / 5), and PAIRVERIFY: undoing and repeating the move for its SEE keeps the
position (exit code 22).  Part 2 runs CHKX 2 (the default) with INCHKVERIFY and SE_NOSP 1 with SEVERIFY (exit codes
8 .. 11).  Part 3: CHKX 2 with CHKX_D -1 extends every check, so it must search the tree of CHKX 0.
usage:  python3 tests/t_chkx.py [--random 200] [--nodes 40000] [--seed 5]
        python3 tests/t_chkx.py --selftest      (builds disc_chk broken; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V
import t_evpre as P

VER = ["-DCHKX=1", "-DCHKXVERIFY", "-DINCHKVERIFY", "-DPAIRVERIFY"]
FIXED = [   # discovered and double checks, castling with check, en passant that opens a line, promotion with check
    "4k3/8/8/8/4N3/8/8/4RK2 w - - 0 1", "4k3/8/2N5/1B2N3/8/8/8/4RK2 w - - 0 1", "5k2/8/8/8/8/8/8/4K2R w K - 0 1",
    "3k4/8/8/8/8/8/8/R3K3 w Q - 0 1", "4k3/8/8/3pP3/8/8/8/4RK2 w - d6 0 1", "8/1P2k3/8/8/8/8/8/R3K3 w - - 0 1",
    "4k3/8/4B3/8/8/8/8/4RK2 w - - 0 1", "4rk2/8/8/8/4n3/8/8/4K3 b - - 0 1", "2r1k3/8/8/8/2b5/8/8/2K5 b - - 0 1",
]
BROKEN = [
    ("destination counted as another piece (diagonals)", r"btr rdx, r8(\s+PPLOOK btab)", r"nop\1"),
    ("destination counted as another piece (lines)", r"btr rdx, r8(\s+PPLOOK rtab)", r"nop\1"),
    ("diagonal test removed", r"(PPLOOK btab, rdi, r10\s+test rax, rdx\s+)jnz \.y", r"\1nop"),
    ("line test removed", r"(PPLOOK rtab, rdi, r10\s+test rax, rdx\s+)jnz \.y", r"\1nop"),
    ("wrong side", r"xor r9d, 8", r"nop"),
]


def build(flags, out, patch=None):
    """a single-unit build; patch = (regex, text) applied once after the label disc_chk"""
    tmp = tempfile.mkdtemp()
    try:
        src = ""
        for f in V.SRC:
            s = open(os.path.join(V.ROOT, "src", f), encoding="utf-8").read()
            if patch and f == "p2b_bb.asm":
                i = s.index("\ndisc_chk:")
                tail, k = re.subn(patch[0], patch[1], s[i:], count=1)
                if k != 1:
                    sys.exit(f"ERROR: selftest patch did not apply: {patch[0]}")
                s = s[:i] + tail
            src += s
        open(os.path.join(tmp, "c.asm"), "w", encoding="utf-8").write(src)
        subprocess.check_call(["nasm", "-f", "elf64", "-DUNIT=0", "-DNUNITS=1"] + flags + [os.path.join(tmp, "c.asm"), "-o", os.path.join(tmp, "c.o")])
        subprocess.check_call(["ld", os.path.join(tmp, "c.o"), "-o", out])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    a = sys.argv[1:]
    def opt(name, default):
        if name in a:
            i = a.index(name); v = int(a[i + 1]); del a[i:i + 2]; return v
        return default
    n, nodes, seed = opt("--random", 200), opt("--nodes", 40000), opt("--seed", 5)
    tmp = tempfile.mkdtemp()
    ok = True
    try:
        e = os.path.join(tmp, "e")
        fens = FIXED + P.positions(n, seed)
        build(VER, e)
        done, bad, _ = V.search(e, fens, nodes)
        print(f"disc_chk, in-check hint, position after the SEE: {done}/{len(fens)} searches, failures {len(bad)}")
        ok &= not bad and done == len(fens)
        if "--selftest" in a:
            for name, rx, new in BROKEN:
                build(VER, e, (rx, new))
                _, bad, _ = V.search(e, fens, nodes)
                print(f"selftest ({name}): caught = {bool(bad)}")
                ok &= bool(bad)
        else:
            build(["-DCHKX=2", "-DINCHKVERIFY", "-DPAIRVERIFY"], e)
            done, bad, _ = V.search(e, fens, nodes)
            print(f"CHKX 2, in-check hint: {done}/{len(fens)} searches, failures {len(bad)}")
            ok &= not bad and done == len(fens)
            build(["-DSE_NOSP=1", "-DSEVERIFY"], e)
            done, bad, _ = V.search(e, fens, nodes)
            print(f"SE_NOSP 1 with SEVERIFY: {done}/{len(fens)} searches, failures {len(bad)}")
            ok &= not bad and done == len(fens)
            gold = json.load(open(os.path.join(V.ROOT, "tests", "golden_depth8.json")))["fens"]
            f = os.path.join(tmp, "f")
            build(["-DCHKX=0"], e); build(["-DCHKX=2", "-DCHKX_D=-1"], f)
            A, B = P.go_depth(e, gold, 9), P.go_depth(f, gold, 9)
            same = A == B and len(A) == len(gold)
            print(f"CHKX 2 with CHKX_D -1 against CHKX 0, depth 9: {sum(x[0] for x in A)} / {sum(x[0] for x in B)} nodes, {'identical' if same else 'DIFFERENT'}")
            ok &= same
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
