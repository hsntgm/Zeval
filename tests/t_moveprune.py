#!/usr/bin/env python3
"""PR_PV, CHP_LD and SEE_CL (move loop pruning, off by default): the test before the make decides like the one after it.

A quiet move is judged twice: from the board before the make (PREPRUNE) and, when pp_ok cannot decide, after it.  With each switch alone
and with all of them (the flags of candidate X56_PRWIDE) the search must have the same node count at every position
  - with -DLMPSKIP=0: as it is, with -DPREPRUNE=0 (only the test after the make), with -DSEE_PQD=0 and in the test build -DPPVERIFY;
  - with LMPSKIP: as it is and in the test builds LMPSKIPVERIFY + MCNTVERIFY and STAGEVERIFY + MCNTVERIFY,
    which end with their own exit codes when a move is lost, pruned twice or not counted;
and another node count than the default search (the switch acts).
--selftest builds the code broken in several ways; every broken build must be caught.
usage:  python3 tests/t_moveprune.py [--n 40] [--depth 9]
        python3 tests/t_moveprune.py --selftest
Needs nasm, ld (Linux).  Exit code 0 pass, 1 failure."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_lmpskip as L

ROOT = L.ROOT
ALL = ["-DPR_PV=1", "-DCHP_LD=4", "-DPR_MAXD=12", "-DSEE_CL=93"]
SETS = [["-DPR_PV=1"], ["-DCHP_LD=4"], ["-DSEE_CL=93"], ALL]
SAME = [["-DPREPRUNE=0"], ["-DSEE_PQD=0"], ["-DPPVERIFY"]]
S = "p4_search.asm"
BROKEN = [
    ("before the make the piece is read from the wrong square", (S, r"mov edx, eax\n    and edx, 127\n%endif", "mov edx, eax\n    shr edx, 7\n    and edx, 127\n%endif")),
    ("the move number before the make is too high", (S, r"inc r9d\n%endif\n    LMRD r9d", "add r9d, 12\n%endif\n    LMRD r9d")),
    ("before the make PV nodes are left out", (S, r"NOPRUNE \.nopp", "cmp dword [rbp+L_PV], 1\n    jne .nopp")),
]


def nodes(flags, fens, depth, patch=None):
    """node count of every position, or an error text"""
    tmp = tempfile.mkdtemp()
    try:
        e = os.path.join(tmp, "zeval")
        L.build(flags, e, patch)
        p = subprocess.Popen([e], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        p.stdin.write("uci\n"); out = []
        for f in fens:
            try:
                p.stdin.write(f"ucinewgame\nposition fen {f}\ngo depth {depth}\n"); p.stdin.flush()
            except BrokenPipeError:
                return f"exit code {p.wait()}"
            n = None
            for l in p.stdout:
                m = re.search(r"\bnodes (\d+)", l)
                if m: n = int(m[1])
                if l.startswith("bestmove"): break
            else:
                return f"exit code {p.wait()}"
            out.append(n)
        p.stdin.write("quit\n"); p.stdin.flush()
        c = p.wait()
        return out if c == 0 else f"exit code {c}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check(sets, fens, depth, patch=None, quiet=False):
    base = nodes([], fens, depth)
    ok = True
    for F in sets:
        a = nodes(F + ["-DLMPSKIP=0"], fens, depth, patch)
        b = nodes(F, fens, depth, patch)
        res = [("acts", isinstance(b, list) and b != base)]
        res += [(" ".join(x), isinstance(a, list) and nodes(F + ["-DLMPSKIP=0"] + x, fens, depth, patch) == a) for x in (SAME if F is ALL else SAME[:1])]
        res += [("LMPSKIPVERIFY", isinstance(nodes(F + L.VERIFY, fens, depth, patch), list)), ("STAGEVERIFY", nodes(F + L.REAL, fens, depth, patch) == b)]
        bad = [n for n, r in res if not r]
        if not quiet:
            print(f"{' '.join(F)}: {sum(b) if isinstance(b, list) else b} nodes, {'ok' if not bad else 'FAILED: ' + ', '.join(bad)}")
        ok = ok and not bad
    return ok


def main():
    a = sys.argv[1:]
    opt = lambda k, d: int(a[a.index(k) + 1]) if k in a else d
    fens = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"]
    n = opt("--n", 40); fens = fens[::max(1, len(fens) // n)][:n]
    if "--selftest" in a:
        ok = check([ALL], fens, 9, quiet=True); print("selftest (unbroken):", "ok" if ok else "FAILED")
        for name, patch in BROKEN:
            c = not check([ALL], fens, 9, patch, quiet=True); print(f"selftest ({name}): caught = {c}"); ok = ok and c
        print("SELFTEST", "PASSED" if ok else "FAILED"); return 0 if ok else 1
    ok = check(SETS, fens, opt("--depth", 9))
    print("PASSED" if ok else "FAILED"); return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
