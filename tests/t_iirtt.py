#!/usr/bin/env python3
"""IIR_HIT / IIR_TTD check (which nodes internal iterative reduction acts at).

Part 1: IIR_TTD with IIR_TTDO 250 never acts (no entry is that much shallower), so the tree is the one of the default build.
Part 2: IIR_HIT 1, IIR_TTD 1 and both together (IIR_TTDO 0) act at other nodes: the three trees must differ from the default and from
each other, and every build must finish every search.
Part 3: the depth of the TT hit is read only with a bound.  An entry that TT_R50 rejects keeps its move but sets no bound and no depth;
the TTDPOISON build sets that depth slot to -1000 before every probe, so a read without a bound changes the tree.  Positions with a high
fifty-move counter and a mate in reach, IIR_TTD alone and IIR_HIT 1 + IIR_TTD 1 + IIR_D 3: each with TTDPOISON must search the tree of the plain build.
--selftest: removes the bound test of IIR_TTD (the depth slot is then read after a rejected entry); part 3 must fail.
usage:  python3 tests/t_iirtt.py [--same 60] [--depth 9] [--r50depth 16] | --selftest
Needs nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_evpre as E
import t_ppverify as V

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

R50 = ["8/8/8/4k3/8/8/8/KQ6 w - - 90 120", "8/8/8/4k3/8/8/8/KR6 w - - 80 120", "8/8/3k4/8/8/8/8/K1Q5 w - - 92 150",
       "6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 85 100", "8/8/8/8/3k4/8/2Q5/2K5 b - - 88 130", "8/5k2/8/8/8/8/8/2KR3R w - - 70 120",
       "k7/8/1K6/8/8/8/8/7R w - - 95 140", "4k3/8/8/8/8/8/8/R3K2R w - - 60 90"]
TTD = ["-DIIR_TTD=1"]
BOTH = ["-DIIR_HIT=1", "-DIIR_TTD=1", "-DIIR_D=3"]
GUARD = (r"%if IIR_HIT == 0\n    cmp dword \[rbp\+L_TTB\], 0[^\n]*\n    je \.noiir\n%endif\n", "")

def build(flags, out, patch=None):
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for f in V.SRC:
            s = open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read()
            if patch and f == "p4_search.asm":
                s, k = re.subn(patch[0], patch[1], s, count=1)
                if k != 1:
                    raise SystemExit("selftest patch did not apply")
            parts.append(s)
        cat = os.path.join(tmp, "c.asm")
        open(cat, "w", encoding="utf-8", errors="surrogateescape").write("".join(parts))
        subprocess.check_call(["nasm", "-f", "elf64", "-DUNIT=0", "-DNUNITS=1"] + flags + [cat, "-o", os.path.join(tmp, "c.o")])
        subprocess.check_call(["ld", os.path.join(tmp, "c.o"), "-o", out])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def part3(tmp, depth, patch=None):
    ok = True
    for name, flags in (("IIR_TTD", TTD), ("IIR_HIT + IIR_TTD + IIR_D 3", BOTH)):
        a, b = os.path.join(tmp, "p3a"), os.path.join(tmp, "p3b")
        build(flags, a, patch); build(flags + ["-DTTDPOISON"], b, patch)
        ra, rb = E.go_depth(a, R50, depth), E.go_depth(b, R50, depth)
        same = ra == rb and len(ra) == len(R50)
        ok &= same
        print(f"part 3: {name}, {len(R50)} positions, depth {depth}: TTDPOISON nodes {sum(x[0] for x in rb)} / plain "
              f"{sum(x[0] for x in ra)}, {'identical' if same else 'DIFFERENT'}")
    return ok

def main():
    a = sys.argv[1:]
    def opt(name, default):
        if name in a:
            i = a.index(name); v = type(default)(a[i + 1]); del a[i:i + 2]; return v
        return default
    same = opt("--same", 60); depth = opt("--depth", 9); r50depth = opt("--r50depth", 16)
    tmp = tempfile.mkdtemp()
    rc = 0
    try:
        if "--selftest" in a:
            caught = not part3(tmp, r50depth, GUARD)
            print("selftest: the bound test of IIR_TTD removed: " + ("caught" if caught else "NOT CAUGHT"))
            rc = 0 if caught else 1
        else:
            fens = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same]
            b = {}
            for name, flags in (("off", []), ("never", ["-DIIR_TTD=1", "-DIIR_TTDO=250"]), ("hit", ["-DIIR_HIT=1"]),
                                ("ttd", ["-DIIR_TTD=1"]), ("both", ["-DIIR_HIT=1", "-DIIR_TTD=1", "-DIIR_TTDO=0"])):
                b[name] = os.path.join(tmp, name); build(flags, b[name])
            r = {k: E.go_depth(v, fens, depth) for k, v in b.items()}
            n = {k: sum(x[0] for x in v) for k, v in r.items()}
            done = all(len(v) == len(fens) for v in r.values())
            ok1 = r["never"] == r["off"]
            t = ["off", "hit", "ttd", "both"]
            ok2 = all(r[x] != r[y] for i, x in enumerate(t) for y in t[i + 1:])
            print(f"part 1: depth {depth}, {len(fens)} positions, IIR_TTD with IIR_TTDO 250 against the default: nodes {n['never']} / {n['off']}, "
                  f"{'identical' if ok1 else 'DIFFERENT'}")
            print(f"part 2: nodes IIR_HIT {n['hit']}, IIR_TTD {n['ttd']}, both {n['both']}: "
                  f"{'all differ from the default and from each other' if ok2 else 'NOT ALL DIFFERENT'}; every search finished: {done}")
            ok3 = part3(tmp, r50depth)
            rc = 0 if ok1 and ok2 and done and ok3 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
