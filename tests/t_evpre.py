#!/usr/bin/env python3
"""ev_ok check (EVPRE: moves of a node in check that leave the own king attacked are dropped without make and unmake).

ev_ok (src/p2b_bb.asm) answers "does this move leave the own king attacked?" from the bitboards.  The EVPREVERIFY test build asks it for
every move of every node in check (search and quiescence), makes the move anyway and compares: an answer that the make does not confirm (ev_ok
says legal and the make says illegal, or the other way round; en passant and castling are not decided) makes the engine exit with code 25.  Part 1 runs that build on many positions, a third of them in check at the root.  Part 2 checks that
EVPRE changes nothing but the speed: the same node count and best move as EVPRE=0 on --same positions at --depth (the tree must be the
same; a different count is a failure).
usage:  python3 tests/t_evpre.py [--random 300] [--nodes 100000] [--seed 5] [--same 40] [--depth 9]
        python3 tests/t_evpre.py --selftest      (builds ev_ok seven ways broken; every broken build must be caught)
Needs python-chess, nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import os, random, re, shutil, subprocess, sys, tempfile
import chess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V

ROOT = V.ROOT
CHECKS = [   # evasions: single and double check, pinned blockers, en passant evasion, king next to the enemy king, promotion capture of the checker
    "4k3/8/8/8/8/8/4r3/4K3 w - - 0 1", "4k3/8/8/8/1b6/8/8/4K3 w - - 0 1", "4k3/4r3/8/8/8/8/4N3/4K3 b - - 0 1",
    "r3k3/8/8/8/8/8/3pP3/4K3 w q - 0 1", "4k3/8/8/8/8/5n2/8/4K1r1 w - - 0 1", "8/8/8/8/k1pP4/8/8/4K3 b - d3 0 1",
    "4k3/8/8/8/8/8/1p6/R3K3 b - - 0 1", "3rk3/8/8/8/8/8/3B4/3QK3 w - - 0 1", "4k3/3Pp3/8/8/8/8/8/4K3 b - - 0 1",
    "r1bqkb1r/pppp1Qpp/2n2n2/4p3/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 0 4", "4k3/8/4n3/8/8/8/4R3/4K2q w - - 0 1",
]

def positions(n, seed):
    rnd = random.Random(seed)
    out = list(CHECKS) + list(V.FIXED)
    want_check = n // 3
    while len(out) < n + len(CHECKS) + len(V.FIXED):
        b = chess.Board()
        for _ in range(rnd.randint(4, 110)):
            ms = list(b.legal_moves)
            if not ms or b.is_game_over():
                break
            q = [m for m in ms if not b.is_capture(m)]
            b.push(rnd.choice(q) if q and rnd.random() < 0.7 else rnd.choice(ms))
        if b.is_game_over():
            continue
        if len(out) - len(CHECKS) - len(V.FIXED) < want_check and not b.is_check():
            continue
        out.append(b.fen())
    return out

def build(flags, out, patch=None):
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for f in V.SRC:
            s = open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read()
            if patch and f == "p2b_bb.asm":
                rx, new = patch
                i = s.index("\nev_ok:")
                head, tail = s[:i], s[i:]
                tail, k = re.subn(rx, new, tail, count=1, flags=re.S)
                if k != 1:
                    raise SystemExit(f"selftest patch did not apply: {rx!r}")
                s = head + tail
            parts.append(s)
        cat = os.path.join(tmp, "c.asm")
        open(cat, "w", encoding="utf-8", errors="surrogateescape").write("".join(parts))
        subprocess.check_call(["nasm", "-f", "elf64", "-DUNIT=0", "-DNUNITS=1"] + flags + [cat, "-o", os.path.join(tmp, "c.o")])
        subprocess.check_call(["ld", os.path.join(tmp, "c.o"), "-o", out])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def selftest(seed):
    patches = [
        ("bishop / queen test removed",      r"(PPLOOK btab, rdi, r10\s+test rax, rdx\s+)jnz \.ill", r"\1nop"),
        ("rook / queen test removed",        r"(PPLOOK rtab, rdi, r10\s+test rax, rdx\s+)jnz \.ill", r"\1nop"),
        ("knight test removed",              r"(mov rdx, \[bbp\+r11\*8\+2\*8\][^\n]*\n\s+btr rdx, r9\s+and rax, rdx\s+)jnz \.ill", r"\1nop"),
        ("pawn test removed",                r"(mov rdx, \[bbp\+r11\*8\+1\*8\][^\n]*\n\s+btr rdx, r9\s+and rax, rdx\s+)jnz \.ill", r"\1nop"),
        ("enemy king test removed",          r"(and rax, \[bbp\+r11\*8\+6\*8\]\s+)jnz \.ill", r"\1nop"),
        ("from square not cleared",          r"btr r10, r8", r"nop"),
        ("captured piece not removed",       r"(or rdx, \[bbp\+r11\*8\+5\*8\]\s+)btr rdx, r9", r"\1nop"),
    ]
    fens = positions(200, seed + 7)
    tmp = tempfile.mkdtemp()
    allok = True
    try:
        e = os.path.join(tmp, "good")
        build(["-DEVPRE=1", "-DEVPREVERIFY"], e)
        done, bad, _ = V.search(e, fens, 60000)
        print(f"selftest (unbroken build passes on {done} positions): {'ok' if not bad else 'FAILED'}")
        allok = allok and not bad
        for name, rx, new in patches:
            e = os.path.join(tmp, "broken")
            build(["-DEVPRE=1", "-DEVPREVERIFY"], e, (rx, new))
            done, bad, _ = V.search(e, fens, 60000)
            print(f"selftest ({name}): caught = {bool(bad)}")
            allok = allok and bool(bad)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("SELFTEST", "PASSED" if allok else "FAILED")
    return 0 if allok else 1

def go_depth(engine, fens, depth):
    inp = "uci\nisready\n" + "".join(f"ucinewgame\nposition fen {f}\ngo depth {depth}\n" for f in fens) + "quit\n"
    p = subprocess.run([engine], input=inp, capture_output=True, text=True, timeout=600)
    res, last = [], None
    for l in p.stdout.splitlines():
        m = re.search(r" nodes (\d+)", l)
        if l.startswith("info") and " depth " in l and m:
            last = int(m.group(1))
        elif l.startswith("bestmove"):
            res.append((last or 0, l.split()[1])); last = None
    return res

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
        ver, on, off = (os.path.join(tmp, x) for x in ("ver", "on", "off"))
        build(["-DEVPRE=1", "-DEVPREVERIFY"], ver); build(["-DEVPRE=1"], on); build(["-DEVPRE=0"], off)
        fens = positions(n, seed)
        print(f"part 1: {len(fens)} positions, go nodes {nodes} (EVPREVERIFY)")
        done, bad, _ = V.search(ver, fens, nodes)
        print(f"  searches completed: {done}/{len(fens)}   failures: {len(bad)}")
        rc |= 1 if bad else 0
        import json
        gold = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"][:same] + positions(20, seed + 1)[:12]
        A = go_depth(on, gold, depth); B = go_depth(off, gold, depth)
        diff = [i for i, (x, y) in enumerate(zip(A, B)) if x != y]
        ok = len(A) == len(B) == len(gold) and not diff
        print(f"part 2: depth {depth}, {len(gold)} positions, EVPRE 1 against 0: nodes {sum(x[0] for x in A)} / {sum(x[0] for x in B)}, "
              f"{'identical' if ok else 'DIFFERENT at ' + str(diff[:5])}")
        rc |= 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if rc == 0 else "FAIL")
    sys.exit(rc)

if __name__ == "__main__":
    main()
