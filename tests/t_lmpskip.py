#!/usr/bin/env python3
"""LMPSKIP check (the late quiet moves are dropped in one pass once the late move count is reached).

LMPSKIP changes the tree, so it cannot be checked against the default search node by node.  Three test builds check it instead, each on
many positions (the fixed and random positions of t_ppverify.py and the golden positions):
  1. -DLMPSKIP=1 -DLMPSKIPVERIFY -DMCNTVERIFY: the pass only predicts the moves it would drop and the node goes on one move at a time; when
     the node ends without a cutoff the moves the pruning dropped must be exactly the predicted ones (count, xor and sum of the moves, for
     "legal, no check" and for "illegal"), else exit code 26.
  2. -DLMPSKIP=1 -DSTAGEVERIFY -DMCNTVERIFY: the real pass.  Every move of the list is picked or dropped exactly once (exit 15 / 16), and
     at a node that ends without a cutoff the move count plus the legal moves skipped without counting equals the legal moves of the list,
     and the illegal ones skipped equal the rest (exit 27).
  3. -DMCNTVERIFY -DLMPSKIP=0: the same count check on the search without LMPSKIP.
--selftest builds the checked code broken in several ways; every broken build must be caught.
usage:  python3 tests/t_lmpskip.py [--random 300] [--nodes 100000] [--seed 5] [--golden 60]
        python3 tests/t_lmpskip.py --selftest
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V

ROOT = V.ROOT
VERIFY = ["-DLMPSKIP=1", "-DLMPSKIPVERIFY", "-DMCNTVERIFY"]
REAL = ["-DLMPSKIP=1", "-DSTAGEVERIFY", "-DMCNTVERIFY"]
COUNT = ["-DMCNTVERIFY", "-DLMPSKIP=0"]


def build(flags, out, patch=None):
    """patch: (source file, regex, replacement), applied once."""
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for f in V.SRC:
            s = open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read()
            if patch and f == patch[0]:
                s, k = re.subn(patch[1], patch[2], s, count=1, flags=re.S)
                if k != 1:
                    raise SystemExit(f"selftest patch did not apply: {patch[1]!r}")
            parts.append(s)
        cat = os.path.join(tmp, "c.asm")
        open(cat, "w", encoding="utf-8", errors="surrogateescape").write("".join(parts))
        subprocess.check_call(["nasm", "-f", "elf64", "-DUNIT=0", "-DNUNITS=1"] + flags + [cat, "-o", os.path.join(tmp, "c.o")])
        subprocess.check_call(["ld", os.path.join(tmp, "c.o"), "-o", out])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def positions(n, seed, golden):
    out = V.random_positions(n, seed)
    if golden:
        out += json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:golden]
    return out


# broken variants: (name, flags of the build that must catch it, (file, regex, replacement))
S = "p4_search.asm"
BROKEN = [
    ("prediction: a quiet move that gives check is dropped", VERIFY,
     (S, r"(test eax, eax\n\s+)jnz \.lmk(\s+; gives check)", r"\1jnz .lmd1\2")),
    ("prediction: an illegal move is counted", VERIFY,
     (S, r"(\.lmps:.*?)cmp eax, 1\n(\s+)je \.lmd1", r"\1cmp eax, 2\n\2jb .lmd1")),
    ("prediction: the pass starts at the current move", VERIFY,
     (S, r"(mov r8d, \[rbp\+L_IDX\]\s+; read index[^\n]*\n)", r"\1    dec r8d\n")),
    ("pass: it starts at the current move", REAL,
     (S, r"(mov r8d, \[rbp\+L_IDX\]\s+; read index[^\n]*\n)", r"\1    dec r8d\n")),
    ("prediction: the quiet test inverted", VERIFY,
     (S, r"jz \.lmk(\s+; not quiet: stays)", r"jnz .lmk\1")),
    ("pass: a legal dropped move is not counted", REAL,
     (S, r"inc dword \[rbp\+L_MCNT\](\s+; legal, no check: counted and dropped)", r"nop\1")),
    ("pass: an illegal dropped move is counted", REAL,
     (S, r"jmp \.lmd(\s+; illegal: dropped, not counted)", r"inc dword [rbp+L_MCNT]\n    jmp .lmd\1")),
    ("pass: a dropped move stays in the list", REAL,
     (S, r"(inc dword \[rbp\+L_NLOG\]\n%endif\n\s+)jmp \.lmn", r"\1jmp .lmk")),
    ("pass: a kept move is overwritten", REAL,
     (S, r"(mov \[rbp\+r9\*4\+L_SCORES\], eax\n)\s+inc r9d\n", r"\1")),
    ("pass: the list length is not updated", REAL,
     (S, r"\.lme:\n\s+mov \[rbp\+L_N\], r9d\n", r".lme:\n")),
]


def run(name, flags, fens, nodes, patch=None):
    tmp = tempfile.mkdtemp()
    try:
        e = os.path.join(tmp, "zeval")
        build(flags, e, patch)
        done, bad, _ = V.search(e, fens, nodes)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return done, bad


def selftest(seed):
    fens = positions(120, seed + 7, 20)
    ok = True
    for name, flags in (("prediction build", VERIFY), ("pass build", REAL), ("count build", COUNT)):
        done, bad = run(name, flags, fens, 60000)
        print(f"selftest (unbroken {name} passes on {done} positions): {'ok' if not bad else 'FAILED'}")
        ok = ok and not bad
    for name, flags, patch in BROKEN:
        done, bad = run(name, flags, fens, 60000, patch)
        print(f"selftest ({name}): caught = {bool(bad)}")
        ok = ok and bool(bad)
    print("SELFTEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


def main():
    a = sys.argv[1:]
    def opt(name, default):
        if name in a:
            i = a.index(name); v = type(default)(a[i + 1]); del a[i:i + 2]; return v
        return default
    n = opt("--random", 300); nodes = opt("--nodes", 100000); seed = opt("--seed", 5); golden = opt("--golden", 60)
    if "--selftest" in a:
        sys.exit(selftest(seed))
    fens = positions(n, seed, golden)
    rc = 0
    for part, (name, flags) in enumerate((("LMPSKIPVERIFY + MCNTVERIFY: predicted drops = drops one by one", VERIFY),
                                          ("LMPSKIP + STAGEVERIFY + MCNTVERIFY: the real pass", REAL),
                                          ("MCNTVERIFY: the count check without LMPSKIP", COUNT)), 1):
        done, bad = run(name, flags, fens, nodes)
        print(f"part {part}: {name}: {done}/{len(fens)} positions, go nodes {nodes}, failures {len(bad)}")
        rc |= 1 if bad else 0
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)


if __name__ == "__main__":
    main()
