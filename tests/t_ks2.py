#!/usr/bin/env python3
"""EV_KS2 (king safety core): an independent reference of every value the engine computes.

Needs the test build -DKS2VERIFY (Linux, single unit):  sh tests/build1.sh /tmp/zeval_ks2v -DEV_KS2=1 -DKS2VERIFY
The KS2_* constants are the defaults of src/eval.asm; a build with other values (-DKS2_xxx=n) is checked with --define KS2_xxx=n.
The build stores the values of its last evaluation per side (console command "ks2v"); this script evaluates positions, reads them
and recomputes each value from the position with python-chess, following the definitions in src/eval.asm (EV_KS2 in the header):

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
Every position is evaluated twice and both dumps are checked: the second evaluation takes the shelter of both kings from the shelter
cache (the first one computes it unless an earlier position left the same entry).

usage:  python3 tests/t_ks2.py ENGINE [--n 2000] [--seed 11] [--epd FILE ...] [--define KS2_xxx=n ...]   exit code 0 = every value matches
"""
import sys, os, re, random, subprocess, argparse
import chess

KS_SHELTER = [[-6, 81, 93, 58, 39, 18, 25], [-43, 61, 35, -49, -29, -11, -63], [-10, 75, 23, -2, 32, 3, -45], [-39, -13, -29, -52, -48, -67, -166]]
KS_STORM = [[85, -289, -166, 97, 50, 45, 50], [46, -25, 122, 45, 37, -10, 20], [-6, 51, 168, 34, -2, -22, -14], [-15, -11, 101, 4, 11, -15, -29]]
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "eval.asm")

def constants(defines):
    """the KS2_* defaults of src/eval.asm (%ifndef KS2_x / %define KS2_x v), then the --define values; K['FA2SH'] = the shift of the
    flank-squared term in the code (KS2_FA2 / 2^FA2SH)"""
    src = open(SRC).read()
    raw = dict(re.findall(r"^%ifndef KS2_(\w+)\n%define KS2_\w+ (\S+)", src, re.M))
    for d in defines:
        n, v = d.split("=", 1); raw[n.replace("KS2_", "", 1)] = v
    K = {}
    for n, v in raw.items():
        K[n] = v
    for n in list(K):
        v = K[n]
        while not re.fullmatch(r"-?\d+", str(v)): v = K[str(v).replace("KS2_", "", 1)]
        K[n] = int(v)
    K["FA2SH"] = int(re.search(r"imul eax, eax, KS2_FA2\n\s+sar eax, (\d)", src).group(1))
    return K

K = constants([])                                   # replaced in main() when --define is given
FLANK = [0x0707070707070707, 0x0F0F0F0F0F0F0F0F, 0x0F0F0F0F0F0F0F0F, 0x3C3C3C3C3C3C3C3C,
         0x3C3C3C3C3C3C3C3C, 0xF0F0F0F0F0F0F0F0, 0xF0F0F0F0F0F0F0F0, 0xE0E0E0E0E0E0E0E0]
FULL = (1 << 64) - 1

def pc(b): return bin(b & FULL).count("1")

def i32(x):
    x &= 0xFFFFFFFF
    return x - (1 << 32) if x & 0x80000000 else x

def pack(mg, eg): return i32(mg + eg * 65536)

def unpack(p):
    mg = (p & 0xFFFF); mg = mg - 65536 if mg & 0x8000 else mg
    return mg, (i32(p) - mg) >> 16

def ks2pk(p, mgs, egs):
    mg, eg = unpack(p)
    return i32(((eg * egs) >> 8) * 65536 + ((mg * mgs) >> 8))

def rook_att(sq, occ):
    return (chess.BB_RANK_ATTACKS[sq][occ & chess.BB_RANK_MASKS[sq]] | chess.BB_FILE_ATTACKS[sq][occ & chess.BB_FILE_MASKS[sq]])

def bish_att(sq, occ):
    return chess.BB_DIAG_ATTACKS[sq][occ & chess.BB_DIAG_MASKS[sq]]

def pawn_att(b, color):
    a = 0
    for s in chess.scan_forward(b.pieces_mask(chess.PAWN, color)):
        a |= chess.BB_PAWN_ATTACKS[color][s]
    return a

def pawn_dbl(b, color):
    seen = dbl = 0
    for s in chess.scan_forward(b.pieces_mask(chess.PAWN, color)):
        t = chess.BB_PAWN_ATTACKS[color][s]
        dbl |= seen & t; seen |= t
    return dbl

def maps(b, color):
    """the engine's attack maps of one side: per type, all, attacked at least twice (each pawn / piece counts once)"""
    occ = b.occupied
    m = {chess.PAWN: pawn_att(b, color), chess.KING: chess.BB_KING_ATTACKS[b.king(color)]}
    a2 = pawn_dbl(b, color) | (m[chess.KING] & m[chess.PAWN])
    al = m[chess.PAWN] | m[chess.KING]
    for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        m[pt] = 0
        for s in chess.scan_forward(b.pieces_mask(pt, color)):
            if pt == chess.KNIGHT: t = chess.BB_KNIGHT_ATTACKS[s]
            elif pt == chess.BISHOP: t = bish_att(s, occ)
            elif pt == chess.ROOK: t = rook_att(s, occ)
            else: t = rook_att(s, occ) | bish_att(s, occ)
            m[pt] |= t; a2 |= al & t; al |= t
    m["all"] = al; m["a2"] = a2
    return m

def shelter(b, color, ksq):
    """shelter / storm of a king of `color` on ksq (the ks2_* tables), packed in KS2 units"""
    rel = (lambda r: r) if color == chess.WHITE else (lambda r: 7 - r)
    kr = rel(chess.square_rank(ksq))
    ours = b.pieces_mask(chess.PAWN, color); theirs = b.pieces_mask(chess.PAWN, not color)
    mg, eg = 5, 5
    c = min(6, max(1, chess.square_file(ksq)))
    for f in (c - 1, c, c + 1):
        fm = chess.BB_FILES[f]
        orr = [rel(chess.square_rank(s)) for s in chess.scan_forward(ours & fm) if rel(chess.square_rank(s)) >= kr]
        trr = [rel(chess.square_rank(s)) for s in chess.scan_forward(theirs & fm) if rel(chess.square_rank(s)) >= kr]
        o = min(orr) if orr else 0
        t = min(trr) if trr else 0
        d = min(f, 7 - f)
        mg += KS_SHELTER[d][o]
        if o and o == t - 1:
            if t == 2: mg -= 82; eg -= 82
        else:
            mg -= KS_STORM[d][t]
    return mg, eg

def own_shelter(b, color):
    ksq = b.king(color)
    best = shelter(b, color, ksq)
    base = 0 if color == chess.WHITE else 56
    if b.has_kingside_castling_rights(color):
        s = shelter(b, color, base + 6)
        if s[0] > best[0]: best = s
    if b.has_queenside_castling_rights(color):
        s = shelter(b, color, base + 2)
        if s[0] > best[0]: best = s
    return best

def reference(b, A, mobA, mobD):
    D = not A
    occ = b.occupied
    ma, md = maps(b, A), maps(b, D)
    dk = b.king(D); ak = b.king(A)
    c = chess.square(min(6, max(1, chess.square_file(dk))), min(6, max(1, chess.square_rank(dk))))
    ring_full = chess.BB_KING_ATTACKS[c] | chess.BB_SQUARES[c]
    ring = ring_full & ~pawn_dbl(b, D)
    v = {}
    kdc = pc(ring_full & ma[chess.PAWN]); kdw = kda = 0
    queens = b.pieces_mask(chess.QUEEN, chess.WHITE) | b.pieces_mask(chess.QUEEN, chess.BLACK)
    for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        for s in chess.scan_forward(b.pieces_mask(pt, A)):
            if pt == chess.KNIGHT: t = chess.BB_KNIGHT_ATTACKS[s]
            elif pt == chess.BISHOP: t = bish_att(s, occ ^ queens)
            elif pt == chess.ROOK: t = rook_att(s, occ ^ queens ^ b.pieces_mask(chess.ROOK, A))
            else: t = rook_att(s, occ) | bish_att(s, occ)
            if b.is_pinned(A, s):
                t &= chess.ray(ak, s) & ~chess.BB_SQUARES[s] | chess.BB_SQUARES[ak]
            if t & ring:
                kdc += 1; kdw += K[{chess.KNIGHT: 'WN', chess.BISHOP: 'WB', chess.ROOK: 'WR', chess.QUEEN: 'WQ'}[pt]]; kda += pc(t & chess.BB_KING_ATTACKS[dk])
    v[0], v[1], v[2] = kdc, kdw, kda
    weak = ma["all"] & ~md["a2"] & (~md["all"] | md[chess.KING] | md[chess.QUEEN])
    safe = ~b.occupied_co[A] & (~md["all"] | (weak & ma["a2"]))
    v[3] = pc(ring & weak)
    dq = b.pieces_mask(chess.QUEEN, D)
    b1 = rook_att(dk, occ ^ dq); b2 = bish_att(dk, occ ^ dq)
    unsafe = 0; danger = 0
    rc = b1 & ma[chess.ROOK] & safe
    v[4] = 1 if rc else 0
    if not rc: unsafe |= b1 & ma[chess.ROOK]
    qc = (b1 | b2) & ma[chess.QUEEN] & safe & ~md[chess.QUEEN] & ~rc
    v[5] = 1 if qc else 0
    bc = b2 & ma[chess.BISHOP] & safe & ~qc
    v[6] = 1 if bc else 0
    if not bc: unsafe |= b2 & ma[chess.BISHOP]
    kc = chess.BB_KNIGHT_ATTACKS[dk] & ma[chess.KNIGHT]
    v[7] = 1 if kc & safe else 0
    if not kc & safe: unsafe |= kc
    v[8] = pc(unsafe)
    blk = 0
    sn = (rook_att(dk, 0) & (b.pieces_mask(chess.ROOK, A) | b.pieces_mask(chess.QUEEN, A))) | \
         (bish_att(dk, 0) & (b.pieces_mask(chess.BISHOP, A) | b.pieces_mask(chess.QUEEN, A)))
    for s in chess.scan_forward(sn):
        bt = chess.between(dk, s) & occ
        if bt and not bt & (bt - 1): blk |= bt
    v[9] = pc(blk)
    camp = 0xFFFFFFFFFF000000 if D == chess.BLACK else 0x000000FFFFFFFFFF
    fl = FLANK[chess.square_file(dk)]
    b1f = ma["all"] & fl & camp
    kfa = pc(b1f) + pc(b1f & ma["a2"]); kfd = pc(md["all"] & fl & camp)
    v[10], v[11] = kfa, kfd
    v[12], v[13] = mobA, mobD
    v[14] = 1 if md[chess.KNIGHT] & md[chess.KING] else 0
    shd = own_shelter(b, D)[0]
    v[15] = shd
    danger = (kdc * kdw + K["KA"] * kda + K["WEAK"] * v[3] + K["RCHK"] * v[4] + K["QCHK"] * v[5] + K["BCHK"] * v[6] + K["NCHK"] * v[7]
              + K["UNSAFE"] * v[8] + K["BLOCK"] * v[9] + ((kfa * kfa * K["FA2"]) >> K["FA2SH"]) - K["FDEF"] * kfd + (((mobA - mobD) * K["MOBS"]) >> 4)
              - (K["NOQ"] if not b.pieces_mask(chess.QUEEN, A) else 0) - K["KNDEF"] * v[14] - ((shd * K["SHEL"]) >> 3) + K["BIAS"])
    v[16] = danger
    mg = eg = 0
    if danger > K["TH"]: mg = (danger * danger) >> 12; eg = danger >> 4
    mg += K["FA"] * kfa
    if not (b.pawns & fl): mg += K["PLFMG"]; eg += K["PLFEG"]
    v[17] = ks2pk(pack(mg, eg), K["MGS"], K["EGS"])
    sa = own_shelter(b, A)
    v[18] = ks2pk(pack(sa[0], sa[1]), K["SMGS"], K["SEGS"])
    pw = b.pieces_mask(chess.PAWN, A)
    if pw:
        d = 1 if pw & chess.BB_KING_ATTACKS[ak] else min(chess.square_distance(ak, s) for s in chess.scan_forward(pw))
        v[19] = i32((((d * -K["KPD"] * K["EGS"]) >> 8)) << 16)
    else:
        v[19] = None
    return v

def positions(n, seed, epds):
    """the positions of the EPD files (not in check) and n positions from random games (captures preferred now and then)"""
    out = []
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
    global K
    K = constants(a.define)
    fens = positions(a.n, a.seed, a.epd)
    p = subprocess.Popen([a.engine], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    def ask(fen):
        p.stdin.write("position fen %s\neval\nks2v\neval\nks2v\n" % fen); p.stdin.flush()
        out = []
        while len(out) < 2:
            l = p.stdout.readline()
            if not l: sys.exit("engine gone")
            if l.startswith("ks2v "):
                out.append([int(x) for x in l.split()[1:]])
        return out
    bad = checked = 0; used = 0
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
            r = reference(b, A, mob[side], mob[1 - side])
            if e[13] != mob[1 - side]:
                bad += 1; print("MISMATCH mobility copy", fen, side)
            for k in range(20):
                if r.get(k) is None: continue
                checked += 1
                if e[k] != r[k]:
                    bad += 1
                    if bad <= 25: print("MISMATCH side %d value %d engine %d reference %d  %s" % (side, k, e[k], r[k], fen))
    p.stdin.write("quit\n"); p.stdin.flush(); p.wait(timeout=10)
    print("%s: %d positions, %d values compared, %d mismatches" % ("PASS" if bad == 0 else "FAIL", used, checked, bad))
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
