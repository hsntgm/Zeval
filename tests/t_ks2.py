#!/usr/bin/env python3
"""EV_KS2 (king safety core): an independent reference of every value the engine computes.

Needs the test build -DKS2VERIFY (Linux, single unit):  sh tests/build1.sh /tmp/zeval_ks2v -DKS2VERIFY
The KS2_* constants are the defaults of src/eval.asm; a build with other values (-DKS2_xxx=n) is checked with --define KS2_xxx=n.
The build stores the values of its last evaluation per side (console command "ks2v"); this script evaluates positions, reads them
and compares each value with tuner/ks2.py, which recomputes it from the position with python-chess, following the definitions in
src/eval.asm (EV_KS2 in the header):

  attacker A (the side whose second pass runs), defender D (the other king):
   0 KDC   A pawns' attacks on the whole ring + A pieces whose attacks reach the ring (the ring without the squares two D pawns defend)
   1 KDW   sum of the weights (KS2_WN / WB / WR / WQ) of those pieces
   2 KDA   their attacks on the squares next to the D king
           (attacks for 0-2: a bishop sees through queens, a rook through queens and A rooks, a pinned A piece only along its pin line)
   3       weak squares of the ring                       8   squares of unsafe checks
   4-7     a safe rook / queen / bishop / knight check    9   blockers (either colour) between the D king and an A slider
  10 / 11  flank attack (twice-attacked squares count twice) / flank defence, inside the D camp
  12 / 13  mobility (mg) of A / D, as the engine has it (13 is checked against 12 of the other side)
  14       a D knight guards a square next to the D king  15  mg shelter value of the D king (KS2 units)
  16       danger                                         17  the packed score added for A
  18 / 19  shelter of the A king (packed, our units) / king-pawn distance term (packed)
The attack maps of the other terms are the engine's own maps (sliders see through nothing).
Value 17 is also compared with the score in plain integers: a score that does not fit its half of the packed value is a failure.  The positions
of HEAVY have a danger above KS2_DMAX.
Every position is evaluated twice and both dumps are checked: the second evaluation takes the shelter of both kings from the shelter
cache (the first one computes it unless an earlier position left the same entry).

usage:  python3 tests/t_ks2.py ENGINE [--n 2000] [--seed 11] [--epd FILE ...] [--define KS2_xxx=n ...]   exit code 0 = every value matches
"""
import sys, os, random, subprocess, argparse
import chess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tuner"))
import ks2                                          # the reference: tuner/ks2.py

HEAVY = ["4Q3/r1Q1N1k1/8/2q5/4B2Q/6N1/3B4/2K2R1R w - - 0 1", "4QK2/r5B1/3Q1R2/q1Q2Nk1/4B1n1/3N4/bQ3R2/8 w - - 0 1",
         "1Q4rB/2Q1Q2n/Q6q/Q7/5B2/2bK1NN1/R2R1Q2/2k5 w - - 0 1", "2RQN1r1/k4B2/6QB/2N3n1/1Q3QQQ/8/1R2Q3/q4KQQ w - - 0 1"]

def positions(n, seed, epds):
    """the positions of the EPD files (not in check) and n positions from random games (captures preferred now and then)"""
    out = [f for h in HEAVY for f in (h, chess.Board(h).mirror().fen())]
    for f in epds:
        for l in open(f):
            l = l.strip()
            if not l or l.startswith("#"): continue
            try:
                b = chess.Board(" ".join(l.split()[:4]) + " 0 1")
            except ValueError:
                continue
            if b.is_valid() and not b.is_check(): out.append(b.fen())
    rnd = random.Random(seed)
    # shelter sweep: kings on their first two ranks, pawns of both colours on random squares of the king files (every table cell is reached)
    k = 0
    while k < n // 2:
        b = chess.Board(None)
        wk = chess.square(rnd.randrange(8), rnd.randrange(2)); bk = chess.square(rnd.randrange(8), 7 - rnd.randrange(2))
        if chess.square_distance(wk, bk) < 2: continue
        b.set_piece_at(wk, chess.Piece(chess.KING, chess.WHITE)); b.set_piece_at(bk, chess.Piece(chess.KING, chess.BLACK))
        for _ in range(rnd.randint(2, 12)):
            sq = chess.square(rnd.randrange(8), rnd.randrange(1, 7))
            if not b.piece_at(sq): b.set_piece_at(sq, chess.Piece(chess.PAWN, rnd.random() < 0.5))
        for _ in range(rnd.randint(1, 6)):
            sq = rnd.randrange(64)
            if not b.piece_at(sq): b.set_piece_at(sq, chess.Piece(rnd.choice((chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)), rnd.random() < 0.5))
        b.turn = rnd.random() < 0.5
        cr = ""
        if wk == chess.E1 and b.piece_at(chess.H1) is None and rnd.random() < 0.5: cr += "K"
        if wk == chess.E1 and rnd.random() < 0.5: cr += "Q"
        if bk == chess.E8 and rnd.random() < 0.5: cr += "kq"
        b.set_castling_fen(cr or "-")
        b.castling_rights &= b.clean_castling_rights()
        if b.is_valid() and not b.is_check(): out.append(b.fen()); k += 1
    k = 0
    while k < n:
        b = chess.Board()
        for _ in range(rnd.randint(4, 120)):
            mv = list(b.legal_moves)
            if not mv: break
            caps = [m for m in mv if b.is_capture(m)]
            b.push(rnd.choice(caps) if caps and rnd.random() < 0.3 else rnd.choice(mv))
        if not b.is_game_over() and not b.is_check():
            out.append(b.fen()); k += 1
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("engine"); ap.add_argument("--n", type=int, default=2000); ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--epd", nargs="*", default=[]); ap.add_argument("--define", action="append", default=[])
    a = ap.parse_args()
    ks2.set_constants(a.define)
    fens = positions(a.n, a.seed, a.epd)
    if not os.path.isfile(a.engine):
        sys.stderr.write("ERROR: engine not found: %s\n" % a.engine); sys.exit(2)
    p = subprocess.Popen([a.engine], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    p.stdin.write("ks2v\nisready\n"); p.stdin.flush()    # a -DKS2VERIFY build answers "ks2v ..." before "readyok"
    seen = False
    while True:
        l = p.stdout.readline()
        if not l or l.startswith("readyok"): break
        seen = seen or l.startswith("ks2v ")
    if not seen:
        p.kill()
        sys.stderr.write("ERROR: %s does not answer 'ks2v': not a -DKS2VERIFY build (sh tests/build1.sh OUT -DKS2VERIFY)\n" % a.engine)
        sys.exit(2)
    def ask(fen):
        p.stdin.write("position fen %s\neval\nks2v\neval\nks2v\n" % fen); p.stdin.flush()
        out = []
        while len(out) < 2:
            l = p.stdout.readline()
            if not l: sys.exit("engine gone")
            if l.startswith("ks2v "):
                out.append([int(x) for x in l.split()[1:]])
        return out
    bad = checked = 0; used = 0; over = 0
    for fen in fens:
        b = chess.Board(fen)
        if not b.king(chess.WHITE) or not b.king(chess.BLACK): continue
        if b.occupied_co[chess.WHITE] == chess.BB_SQUARES[b.king(chess.WHITE)] or \
           b.occupied_co[chess.BLACK] == chess.BB_SQUARES[b.king(chess.BLACK)]:
            continue                                # a bare king: special evaluation (EV_ENDG), no full evaluation runs
        kvs = ask(fen)
        if kvs[0][31] != 1 or kvs[0][63] != 1:
            continue                                # a special evaluation (EV_ENDG2 endings): no full evaluation ran
        used += 1
        for kv, side, A in [(kv, side, A) for kv in kvs for side, A in ((0, chess.WHITE), (1, chess.BLACK))]:
            mob = [kv[12], kv[32 + 12]]
            e = kv[side * 32: side * 32 + 32]
            r = ks2.reference(b, A, mob[side], mob[1 - side])
            if e[13] != mob[1 - side]:
                bad += 1; print("MISMATCH mobility copy", fen, side)
            for k in range(20):
                if r.get(k) is None: continue
                checked += 1
                if e[k] != r[k]:
                    bad += 1
                    if bad <= 25: print("MISMATCH side %d value %d engine %d reference %d  %s" % (side, k, e[k], r[k], fen))
            over += e[16] > ks2.K["DMAX"]
            plain = ks2.danger_score(r[16], r[10], not b.pawns & ks2.FLANK[chess.square_file(b.king(not A))])
            if ks2.unpack(e[17]) != plain:
                bad += 1; print("OUT OF RANGE side %d danger %d packed %s plain %s  %s" % (side, r[16], ks2.unpack(e[17]), plain, fen))
    p.stdin.write("quit\n"); p.stdin.flush(); p.wait(timeout=10)
    if not over: print("no position with a danger above KS2_DMAX: the limit was not tested")
    ok = bad == 0 and over > 0
    print("%s: %d positions, %d values compared, %d mismatches, %d dangers above KS2_DMAX" % ("PASS" if ok else "FAIL", used, checked, bad, over))
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
