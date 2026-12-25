#!/usr/bin/env python3
"""Labelled positions -> a feature set (.npz) for tune.py.

usage: python3 tuner/extract.py OUT.npz FILE [FILE ...] [--sources LIST.csv] [options]

Input files, plain or .gz:
  *.jsonl  games of tests/match.py --save-games / gen_data.py, one per line; label = the game result.  Kept: the side to move is not in check, the
           move played is no capture and gives no check, |score| < --max-cp.  The first recorded ply and games with an engine failure are left out
  other    one position per line, FEN + label:   FEN [0.62]    FEN c9 "1-0";    FEN 1/2-1/2    FEN | 35 | 1.0    FEN c2 0.5;
           (parse_label).  White's view unless --stm-wdl.  game=NAME puts the positions of one game into one group; without it every line is its own group
  --sources: lines "path,stm_wdl(0/1),limit"; limit = the first N lines of the file (games for .jsonl), as --limit; 0 = all
Both kinds: at least --min-pieces pieces (kings included), no position of a special evaluation.  Broken positions are left out (fen_fault).
The same position (placement, side, castling, en passant) is kept once, with the mean of its labels.
--phase-balance F keeps the share F of the positions, chosen so that the game phases come as close as possible to PHASE_TARGET.

Stored per position: the feature counts (White - Black), phase, side to move, label, search score (nan without one), group, scale factor and the
fixed offsets of EV_KS2 and of EV_PAIRS + EV_KZONE.  Per file: the switches and a hash of the source behind the stored values."""
import argparse, gzip, hashlib, io, json, os, random, re, sys, time, tokenize
from multiprocessing import Pool
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model

RES = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}
_NAME = re.compile(r'\b(?:id\s+"[^"]*"|game=\S+)')                                   # names: they can look like a result
_Q = re.compile(r'"(1-0|0-1|1/2-1/2)"')
_R = re.compile(r"(?<![\w./-])(1-0|0-1|1/2-1/2)(?![\w./-])")
_B = re.compile(r"\[\s*(1(?:\.0+)?|0(?:\.\d+)?)\s*\]")
_N = re.compile(r"(?<![\w./-])(1\.0+|0\.\d+)(?![\w./-])")
_V = re.compile(r'"?(1(?:\.0+)?|0(?:\.\d+)?)"?')                                      # the whole value of a field that holds a result
_F = re.compile(r'\b(result|wdl|pgn|c[029])(?:=|\s+)("[^"]*"|[^\s;,]+)')               # fields that hold a result
_X = re.compile(r'\b[A-Za-z]\w*(?:=|\s+)(?:"[^"]*"|[-+]?\d[^\s;,]*)')                   # any other field: a score, a depth, a counter


def parse_label(rest):
    """label from the text after the 4th FEN field, or None.  In this order: a result (1-0, "1/2-1/2"), [x], the last field of  | score | x,  a
    field result= wdl= pgn= c9 c2 c0 with a number from 0 to 1, one bare decimal (0.5, 1.0, 0.62).  A number in another field (ce, sf11=, c1) is
    no label, and neither is one of several different bare decimals"""
    rest = _NAME.sub(" ", rest)
    m = _Q.search(rest) or _R.search(rest)
    if m:
        return RES[m.group(1)]
    m = _B.search(rest)
    if m:
        return float(m.group(1))
    if "|" in rest:
        m = _V.fullmatch(rest.rsplit("|", 1)[1].strip().rstrip(";"))
        return float(m.group(1)) if m else None
    got = {k: _V.fullmatch(v) for k, v in _F.findall(rest)}
    for k in ("result", "wdl", "pgn", "c9", "c2", "c0"):
        if got.get(k): return float(got[k].group(1))
    v = set(map(float, _N.findall(_X.sub(" ", rest))))
    return v.pop() if len(v) == 1 else None


_ROW = re.compile("[1-8]?(?:[PNBRQKpnbrqk][1-8]?)*")                                      # no two digits side by side


def fen_fault(fen, attacks=True):
    """what is wrong with a position, or None: board, side to move, one king each, pawns on rank 1 or 8, castling rights without their king and rook
    (or in Chess960 letters); with attacks also a king that can be taken (python-chess)"""
    f = fen.split()
    if len(f) < 4: return "fewer than four fields"
    rows = []
    for r in f[0].split("/"):
        s = "".join("." * int(c) if c.isdigit() else c for c in r) if _ROW.fullmatch(r) else ""
        if len(s) != 8: return "board"
        rows.append(s)
    if len(rows) != 8: return "board"
    if f[1] not in ("w", "b"): return "side to move"
    if f[0].count("K") != 1 or f[0].count("k") != 1: return "kings"
    if "p" in (rows[0] + rows[7]).lower(): return "pawn on rank 1 or 8"
    if f[2] != "-":
        if len(set(f[2])) != len(f[2]) or f[2].strip("KQkq"): return "castling rights"
        for c in f[2]:
            r, k, q = rows[7 if c.isupper() else 0], "K" if c.isupper() else "k", 7 if c in "Kk" else 0
            if r[4] != k or r[q] != ("R" if c.isupper() else "r"): return "castling rights"
    if attacks:
        import chess
        if chess.Board(f"{f[0]} {f[1]} - - 0 1").was_into_check(): return "king can be taken"
    return None


PACKED = {b"PK\x03\x04": "a zip", b"7z\xbc\xaf": "a 7z", b"BZh": "a bzip2", b"\xfd7zXZ": "an xz", b"\x28\xb5\x2f\xfd": "a zstd"}


def open_text(path):
    """a text file, plain or gzip, UTF-8 or UTF-16 (with a byte order mark).  Another archive stops the run"""
    with open(path, "rb") as f: head = f.read(6)
    for magic, name in PACKED.items():
        if head.startswith(magic): raise SystemExit(f"{path} is {name} archive: unpack it first")
    op = gzip.open if head.startswith(b"\x1f\x8b") else open
    if op is gzip.open:
        with op(path, "rb") as f: head = f.read(2)
    return op(path, "rt", encoding="utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")


def out_file(path, ext=""):
    """the path of a result with its extension; stops before the work when it cannot be written"""
    if path and not path.endswith(ext): path += ext
    if path and (os.path.isdir(path) or not os.path.isdir(os.path.dirname(os.path.abspath(path)))): raise SystemExit(f"{path}: no such folder")
    return path


def need_files(*paths):
    for p in paths:
        if not os.path.exists(p) or os.path.isdir(p): raise SystemExit(f"{p}: no such file")


def key_hash(fen):
    f = fen.split()
    k = " ".join(f[:4])
    return int.from_bytes(hashlib.blake2b(k.encode(), digest_size=8).digest(), "little")


# ------------------------------------------------------------------------------------------------ --phase-balance
def phase_target():
    """the wished share of every phase 0..24: a hill with its top at 16, the odd phases above 12 lower, because few positions have them"""
    t = np.empty(25)
    for p in range(25):
        t[p] = 1 - 0.875 * ((p - 16) / 8) ** 2 if p > 16 else 1 - 0.95 * ((p - 16) / 16) ** 2
        if p > 12 and p % 2: t[p] *= min(0.9, 0.19 + 0.098 * (23 - p))
    return t / t.sum()


PHASE_TARGET = phase_target()
PHASE_BANDS = ((0, 3), (4, 7), (8, 11), (12, 15), (16, 19), (20, 23), (24, 24))
_PHASE = {c: w for p, w in (("n", 1), ("b", 1), ("r", 2), ("q", 4)) for c in (p, p.upper())}


def fen_phase(fen):
    """the game phase 0..24 of the placement field (= min(model.fen_features(fen).phase, 24))"""
    return min(sum(_PHASE.get(c, 0) for c in fen.split(" ", 1)[0]), 24)


def phase_shares(count, F):
    """the share of every phase to keep: min(1, c * PHASE_TARGET / count) with the c that keeps the share F of all positions.  Phases with fewer positions
    than their target are kept whole, the others are cut to the target; with F small enough every phase is on target"""
    n = np.asarray(count, float); N = n.sum(); keep = np.ones(25)
    if not 0 < F < 1 or N == 0: return keep
    r = n / PHASE_TARGET; left = F * N; rest = 1.0                      # c = left / rest over the phases that are cut
    for p in np.argsort(r, kind="stable"):                              # the scarcest first: kept whole while its positions do not reach the target
        if r[p] * rest > left: break
        left -= n[p]; rest -= PHASE_TARGET[p]
    c = left / rest
    cut = r > c; keep[cut] = c / r[cut]
    return keep


def phase_kept(fen, o):
    """the draw of a position: a hash of position and seed, so it does not depend on the order or the chunks, and equal positions share their fate"""
    k = " ".join(fen.split(None, 4)[:4])
    u = int.from_bytes(hashlib.blake2b(k.encode(), digest_size=8, salt=b"phase", key=str(o["seed"]).encode()).digest(), "little") / 2.0 ** 64
    return u < o["phase_keep"][fen_phase(fen)]


def phase_table(rows):
    """the shares of the phase bands as text; rows = (name, 25 numbers)"""
    s = "  phase      " + "".join(f"{(str(a) if a == b else f'{a}-{b}'):>8}" for a, b in PHASE_BANDS)
    for name, v in rows:
        v = np.asarray(v, float); s += f"\n  {name:11s}" + "".join(f"{100 * v[a:b + 1].sum() / max(v.sum(), 1e-300):7.1f}%" for a, b in PHASE_BANDS)
    return s


# ------------------------------------------------------------------------------------------------ qsearch (optional, needs python-chess)
_TAB = {}


def _tabs():
    """the tables of the CURRENT src/eval.asm (the quiescence search's static eval)"""
    if not _TAB:
        _TAB["t"] = model.load_tables()
    return _TAB["t"]


_PV = {1: 100, 2: 300, 3: 300, 4: 500, 5: 900, 6: 0}
RANK_2, RANK_7 = 0xFF << 8, 0xFF << 48


def board_eval_stm(board):
    """static eval of a python-chess board, side-to-move view (model.int_eval).  A position of a special evaluation gets its material balance: it never
    becomes a training position, but the quiescence search has to see the captures there"""
    e = model.int_eval(board.fen(), _tabs())
    if e is None:
        e = sum(_PV[p.piece_type] * (1 if p.color == board.turn else -1) for p in board.piece_map().values())
    return e


QS_PLIES = 16                   # captures, promotions and evasions after the start position
_MATED = 30000


def _qs(board, alpha, beta, ply, pv, evaluate):
    """quiescence with stand pat: captures and queen promotions, in check every evasion (no stand pat; no evasion = mate); pv = the best line (filled)"""
    check = board.is_check()
    best = -_MATED + ply if check else evaluate(board)
    if ply >= QS_PLIES: return evaluate(board) if check else best
    if best >= beta: return best
    alpha = max(alpha, best)
    if check:
        moves = list(board.legal_moves)
    else:
        moves = [m for m in board.generate_legal_captures() if m.promotion in (None, 5)]
        moves += [m for m in board.generate_legal_moves(board.pawns & board.occupied_co[board.turn] & (RANK_7 if board.turn else RANK_2)) if m.promotion == 5 and not board.is_capture(m)]

    def gain(m):
        victim = _PV[1] if board.is_en_passant(m) else _PV.get(board.piece_type_at(m.to_square), 0)
        return ((victim + (800 if m.promotion else 0)) << 16) - _PV[board.piece_type_at(m.from_square)]
    moves.sort(key=gain, reverse=True)
    for m in moves:
        board.push(m); child = []
        sc = -_qs(board, -beta, -alpha, ply + 1, child, evaluate)
        board.pop()
        if sc > best:
            best = sc
            if sc > alpha or check: pv[:] = [m] + child
            alpha = max(alpha, sc)
            if sc >= beta: break
    return best


def qsearch_leaf(board, evaluate=board_eval_stm):
    """the position at the end of the quiescence PV, the board is moved there.  evaluate(board) = static eval, view of the side to move"""
    pv = []
    _qs(board, -1 << 20, 1 << 20, 0, pv, evaluate)
    for m in pv:
        board.push(m)
    return board


def usable_leaf(board, min_pieces):
    """the end of a quiescence PV is a new position: the last move may end the game or leave too few pieces"""
    return not board.is_check() and len(board.piece_map()) >= min_pieces and any(board.legal_moves)


class Acc:
    def __init__(self, pawns=False, boards=False, ks2in=False):
        self.ks2in = [] if ks2in else None
        self.lens = []; self.idx = []; self.val = []; self.phase = []; self.stm = []; self.y = []; self.cp = []; self.grp = []; self.h = []; self.sf = []
        self.ks2mg = []; self.ks2eg = []; self.pmg = []; self.peg = []
        self.pawns = pawns; self.wp = []; self.bp = []; self.boards = boards; self.bd = []

    def add(self, fen, y, cp, grp):
        """False (nothing stored) for a position of a special evaluation: it is outside the linear model"""
        F = model.fen_features(fen)
        if F.special:
            return False
        self.lens.append(len(F.cols)); self.idx.extend(F.cols); self.val.extend(F.vals)
        self.phase.append(F.phase); self.stm.append(1 if F.wtm else -1); self.y.append(y); self.cp.append(cp); self.grp.append(grp)
        self.h.append(key_hash(fen)); self.sf.append(F.sf)
        self.ks2mg.append(F.ks2[0] + F.ks2[2]); self.ks2eg.append(F.ks2[1] + F.ks2[3])
        self.pmg.append(F.po[0]); self.peg.append(F.po[1])
        if self.pawns:
            w, b = pawn_bitboards(fen); self.wp.append(w); self.bp.append(b)
        if self.boards:
            self.bd.append(piece_bitboards(fen))
        if self.ks2in is not None:
            self.ks2in.append(ks2_inputs(fen))
        return True

    def arrays(self):
        out = {"lens": np.array(self.lens, np.int32), "indices": np.array(self.idx, np.int16), "data": np.array(self.val, np.int16),
                "phase": np.array(self.phase, np.uint8), "stm": np.array(self.stm, np.int8), "y": np.array(self.y, np.float32),
                "cp": np.array(self.cp, np.float32), "group": np.array(self.grp, np.int64), "hash": np.array(self.h, np.uint64),
                "sf": np.array(self.sf, np.uint8), "ks2mg": np.array(self.ks2mg, np.int32), "ks2eg": np.array(self.ks2eg, np.int32),
                "pmg": np.array(self.pmg, np.int32), "peg": np.array(self.peg, np.int32)}
        if self.pawns:
            out["wpawn"] = np.array(self.wp, np.uint64); out["bpawn"] = np.array(self.bp, np.uint64)
        if self.boards:
            out["boards"] = np.array(self.bd, np.uint64).reshape(-1, 12)
        if self.ks2in is not None:
            import ks2
            out["ks2in"] = np.array(self.ks2in, np.int16).reshape(-1, 2 * ks2.NIN)
        return out


def ks2_inputs(fen):
    """ks2.inputs of White and of Black as the attacker; castling rights = the FEN letters, as the engine reads them"""
    import chess, ks2
    f = fen.split(); b = chess.Board(f"{f[0]} {f[1]} - - 0 1")
    cr = {chess.WHITE: ("K" in f[2], "Q" in f[2]), chess.BLACK: ("k" in f[2], "q" in f[2])}
    return ks2.inputs(b, chess.WHITE, cr) + ks2.inputs(b, chess.BLACK, cr)


def piece_bitboards(fen):
    """the 12 piece bitboards of the placement field, bit = rank * 8 + file (a1 = 0): White P N B R Q K, then Black P N B R Q K"""
    bb = [0] * 12; r = 7; f = 0
    for ch in fen.split(" ", 1)[0]:
        if ch == "/":
            r -= 1; f = 0
        elif ch.isdigit():
            f += int(ch)
        else:
            bb[BOARD_IDX[ch]] |= 1 << (r * 8 + f); f += 1
    return bb


BOARD_IDX = {c: i for i, c in enumerate("PNBRQKpnbrqk")}


def pawn_bitboards(fen):
    """(white pawns, black pawns) of the placement field as uint64 bitboards, bit = rank * 8 + file (a1 = 0)"""
    w = b = 0; r = 7; f = 0
    for ch in fen.split(" ", 1)[0]:
        if ch == "/":
            r -= 1; f = 0
        elif ch.isdigit():
            f += int(ch)
        else:
            if ch == "P": w |= 1 << (r * 8 + f)
            elif ch == "p": b |= 1 << (r * 8 + f)
            f += 1
    return w, b


def npieces(fen):
    n = 0
    for ch in fen.split(" ", 1)[0]:
        if ch.isalpha(): n += 1
    return n


def game_key(plies):
    """a hash of the first recorded position and all moves"""
    return int.from_bytes(hashlib.blake2b(" ".join([plies[0][0]] + [p[2] for p in plies]).encode(), digest_size=8).digest(), "little")


def work_games(args):
    lines, base_group, o = args
    model.set_cfg(o["cfg"])
    acc = Acc(o.get("pawns", False), o.get("boards", False), o.get("ks2in", False)); st = dict(games=0, failed=0, adj=0, plies=0, kept=0, special=0); ex = {}; keys = []; count = [0] * 25
    for gi, line in enumerate(lines):
        try:
            g = json.loads(line)
        except ValueError:
            g = None
        if not isinstance(g, dict) or not isinstance(g.get("plies"), list) or g.get("result_white") not in (0, 0.5, 1):
            st["bad"] = st.get("bad", 0) + 1; ex.setdefault("no game of tests/match.py", line); continue
        st["games"] += 1
        if g.get("adj") == "fail":
            st["failed"] += 1; continue
        if o["drop_adj"] and g.get("adj") in ("win", "draw", "len"):
            st["adj"] += 1; continue
        res = float(g["result_white"]); pl = g["plies"]
        if pl: keys.append(game_key(pl))
        cand = []
        for i in range(1, len(pl)):
            fen, wsc, uci, cap, chk = pl[i]
            st["plies"] += 1
            if pl[i - 1][4] or ((cap or chk) and not o["keep_noisy"]):          # in check / noisy move (--keep-noisy keeps the noisy ones, they are resolved below)
                continue
            if abs(wsc) >= o["max_cp"] or npieces(fen) < o["min_pieces"]:
                continue
            cand.append(i)
        if o.get("phase_count"):                                                    # the first pass of --phase-balance
            for i in cand: count[fen_phase(pl[i][0])] += 1
            continue
        if o.get("phase_keep"):
            k = len(cand); cand = [i for i in cand if phase_kept(pl[i][0], o)]; st["phase_cut"] = st.get("phase_cut", 0) + k - len(cand)
        if o["per_game"] and len(cand) > o["per_game"]:
            cand = sorted(random.Random(o["seed"] * 1000003 + base_group + gi).sample(cand, o["per_game"]))
        for i in cand:
            fen = pl[i][0]
            noisy = bool(pl[i][3] or pl[i][4])
            if o["qsearch"] or (o["keep_noisy"] and noisy):
                import chess
                b = qsearch_leaf(chess.Board(fen))
                if not usable_leaf(b, o["min_pieces"]):
                    st["leaf_dropped"] = st.get("leaf_dropped", 0) + 1; continue
                fen = b.fen()
                if noisy: st["noisy_resolved"] = st.get("noisy_resolved", 0) + 1
            if acc.add(fen, res, float(pl[i][1]), base_group + gi): st["kept"] += 1
            else: st["special"] += 1
    if ex: st["example"] = ex
    st["game_keys"] = keys
    if o.get("phase_count"): st = {"phases": count}
    return acc.arrays(), st


def work_epd(args):
    lines, base_group, o = args
    model.set_cfg(o["cfg"])
    acc = Acc(o.get("pawns", False), o.get("boards", False), o.get("ks2in", False)); st = dict(bad=0, small=0, kept=0, special=0); ex = {}; count = [0] * 25
    for li, line in enumerate(lines):
        f = line.split(None, 4)
        if len(f) < 4:
            st["bad"] += 1; ex.setdefault("no label", line); continue
        fen = " ".join(f[:4])
        y = parse_label(f[4] if len(f) > 4 else "")             # text after the 4th field
        if y is None:
            st["bad"] += 1; ex.setdefault("no label", line); continue
        fault = fen_fault(fen)
        if fault:
            st["bad_fen"] = st.get("bad_fen", 0) + 1; ex.setdefault(fault, line); continue
        try:
            wtm = f[1] == "w"
            if o["stm"] and not wtm: y = 1.0 - y
            if npieces(fen) < o["min_pieces"]:
                st["small"] += 1; continue
            if o["filter_check"] or o["qsearch"]:
                import chess
                b = chess.Board(fen + " 0 1")
                if o["filter_check"] and b.is_check():
                    st["in_check"] = st.get("in_check", 0) + 1; continue
            if o.get("phase_count"):
                count[fen_phase(fen)] += 1; continue
            if o.get("phase_keep") and not phase_kept(fen, o):
                st["phase_cut"] = st.get("phase_cut", 0) + 1; continue
            if o["qsearch"]:
                b = qsearch_leaf(b)
                if not usable_leaf(b, o["min_pieces"]):
                    st["leaf_dropped"] = st.get("leaf_dropped", 0) + 1; continue
                fen = b.fen()
            grp = base_group + li
            if len(f) > 4 and "game=" in f[4]:
                tag = f[4].split("game=", 1)[1].split()[0]
                grp = (1 << 62) | (int.from_bytes(hashlib.blake2b(tag.encode(), digest_size=8).digest(), "little") >> 2)
            if acc.add(fen, y, float("nan"), grp): st["kept"] += 1
            else: st["special"] += 1
        except (ValueError, KeyError, IndexError):
            st["bad"] += 1
    if ex: st["example"] = ex
    if o.get("phase_count"): st = {"phases": count}
    return acc.arrays(), st


def fixed_stamp(asm=None):
    """a hash of what the stored offsets and scale factors depend on besides the switches: the model code and src/eval.asm without the values that
    tune.py moves.  tune.py refuses a set with another hash"""
    src = open(asm or model.ASM).read()
    a, b = src.index("pst_mg:"), src.index("evp_end:"); c, d = src.index("\nppv:", b), src.index("ppv_end:", b)
    src = src[:a] + src[b:c] + src[d:]
    src = re.sub(r"(?m)^(%define (?:BP_MG|BP_EG|TEMPO)\s+)-?\d+", r"\1", src)
    src = re.sub(r"\s*;.*", "", src)                                     # comments (apply_params.py adds one)
    h = hashlib.sha1(src.encode()); here = os.path.dirname(os.path.abspath(__file__))
    for f in ("model.py", "ks2.py"):
        h.update(stamp_code(open(os.path.join(here, f), encoding="utf-8").read()).encode())
    return h.hexdigest()


def stamp_code(text):
    """Python code without comments, docstrings, empty lines and the line of K_TUNE: no stored value depends on them"""
    L = io.StringIO(re.sub(r"(?m)^K_TUNE = .*\n", "", text)).readlines(); cut = []; start = True
    for t in tokenize.generate_tokens(iter(L).__next__):
        if t.type == tokenize.COMMENT or (t.type == tokenize.STRING and start): cut.append((t.start, t.end))
        if t.type not in (tokenize.COMMENT, tokenize.NL): start = t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)
    for (r, c), (r2, c2) in reversed(cut):
        L[r - 1:r2] = [L[r - 1][:c] + L[r2 - 1][c2:]]
    return "\n".join(x.rstrip() for x in "".join(L).split("\n") if x.strip())


def code_stamp():
    """a hash of everything the features of a position depend on besides the switches and the options: this script, the model and the source"""
    h = hashlib.sha1()
    here = os.path.dirname(os.path.abspath(__file__))
    for f in (os.path.join(here, "extract.py"), os.path.join(here, "model.py"), os.path.join(here, "ks2.py"), model.ASM, os.path.join(os.path.dirname(model.ASM), "p1_data.asm")):
        try:
            h.update(open(f, "rb").read())
        except OSError:
            pass
    return h.hexdigest()


def cache_key(files, *options):
    """what the reduced positions of fit_init.py / fit_scale.py (--cache) depend on: the source, files (the fit script and its input) and the options"""
    h = hashlib.sha1((code_stamp() + repr(options)).encode())
    for f in files:
        st = os.stat(f); h.update(f"{os.path.abspath(f)} {st.st_size} {st.st_mtime_ns}".encode())
    return h.hexdigest()


def work_epd_cached(args):
    """work_epd with a cache per chunk (--cache-dir), keyed by the lines, the options that change the features and code_stamp.  The groups are stored
    from 0 on, so the chunk fits any place in the sources"""
    lines, base_group, o, cdir, stamp = args
    h = hashlib.sha1(stamp.encode())
    h.update(repr(sorted((k, o[k]) for k in ("cfg", "min_pieces", "stm", "qsearch", "filter_check"))).encode())
    if o.get("pawns"):
        h.update(b"pawns")
    if o.get("boards"):
        h.update(b"boards")
    if o.get("ks2in"):
        h.update(b"ks2in")
    if o.get("phase_keep"):
        h.update(repr((o["phase_keep"], o["seed"])).encode())
    for ln in lines:
        h.update(ln.encode("utf-8", "replace")); h.update(b"\n")
    fn = os.path.join(cdir, h.hexdigest() + ".npz")
    arr = None
    if os.path.exists(fn):
        try:
            z = np.load(fn)
            arr = {k: z[k] for k in z.files if k != "_stats"}; st = json.loads(str(z["_stats"][0]))
        except Exception:
            arr = None                                              # a damaged file (interrupted write): compute again
    if arr is None:
        arr, st = work_epd((lines, 0, o))
        tmp = fn + f".{os.getpid()}.tmp.npz"
        np.savez(tmp, _stats=np.array([json.dumps(st)]), **arr)
        os.replace(tmp, fn)
    g = arr["group"]
    arr["group"] = np.where(g < (1 << 62), g + base_group, g)         # "game=" tags are hashed (bit 62 set), the others number the lines
    return arr, st


def chunks(path, size, limit):
    buf = []; n = 0
    with open_text(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"): continue
            buf.append(line); n += 1
            if len(buf) >= size:
                yield buf; buf = []
            if limit and n >= limit: break
    if buf: yield buf


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out"); ap.add_argument("inputs", nargs="*")
    ap.add_argument("--sources", default="", help="csv: path,wdl_from_side_to_move(0/1),limit   (limit = input lines: games for .jsonl, positions for EPD)")
    ap.add_argument("--stm-wdl", action="store_true"); ap.add_argument("--limit", type=int, default=0, help="first N input LINES of every file (jsonl: N games; EPD: N positions)")
    ap.add_argument("--min-pieces", type=int, default=6); ap.add_argument("--max-cp", type=int, default=3000, help="game files: |score| below N")
    ap.add_argument("--per-game", type=int, default=0, help="game files: keep at most N random positions per game (0 = all)")
    ap.add_argument("--phase-balance", type=float, default=0.0, metavar="F", help="keep the share F (0..1) of the positions so that the phases come close to a fixed "
                    "distribution with more middlegames; before --per-game.  0 = off")
    ap.add_argument("--drop-adjudicated", action="store_true", help="game files: only games that were played to their end")
    ap.add_argument("--seed", type=int, default=1); ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--switches", default="", help="evaluation switches of the engine to be tuned, e.g. EV_SPACE=1,EV_KZONE=0 (default: the defaults of "
                    "the source; must match the build that the tuned values go into)")
    ap.add_argument("--compress", action="store_true")
    ap.add_argument("--cache-dir", default="", help="position files: keep the features of every chunk of 20000 lines in this directory (keyed by the lines, the "
                    "options and the code), so that an interrupted run resumes")
    ap.add_argument("--qsearch", action="store_true", help="for data that is not quiet: play out the quiescence PV of every position (slow, python-chess)")
    ap.add_argument("--keep-noisy", action="store_true", help="game data: keep the positions where a capture or a check was played and play out their quiescence PV instead")
    ap.add_argument("--filter-in-check", action="store_true", help="position files: drop positions in check")
    ap.add_argument("--pawns", action="store_true", help="also store the pawn bitboards (wpawn / bpawn) and the source of each position for tuner/pp_report.py")
    ap.add_argument("--ks2-inputs", action="store_true", help="also store the inputs of the king safety core (ks2in, n x 46) for tuner/fit_ks2.py")
    ap.add_argument("--boards", action="store_true", help="also store all 12 piece bitboards (boards, n x 12); implies --pawns (tuner/cand_report.py)")
    a = ap.parse_args()
    if not 0 <= a.phase_balance < 1: raise SystemExit("--phase-balance: a number from 0 (off) to below 1")
    a.pawns = a.pawns or a.boards; a.out = out_file(a.out, ".npz")
    for x in a.switches.split(","):
        if x.strip() and not re.fullmatch(r"\w+(=[01])?", x.strip()): raise SystemExit(f"--switches: '{x.strip()}' is not NAME=0 or NAME=1")
    model.set_switches(a.switches)
    print(f"evaluation switches: {model.cfg_text()}")
    srcs = [(p, a.stm_wdl, a.limit) for p in a.inputs]
    if a.sources:
        need_files(a.sources)
        for ln in open_text(a.sources):
            ln = ln.strip()
            if not ln or ln.startswith("#"): continue
            c = [x.strip() for x in ln.split(",")]
            srcs.append((c[0], len(c) > 1 and c[1] == "1", int(c[2]) if len(c) > 2 else 0))
    if not srcs:
        raise SystemExit("no input files")
    need_files(*[p for p, _, _ in srcs])
    t0 = time.time(); parts = []; tot = {}; keys = []
    stamp = code_stamp() if a.cache_dir else ""
    count = np.zeros(25); keep = None

    def options(path, stm):
        is_games = re.search(r"\.jsonl?(\.gz)?$", path) is not None
        return is_games, dict(cfg=model.cfg_mask(), min_pieces=a.min_pieces, max_cp=a.max_cp, per_game=a.per_game, drop_adj=a.drop_adjudicated, seed=a.seed, stm=stm,
                              qsearch=a.qsearch, filter_check=a.filter_in_check, keep_noisy=a.keep_noisy, pawns=a.pawns, boards=a.boards, ks2in=a.ks2_inputs)
    with Pool(max(1, a.workers)) as pool:
        if a.phase_balance:                                             # first pass: the phases of the positions that pass the filters, without their features
            for path, stm, limit in srcs:
                is_games, o = options(path, stm); o["phase_count"] = True
                jobs = [(ch, 0, o) for ch in chunks(path, 400 if is_games else 20000, limit)]
                for _, st in pool.imap(work_games if is_games else work_epd, jobs): count += st["phases"]
            keep = phase_shares(count, a.phase_balance).tolist()
            print(f"--phase-balance {a.phase_balance:g}: {int(count.sum())} positions counted  [{time.time() - t0:.0f}s]", flush=True)
        base = 0
        for si, (path, stm, limit) in enumerate(srcs):
            is_games, o = options(path, stm); o["phase_keep"] = keep
            jobs = []
            for ch in chunks(path, 400 if is_games else 20000, limit):
                jobs.append((ch, base, o)); base += len(ch)
            fn = work_games if is_games else work_epd
            if a.cache_dir and not is_games:
                os.makedirs(a.cache_dir, exist_ok=True)
                jobs = [(ch, b, o, a.cache_dir, stamp) for ch, b, o in jobs]; fn = work_epd_cached
            n = lost = 0; ex = {}
            for arr, st in pool.imap(fn, jobs):
                keys += st.pop("game_keys", [])
                ex = {**st.pop("example", {}), **ex}; lost += st.get("bad", 0) + st.get("bad_fen", 0)
                if a.pawns:
                    arr["src"] = np.full(len(arr["y"]), si, np.uint16)      # the source of each position, for per-source reports
                parts.append(arr); n += len(arr["y"])
                for k, v in st.items(): tot[k] = tot.get(k, 0) + v
            print(f"{path}: {n} positions  [{time.time() - t0:.0f}s]", flush=True)
            if lost:
                print(f"{'WARNING' if lost > 0.01 * sum(len(j[0]) for j in jobs) else 'note'}: {path}: {lost} lines left out"
                      + "".join(f"\n   {k}: {v[:110]!a}" for k, v in ex.items()), flush=True)
    again = len(keys) - len(set(keys))
    if again:
        print(f"{'WARNING' if again > 0.01 * len(keys) else 'note'}: {again} of {len(keys)} games repeat another game (the same start and moves): they add nothing, and one of "
              "them can be a training game and the other a validation game.  Play data with fixed nodes with gen_data.py --nodes or match.py --single", flush=True)
    if not parts or not any(len(p["y"]) for p in parts):
        raise SystemExit("no usable position in the input files (nothing written)")
    cat = {k: np.concatenate([p.pop(k) for p in parts]) for k in list(parts[0])}     # pop: no array is held twice
    N0 = len(cat["y"])
    # merge duplicate positions: the first occurrence's features are kept, label / cp are averaged over the duplicates
    uniq, first_idx, inv = np.unique(cat["hash"], return_index=True, return_inverse=True)
    cnt = np.bincount(inv).astype(np.float64)
    ymean = np.bincount(inv, weights=cat["y"].astype(np.float64)) / cnt
    cpv = cat["cp"].astype(np.float64); okc = ~np.isnan(cpv)
    cpn = np.bincount(inv, weights=okc.astype(np.float64))
    cpmean = np.where(cpn > 0, np.bincount(inv, weights=np.where(okc, cpv, 0.0)) / np.maximum(cpn, 1), np.nan)
    order = np.argsort(first_idx)                                       # unique ids in order of first appearance
    first = first_idx[order]; y = ymean[order]; cp = cpmean[order]
    sel_len = cat["lens"][first]
    if len(first) < N0:
        keep = np.zeros(N0, bool); keep[first] = True; keep = np.repeat(keep, cat["lens"])                    # `first` is in ascending order
        idx = cat.pop("indices")[keep]; dat = cat.pop("data")[keep]
    else:
        idx, dat = cat["indices"], cat["data"]
    out = dict(indptr=np.concatenate([[0], np.cumsum(sel_len, dtype=np.int64)]), indices=idx, data=dat,
               phase=cat["phase"][first], stm=cat["stm"][first], y=y.astype(np.float32), cp=np.asarray(cp, np.float32),
               group=cat["group"][first], sf=cat["sf"][first], cfg=np.array([model.cfg_mask()], np.int64), stamp=np.array([fixed_stamp()]))
    if model.CFG.get("EV_KS2"):                                         # the EV_KS2 offset (mg, eg; White's view), outside the linear model
        out["ks2mg"] = cat["ks2mg"][first]; out["ks2eg"] = cat["ks2eg"][first]
    if model.CFG.get("EV_PAIRS") or model.CFG.get("EV_KZONE"):          # the EV_PAIRS + EV_KZONE offset (mg, eg; White's view), outside the linear model
        out["pmg"] = cat["pmg"][first]; out["peg"] = cat["peg"][first]
    if a.pawns:
        out["wpawn"] = cat["wpawn"][first]; out["bpawn"] = cat["bpawn"][first]
        if a.boards:
            out["boards"] = cat["boards"][first]
    if a.ks2_inputs:
        out["ks2in"] = cat["ks2in"][first]
    if a.pawns:
        out["src"] = cat["src"][first]; out["src_names"] = np.array([os.path.basename(p) for p, _, _ in srcs])
    (np.savez_compressed if a.compress else np.savez)(a.out, **out)
    N = len(out["y"])
    print(f"stats: {tot}")
    if a.phase_balance:
        print(phase_table((("all", count), ("in the set", np.bincount(np.minimum(out["phase"], 24), minlength=25)), ("target", PHASE_TARGET))))
    print(f"{N0} positions -> {N} after merging {N0 - N} duplicates; mean label {out['y'].mean():.3f}; mean non-zero features {out['indices'].size / max(N, 1):.1f}; "
          f"games/groups {len(np.unique(out['group']))}  -> {a.out}  [{time.time() - t0:.0f}s]")


if __name__ == "__main__":
    main()
