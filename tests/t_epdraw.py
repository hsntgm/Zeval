#!/usr/bin/env python3
"""Draws that depend on state outside the board: the en passant square in the key, and the 50-move rule in quiescence.

1. Square: after a double push next to an enemy pawn, and for a FEN with the field set, the engine keeps the en passant square exactly when a
   capture there is legal (python-chess); random positions with few pieces, so that pins and discovered checks are common.
2. Repetition: when no capture is legal, the position reached by the double push and the same one four plies later are equal: the move that
   repeats it scores 0 at depth 1.
3. 50-move rule: a quiet check at half-move clock 98 and a quiet evasion, which is searched in quiescence, is a draw (score 0), and a mate by
   that evasion still counts.
--selftest builds the code broken in several ways; every broken build must be caught (needs nasm, ld: Linux).
usage:  python3 tests/t_epdraw.py [engine] [--n 3000] [--seed 1]        (default engine: ENGINE, else zeval)
        python3 tests/t_epdraw.py --selftest
Needs python-chess.  Exit code 0 pass, 1 failure."""
import os, random, re, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chess
import _eng
from _eng import expect, finish, resolve, start

BROKEN = [
    ("the square is kept after every double push", ("p2_core.asm", r"    test eax, eax\n    jz \.noep\n", "")),
    ("the square of a FEN is not checked", ("p2_core.asm", r"    test eax, eax\n    jnz \.epk\n", "    jmp .epk\n")),
    ("the captured pawn stays on the board", ("p2_core.asm", r"    BBX rdx, r13d, rax, eax, r10\n", "")),
    ("only the left neighbour is tried", ("p2_core.asm", r"    lea ecx, \[r13\+1\]\n    cmp ebx, ecx\n    je \.l\n", "")),
    ("quiescence ignores the 50-move rule", ("p4_search.asm", r"cmp dword \[halfm\], 100 (.*)\n    jl \.nr50", r"cmp dword [halfm], 100 \1\n    jmp .nr50")),
    ("quiescence calls a mate on the 100th half-move a draw", ("p4_search.asm", r"    jz \.ret0\n(    call has_legal\n    test eax, eax\n    jnz \.ret0\n    mov eax, -MATE\n    add eax, \[ply\]\n    jmp \.retv\n%else)", r"    jmp .ret0\n\1")),
]


class Engine:
    def __init__(self, cmd):
        self.p = start(cmd); self.send("uci"); expect(self.p, "uciok", 30)

    def send(self, s): self.p.stdin.write(s + "\n"); self.p.stdin.flush()

    def fen(self, position):
        self.send(position); self.send("d"); self.send("isready"); L = []
        expect(self.p, "readyok", 30, collect=L)
        return next(l.split(None, 1)[1].strip() for l in L if l.startswith("Fen:"))

    def score(self, position, move):
        """score of the move at depth 1, as it stands in the info line"""
        self.send("ucinewgame"); self.send(position); self.send(f"go depth 1 searchmoves {move}"); L = []
        expect(self.p, "bestmove", 60, collect=L)
        s = [re.search(r" score (\S+ \S+)", l) for l in L]
        return [m[1] for m in s if m][-1]

    def close(self): self.send("quit"); finish(self.p)


def double_push(rng):
    """(board, move): a legal double push that lands next to an enemy pawn"""
    while True:
        b = chess.Board(None); us = rng.random() < .5; f = rng.randrange(8); r = 1 if us else 6; to = chess.square(f, 3 if us else 4)
        b.set_piece_at(chess.square(f, r), chess.Piece(1, us)); side = [x for x in (f - 1, f + 1) if 0 <= x < 8]
        for x in side if rng.random() < .3 else [rng.choice(side)]: b.set_piece_at(chess.square(x, chess.square_rank(to)), chess.Piece(1, not us))
        free = [s for s in chess.SQUARES if not b.piece_at(s) and s not in (to, chess.square(f, 2 if us else 5))]; rng.shuffle(free)
        for c in (True, False): b.set_piece_at(free.pop(), chess.Piece(6, c))
        for _ in range(rng.randint(1, 5)): b.set_piece_at(free.pop(), chess.Piece(rng.choice((2, 3, 4, 5, 4, 5, 3)), us == (rng.random() < .75)))
        b.turn = us; m = chess.Move(chess.square(f, r), to)
        if b.is_valid() and m in b.legal_moves: return b, m


def quiet(b): return [m for m in b.legal_moves if not b.is_zeroing(m) and not b.is_castling(m)]


def back(m): return chess.Move(m.to_square, m.from_square)


def cycle(b):
    """four reversible moves that lead back to b, or None"""
    for x in quiet(b):
        b1 = b.copy(); b1.push(x)
        for y in quiet(b1):
            b2 = b1.copy(); b2.push(y)
            if back(x) not in b2.legal_moves: continue
            b3 = b2.copy(); b3.push(back(x))
            if back(y) in b3.legal_moves: return [x, y, back(x), back(y)]
    return None


# (FEN at half-move clock 98, a quiet check that only quiet moves answer): no answer mates ...
DRAW = [("8/8/8/k3r3/5K2/2N5/8/1Q2n3 w - - 98 80", "b1a2"), ("1N6/7n/3k4/8/6Q1/8/2K5/4q3 w - - 98 80", "g4d7"), ("7k/4Q3/8/2K5/1N6/8/6n1/8 w - - 98 80", "e7f8"),
        ("8/8/8/8/7k/4Q3/8/1K3Q2 w - - 98 80", "e3e7"), ("8/2k5/K7/8/8/8/1Q6/6B1 w - - 98 80", "b2b7"), ("8/8/5N2/8/2K5/3R4/8/6k1 w - - 98 80", "d3d1"),
        ("2q5/k2n4/3K4/8/1Q3B2/5nq1/8/8 w - - 98 80", "b4a5"), ("4k3/K7/8/5Q2/6N1/8/8/8 w - - 98 80", "f5c8")]
# ... the only answer mates
MATED = [("5r2/r7/8/1q6/b1R5/K7/R7/5k2 w - - 98 80", "c4c1")]


def both(L):
    """the positions and the same with the colours changed"""
    return L + [(chess.Board(f).mirror().fen(), "".join(x if x.isalpha() else str(9 - int(x)) for x in m)) for f, m in L]


def check(cmd, n, seed, quiet_out=False):
    rng = random.Random(seed); e = Engine(cmd); bad = [0] * 4; ill = rep = 0; ex = []
    try:
        for _ in range(n):
            b, m = double_push(rng); f0 = b.fen(); b.push(m); legal = b.has_legal_en_passant(); ill += not legal
            want = chess.square_name(b.ep_square) if legal else "-"; full = b.fen(en_passant="fen")
            for k, pos in enumerate((f"position fen {f0} moves {m.uci()}", f"position fen {full}")):
                got = e.fen(pos).split()[3]
                if got != want: bad[k] += 1; ex.append(f"{pos}: square {got}, expected {want}")
            if not legal and rep < 60 and (c := cycle(b)):
                rep += 1; pos = f"position fen {f0} moves " + " ".join(x.uci() for x in [m] + c[:3]); s = e.score(pos, c[3].uci())
                if s != "cp 0": bad[2] += 1; ex.append(f"{pos}, {c[3].uci()}: score {s}, expected cp 0")
        for L, want in ((both(DRAW), "cp 0"), (both(MATED), "mate -1")):
            for f, m in L:
                s = e.score(f"position fen {f}", m)
                if s != want: bad[3] += 1; ex.append(f"{f}, {m}: score {s}, expected {want}")
        e.close()
    finally:
        if e.p.poll() is None: e.p.kill()
    if not quiet_out:
        for t, x in (("square after a move", bad[0]), ("square of a FEN", bad[1]), (f"repetition ({rep} games)", bad[2]), (f"50-move rule in quiescence ({2 * len(DRAW + MATED)} positions)", bad[3])):
            print("PASS" if not x else "FAIL", f"{t}: {x} wrong")
        print(f"{n} double pushes next to an enemy pawn, {ill} without a legal capture"); print("\n".join(ex[:5]))
    return not any(bad) and ill and rep


def selftest():
    import t_lmpskip as L
    ok = True
    for name, patch in [("unbroken", None)] + BROKEN:
        tmp = tempfile.mkdtemp()
        try:
            exe = os.path.join(tmp, "zeval"); L.build([], exe, patch); r = check([exe], 1500, 1, True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        c = bool(r) if patch is None else not r
        print(f"selftest ({name}): {'ok' if patch is None else 'caught'} = {c}"); ok = ok and c
    print("SELFTEST", "PASSED" if ok else "FAILED"); return 0 if ok else 1


def main():
    a = sys.argv[1:]
    if "--selftest" in a: return selftest()
    opt = lambda k, d: int(a[a.index(k) + 1]) if k in a else d
    eng = a[0] if a and not a[0].startswith("--") else os.environ.get("ENGINE") or _eng.default_engine()
    ok = check(_eng.need_engine(resolve(eng)), opt("--n", 3000), opt("--seed", 1))
    print("PASSED" if ok else "FAILED"); return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
