#!/usr/bin/env python3
"""has_cycle (CYCLE: a node that can repeat an earlier position with one move is worth at least a draw) and the double extension (SE_DBL).

1. CYCVERIFY test build: at every call of has_cycle all pseudo-legal moves are made and the new position is looked for among the earlier ones;
   the engine ends with exit code 29 when a move repeats and has_cycle said no, or when it said yes within three plies of the root and no
   move repeats.  Games of random piece moves with many moves back and forth, go nodes --nodes after each.
2. The cuckoo table has one entry for each of the 3668 reversible moves (the count init_cycle returns; read from the running engine).
3. The repetition scan of isdraw in the CYCVERIFY build, with REP_NULL 0 and 1, against a scan ply by ply (exit code 44).
4. SE_DBL with SEVERIFY: the rules of the exclusion search (exit codes 8 .. 11) and the in-check hint (4 / 5) in the same games.
usage:  python3 tests/t_cycle.py [--games 1500] [--nodes 20000] [--seed 1]
        python3 tests/t_cycle.py --selftest      (builds has_cycle and isdraw broken; every broken build must be caught)
Needs python-chess, nasm, ld, nm (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import os, random, re, shutil, struct, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chess
import t_ppverify as V

BROKEN = [
    ("blocked lines not seen", r"(?m)^    jz \.clr$", "    jmp .clr"),
    ("repetition after three plies missed", r"mov r9d, 3 ", "mov r9d, 5 "),
    ("the side of the piece ignored", r"(?m)^    jne \.n$", "    nop"),
    ("a null move passed over", r"(?m)^    cmp word \[r11\+16\], 0 .*\n    je \.no$", "    nop"),
    ("only one of the two places looked up", r"(?m)^    shr ecx, 16$", "    nop"),
]

BROKEN_REP = [      # isdraw with REP_NULL 1
    ("a null move of the later ply passed over", r"(?m)^    cmp word \[ustack\+rax\+32\+16\], 0 .*\n    je \.mat$", "    nop"),
    ("a null move of the earlier ply passed over", r"(?m)^    cmp word \[ustack\+rax\+16\], 0\n    je \.mat$", "    nop"),
    ("the scan starts four plies back", r"mov esi, 2\n", "mov esi, 4\n"),
    ("the last ply of the window left out", r"(?m)^    jg \.mat$", "    jge .mat"),
]

def build(flags, out, patch=None, area=("\nhas_cycle:", "\n.no:xor eax, eax")):
    tmp = tempfile.mkdtemp()
    try:
        s = "".join(open(os.path.join(V.ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read() for f in V.SRC)
        if patch:
            i = s.index(area[0]); j = s.index(area[1], i)
            h, k = re.subn(patch[0], patch[1], s[i:j], count=1)
            if k != 1: raise SystemExit(f"selftest patch did not apply: {patch[0]!r}")
            s = s[:i] + h + s[j:]
        cat = os.path.join(tmp, "c.asm")
        open(cat, "w", encoding="utf-8", errors="surrogateescape").write(s)
        subprocess.check_call(["nasm", "-f", "elf64", "-DUNIT=0", "-DNUNITS=1"] + flags + [cat, "-o", os.path.join(tmp, "c.o")])
        subprocess.check_call(["ld", os.path.join(tmp, "c.o"), "-o", out])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def lines(n, seed):
    """(fen, moves): positions of random games, then up to 24 piece moves with many moves back"""
    r = random.Random(seed); out = []
    while len(out) < n:
        b = chess.Board()
        for _ in range(r.randint(6, 120)):
            L = list(b.legal_moves)
            if not L: break
            b.push(r.choice(L))
        if b.is_game_over(): continue
        fen = b.fen(); b = chess.Board(fen); ms = []
        for _ in range(r.randint(0, 24)):
            L = [m for m in b.legal_moves if not b.is_capture(m) and b.piece_type_at(m.from_square) != chess.PAWN]
            if not L: break
            st = b.move_stack
            back = [m for m in L if len(st) > 1 and m.from_square == st[-2].to_square and m.to_square == st[-2].from_square]
            m = r.choice(back) if back and r.random() < 0.4 else r.choice(L)
            ms.append(m.uci()); b.push(m)
        if not b.is_game_over(): out.append((fen, ms))
    return out

def play(exe, games, nodes):
    """(searches completed, exit code, the position of a failure)"""
    p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    timer = threading.Timer(1500, p.kill); timer.start(); done = 0
    try:
        p.stdin.write("uci\n")
        for fen, ms in games:
            p.stdin.write("ucinewgame\nposition fen " + fen + (" moves " + " ".join(ms) if ms else "") + f"\ngo nodes {nodes}\n")
            for l in p.stdout:
                if l.startswith("bestmove"): done += 1; break
            else: break
        else:
            p.stdin.write("quit\n"); p.stdin.close()
            return done, p.wait(), ""
    except BrokenPipeError: pass
    finally: timer.cancel()
    return done, p.wait(), fen + " moves " + " ".join(ms)

def entries(exe):
    sym = {t[2]: int(t[0], 16) for t in (l.split() for l in subprocess.run(["nm", exe], capture_output=True, text=True).stdout.splitlines()) if len(t) == 3}
    p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    p.stdin.write("uci\n")
    for l in p.stdout:
        if l.startswith("uciok"): break
    with open(f"/proc/{p.pid}/mem", "rb") as m:
        m.seek(sym["cyc_key"]); k = struct.unpack("<8192Q", m.read(65536))
    p.stdin.write("quit\n"); p.stdin.close(); p.wait()
    return sum(x != 0 for x in k), all(i in (x & 8191, (x >> 16) & 8191) for i, x in enumerate(k) if x)

def main():
    a = sys.argv[1:]
    def opt(name, default): return type(default)(a[a.index(name) + 1]) if name in a else default
    n, nodes, seed = opt("--games", 1500), opt("--nodes", 20000), opt("--seed", 1)
    tmp = tempfile.mkdtemp(); ok = True; e = os.path.join(tmp, "e")
    try:
        games = lines(n, seed)
        build(["-DCYCLE=1", "-DCYCVERIFY"], e)
        done, rc, why = play(e, games, nodes)
        good = rc == 0 and done == len(games); ok &= good
        print(f"has_cycle against every move made: {done}/{len(games)} searches, exit code {rc} {why}")
        build(["-DCYCLE=1", "-DCYCVERIFY", "-DREP_NULL=1"], e)
        done, rc, why = play(e, games, nodes)
        good = rc == 0 and done == len(games); ok &= good
        print(f"REP_NULL 1, the scan of isdraw ply by ply: {done}/{len(games)} searches, exit code {rc} {why}")
        if "--selftest" in a:
            for name, rx, new in BROKEN_REP:
                build(["-DCYCLE=1", "-DCYCVERIFY", "-DREP_NULL=1"], e, (rx, new), ("\nisdraw:", "\n.no:xor eax, eax"))
                done, rc, _ = play(e, games, nodes)
                print(f"selftest ({name}): caught = {rc == 44} after {done} searches"); ok &= rc == 44
            for name, rx, new in BROKEN:
                build(["-DCYCLE=1", "-DCYCVERIFY"], e, (rx, new))
                done, rc, _ = play(e, games, nodes)
                print(f"selftest ({name}): caught = {rc == 29} after {done} searches"); ok &= rc == 29
        else:
            k, placed = entries(e)
            print(f"cuckoo table: {k} entries (3668), every one at its place: {placed}"); ok &= k == 3668 and placed
            build(["-DSE_DBL=20", "-DSEVERIFY", "-DINCHKVERIFY", "-DPAIRVERIFY"], e)
            done, rc, why = play(e, games[:n // 3], nodes)
            print(f"SE_DBL with SEVERIFY: {done}/{n // 3} searches, exit code {rc} {why}"); ok &= rc == 0 and done == n // 3
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
