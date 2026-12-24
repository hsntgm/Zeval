"""EV_KS2 (king safety core of src/eval.asm): an independent python-chess implementation of every value the engine computes.

tests/t_ks2.py compares each value with the engine (test build KS2VERIFY), model.py adds the score as a fixed offset, fit_ks2.py fits the
constants.  KS2_* are the defaults of src/eval.asm; set_constants() takes the values of a build with -DKS2_xxx=n.  The shelter tables are
copies of ks2_shelt and ks2_storm (storm with the other sign).  The values of reference() (attacker A, defender D) are listed in tests/t_ks2.py.
"""
import os, re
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

K = constants([])                                   # set_constants replaces it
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

def danger_score(danger, fa, pawnless):
    """(mg, eg) of the danger part in our units, plain integers; fa = flank attack units, pawnless = no pawn on the king flank"""
    d = min(danger, K["DMAX"]) if danger > K["TH"] else 0
    mg = ((d * d) >> 12) + K["FA"] * fa + K["PLFMG"] * pawnless
    eg = (d >> 4) + K["PLFEG"] * pawnless
    return (mg * K["MGS"]) >> 8, (eg * K["EGS"]) >> 8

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

def castling(b):
    """{color: (short, long)} castling rights of a python-chess board"""
    return {c: (b.has_kingside_castling_rights(c), b.has_queenside_castling_rights(c)) for c in (chess.WHITE, chess.BLACK)}

def own_shelter(b, color, cr):
    """the shelter of the own king: its square, or g1 / c1 (our frame) with the castling right when that is better (mg)"""
    ksq = b.king(color)
    best = shelter(b, color, ksq)
    base = 0 if color == chess.WHITE else 56
    if cr[color][0]:
        s = shelter(b, color, base + 6)
        if s[0] > best[0]: best = s
    if cr[color][1]:
        s = shelter(b, color, base + 2)
        if s[0] > best[0]: best = s
    return best

def reference(b, A, mobA, mobD, cr=None):
    """every value of the dump for attacker A (see tests/t_ks2.py); cr = castling(b) unless given"""
    if cr is None: cr = castling(b)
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
    shd = own_shelter(b, D, cr)[0]
    v[15] = shd
    danger = (kdc * kdw + K["KA"] * kda + K["WEAK"] * v[3] + K["RCHK"] * v[4] + K["QCHK"] * v[5] + K["BCHK"] * v[6] + K["NCHK"] * v[7]
              + K["UNSAFE"] * v[8] + K["BLOCK"] * v[9] + ((kfa * kfa * K["FA2"]) >> K["FA2SH"]) - K["FDEF"] * kfd + (((mobA - mobD) * K["MOBS"]) >> 4)
              - (K["NOQ"] if not b.pieces_mask(chess.QUEEN, A) else 0) - K["KNDEF"] * v[14] - ((shd * K["SHEL"]) >> 3) + K["BIAS"])
    v[16] = danger
    v[17] = pack(*danger_score(danger, kfa, not b.pawns & fl))
    sa = own_shelter(b, A, cr)
    v[18] = ks2pk(pack(sa[0], sa[1]), K["SMGS"], K["SEGS"])
    pw = b.pieces_mask(chess.PAWN, A)
    if pw:
        d = 1 if pw & chess.BB_KING_ATTACKS[ak] else min(chess.square_distance(ak, s) for s in chess.scan_forward(pw))
        v[19] = i32((((d * -K["KPD"] * K["EGS"]) >> 8)) << 16)
    else:
        v[19] = None
    return v

# the danger is linear in its weights: danger = sum of INPUTS * weight + (mobility difference) * MOBS / 16, up to the integer shifts
INPUTS = ("WN", "WB", "WR", "WQ", "KA", "WEAK", "RCHK", "QCHK", "BCHK", "NCHK", "UNSAFE", "BLOCK", "FA2", "FDEF", "NOQ", "KNDEF", "SHEL", "BIAS")
NIN = len(INPUTS) + 5                              # + flank attack units, flank without pawns, own shelter mg / eg, minus the king-pawn distance


def inputs(b, A, cr=None):
    """the numbers that the constants KS2_* multiply, for attacker A: INPUTS, then the five of the linear part (NIN values).  Independent of every
    constant but the shelter tables; tuner/fit_ks2.py fits the constants on them"""
    if cr is None: cr = castling(b)
    mask = {"WN": chess.KNIGHT, "WB": chess.BISHOP, "WR": chess.ROOK, "WQ": chess.QUEEN}
    occ = b.occupied; queens = b.queens; ak, dk = b.king(A), b.king(not A)
    v = reference(b, A, 0, 0, cr)
    c = chess.square(min(6, max(1, chess.square_file(dk))), min(6, max(1, chess.square_rank(dk))))
    ring = (chess.BB_KING_ATTACKS[c] | chess.BB_SQUARES[c]) & ~pawn_dbl(b, not A)
    n = []
    for name in INPUTS[:4]:
        pt = mask[name]; k = 0
        for s in chess.scan_forward(b.pieces_mask(pt, A)):
            if pt == chess.KNIGHT: t = chess.BB_KNIGHT_ATTACKS[s]
            elif pt == chess.BISHOP: t = bish_att(s, occ ^ queens)
            elif pt == chess.ROOK: t = rook_att(s, occ ^ queens ^ b.pieces_mask(chess.ROOK, A))
            else: t = rook_att(s, occ) | bish_att(s, occ)
            if b.is_pinned(A, s):
                t &= chess.ray(ak, s) & ~chess.BB_SQUARES[s] | chess.BB_SQUARES[ak]
            k += bool(t & ring)
        n.append(v[0] * k)
    sa = own_shelter(b, A, cr); pw = b.pieces_mask(chess.PAWN, A)
    d = 0 if not pw else (1 if pw & chess.BB_KING_ATTACKS[ak] else min(chess.square_distance(ak, s) for s in chess.scan_forward(pw)))
    return n + [v[2], v[3], v[4], v[5], v[6], v[7], v[8], v[9], v[10] * v[10], -v[11], -int(not b.pieces_mask(chess.QUEEN, A)), -v[14], -v[15], 1,
                v[10], int(not b.pawns & FLANK[chess.square_file(dk)]), sa[0], sa[1], -d]


def set_constants(defines):
    """the constants of a build with -DKS2_xxx=n (defines = ["KS2_xxx=n", ...])"""
    global K
    K = constants(defines)


def offset(b, mobw, mobb, cr=None):
    """the score EV_KS2 adds to the evaluation, White's view, split by pass: (mg1, eg1, mg2, eg2); 1 = first pass (own shelter and king-pawn
    distance), 2 = second pass (the danger part).  mobw / mobb = the mg mobility sums of White / Black (the engine's EV_MOB)"""
    if cr is None: cr = castling(b)
    out = [0, 0, 0, 0]
    for A, sg, mA, mD in ((chess.WHITE, 1, mobw, mobb), (chess.BLACK, -1, mobb, mobw)):
        v = reference(b, A, mA, mD, cr)
        m, e = unpack(v[18]); out[0] += sg * m; out[1] += sg * e
        if v[19] is not None:
            m, e = unpack(v[19]); out[0] += sg * m; out[1] += sg * e
        m, e = unpack(v[17]); out[2] += sg * m; out[3] += sg * e
    return out
