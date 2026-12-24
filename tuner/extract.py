#!/usr/bin/env python3
"""Labelled positions -> sparse feature dataset (.npz) for tune.py.

Inputs (any mix):
  * game files written by  tests/match.py --save-games g.jsonl   (one JSON game per line: every engine move as
    [fen, white-view cp, uci, is_capture, gives_check]; label = game result)
  * labelled position files, one position per line:  FEN + result marker, e.g.
        rnbqkbnr/... w KQkq - 0 1; [1.0]          (result in brackets: also [0.5] [0.0] [0.62])
        rnbqkbnr/... w KQkq - c9 "1-0";           (result as an EPD opcode: 1-0 / 1/2-1/2 / 0-1)
    --stm-wdl: the label is from the side-to-move's view (default: White's).
    An optional token game=NAME (tuner/resolve.py writes it) puts all positions with the same NAME into one group (one game for the
    train / validation split and the bootstrap); without it every position is its own group.
  * a sources file (csv):   --sources sources.csv   lines "path,wdl_from_side_to_move(0/1),limit"  (# = comment)

--limit N / the 3rd csv column count INPUT LINES per file, not positions:  a .jsonl file = N GAMES (each gives ~80 positions), an EPD file = N positions.
The first N lines are taken (no sampling): for an ordered file, shuffle it first.

usage: python3 tuner/extract.py OUT.npz  A.jsonl B.epd ...  [--sources s.csv] [--stm-wdl] [--limit N]
          [--min-pieces 6] [--max-cp 3000] [--per-game 0] [--drop-adjudicated] [--seed 1] [--workers N]

Filters for game data (quiet positions only, as the Texel method needs):
  * the side to move is not in check (= the previous move did not give check; the first recorded ply of a game is dropped)
  * the engine's chosen move is not a capture and gives no check;  games with an engine failure / flag fall (adj "fail") are dropped
  * |score| < --max-cp (mate scores out);  at least --min-pieces pieces on the board (kings included)
  * --qsearch: resolve each position to the end of its capture-only quiescence PV with the engine's own eval (for data that is not quiet); --filter-in-check for EPD files
  * duplicates (same placement + side + castling + e.p.) are merged, their labels averaged
  * --per-game N: keep N random positions per game (less correlated data; 0 = all)
Labelled EPD files are filtered only by --min-pieces unless asked (public labelled datasets are normally already quiet): --filter-in-check / --qsearch
need python-chess.  Positions of a special evaluation (outside the linear model) are left out of both kinds of input.

Stored per position: sparse (white - black) feature counts (piece-square entries, bishop pair, terms of the full evaluation), phase, side to move, label (White's view, 0 / 0.5 / 1), the engine's
white-view cp score (NaN for EPD data), a group id (a game, or a single position) used to split train / validation.
--pawns also stores the pawn bitboards of both sides (wpawn / bpawn, uint64, bit = rank * 8 + file, a1 = 0) and the source file of each position
(src, an index into src_names), for studies of pawn terms that are not in the model yet (tuner/pp_report.py); tune.py ignores them.
--boards stores all piece bitboards as well (boards, n x 12 uint64: White P N B R Q K, then Black P N B R Q K; the same bit order) and implies --pawns
(tuner/cand_report.py)."""
import argparse, hashlib, json, os, random, re, sys, time
from multiprocessing import Pool
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model

RES = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}
_Q = re.compile(r'"(1-0|0-1|1/2-1/2)"')
_R = re.compile(r"(?<![\w./-])(1-0|0-1|1/2-1/2)(?![\w./-])")
_B = re.compile(r"\[\s*(1(?:\.0+)?|0(?:\.\d+)?)\s*\]")
_N = re.compile(r"(?<![\w./-])(1\.0+|0\.\d+)(?![\w./-])")


def parse_label(rest):
    """label from the text after the 4th FEN field (or None).  Quoted / bare result, [x] or a bare decimal (0.5, 1.0, 0.62)."""
    m = _Q.search(rest) or _R.search(rest)
    if m:
        return RES[m.group(1)]
    m = _B.search(rest)
    if m:
        return float(m.group(1))
    m = _N.search(rest)
    return float(m.group(1)) if m else None


def key_hash(fen):
    f = fen.split()
    k = " ".join(f[:4])
    return int.from_bytes(hashlib.blake2b(k.encode(), digest_size=8).digest(), "little")


# ------------------------------------------------------------------------------------------------ qsearch (optional, needs python-chess)
_TAB = {}


def _tabs():
    """the tables of the CURRENT src/eval.asm (the quiescence search's static eval)"""
    if not _TAB:
        _TAB["t"] = model.load_tables()
    return _TAB["t"]


_PV = {1: 100, 2: 300, 3: 300, 4: 500, 5: 900, 6: 0}


def board_eval_stm(board):
    """static eval of a python-chess board, side-to-move view: the engine's eval (model.int_eval).  A position of a special evaluation
    (KQ-KR, KR-KB, bare king ...: model.int_eval gives None, it is outside the linear model) gets the plain material balance, so that the
    quiescence search still sees the captures there; such positions are never training positions anyway (fen_features marks them special)."""
    e = model.int_eval(board.fen(), _tabs())
    if e is None:
        e = sum(_PV[p.piece_type] * (1 if p.color == board.turn else -1) for p in board.piece_map().values())
    return e


def _qs(board, alpha, beta, ply, pv):
    """captures-only alpha-beta with stand pat and MVV-LVA ordering; pv = list of the best line (filled)"""
    stand = board_eval_stm(board)
    if stand >= beta or ply >= 40:
        return stand
    if stand > alpha:
        alpha = stand
    moves = list(board.generate_legal_captures())
    if not moves:
        return alpha
    def mvv(m):
        victim = _PV[1] if board.is_en_passant(m) else _PV[board.piece_at(m.to_square).piece_type]
        return (victim << 16) - _PV[board.piece_at(m.from_square).piece_type]
    moves.sort(key=mvv, reverse=True)
    best = alpha
    for m in moves:
        board.push(m); child = []
        sc = -_qs(board, -beta, -alpha, ply + 1, child)
        board.pop()
        if sc > best:
            best = sc
            if sc > alpha:
                alpha = sc; pv[:] = [m] + child
                if sc >= beta:
                    break
    return best


def qsearch_leaf(board):
    """the position at the end of the quiescence PV (used by --qsearch and --keep-noisy)"""
    pv = []
    _qs(board, -1 << 20, 1 << 20, 0, pv)
    for m in pv:
        board.push(m)
    return board


def usable_leaf(board, min_pieces):
    """the end of a quiescence PV is a new position: the last capture may give check, end the game or leave too few pieces"""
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


def work_games(args):
    lines, base_group, o = args
    model.set_cfg(o["cfg"])
    acc = Acc(o.get("pawns", False), o.get("boards", False), o.get("ks2in", False)); st = dict(games=0, failed=0, adj=0, plies=0, kept=0, special=0)
    for gi, line in enumerate(lines):
        try:
            g = json.loads(line)
        except ValueError:
            continue
        st["games"] += 1
        if g.get("adj") == "fail":
            st["failed"] += 1; continue
        if o["drop_adj"] and g.get("adj") in ("win", "draw"):
            st["adj"] += 1; continue
        res = float(g["result_white"]); pl = g["plies"]
        cand = []
        for i in range(1, len(pl)):
            fen, wsc, uci, cap, chk = pl[i]
            st["plies"] += 1
            if pl[i - 1][4] or ((cap or chk) and not o["keep_noisy"]):          # in check / noisy move (--keep-noisy keeps the noisy ones, they are resolved below)
                continue
            if abs(wsc) >= o["max_cp"] or npieces(fen) < o["min_pieces"]:
                continue
            cand.append(i)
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
    return acc.arrays(), st


def work_epd(args):
    lines, base_group, o = args
    model.set_cfg(o["cfg"])
    acc = Acc(o.get("pawns", False), o.get("boards", False), o.get("ks2in", False)); st = dict(bad=0, small=0, kept=0, special=0)
    for li, line in enumerate(lines):
        f = line.split(None, 4)
        if len(f) < 4:
            st["bad"] += 1; continue
        fen = " ".join(f[:4])
        y = parse_label(f[4] if len(f) > 4 else "")             # text after the 4th field
        if y is None:
            st["bad"] += 1; continue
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
    return acc.arrays(), st


def fixed_stamp(asm=model.ASM):
    """a hash of what the stored offsets and scale factors of a feature set depend on besides the switches: the model code and src/eval.asm without
    the tables and defaults that tune.py moves.  tune.py refuses a set whose stamp differs from the present source"""
    src = open(asm).read()
    a, b = src.index("pst_mg:"), src.index("evp_end:"); c, d = src.index("\nppv:", b), src.index("ppv_end:", b)
    src = src[:a] + src[b:c] + src[d:]
    src = re.sub(r"(?m)^(%define (?:BP_MG|BP_EG|TEMPO)\s+)-?\d+", r"\1", src)
    src = re.sub(r"\s*;.*", "", src)                                     # comments (apply_params.py adds one)
    h = hashlib.sha1(src.encode()); here = os.path.dirname(os.path.abspath(__file__))
    for f in ("model.py", "ks2.py"):
        h.update(stamp_code(open(os.path.join(here, f), encoding="utf-8").read()).encode())
    return h.hexdigest()


def stamp_code(text):
    """the model code without the line of K_TUNE: it follows every tune and no stored value depends on it"""
    return re.sub(r"(?m)^K_TUNE = .*\n", "", text)


def code_stamp():
    """a hash of everything the features of a position depend on besides the switches: the model code and the tables / pair table it reads"""
    h = hashlib.sha1()
    here = os.path.dirname(os.path.abspath(__file__))
    for f in (os.path.join(here, "model.py"), os.path.join(here, "ks2.py"), model.ASM, os.path.join(os.path.dirname(model.ASM), "p1_data.asm")):
        try:
            h.update(open(f, "rb").read())
        except OSError:
            pass
    return h.hexdigest()


def work_epd_cached(args):
    """work_epd with a per-chunk cache (--cache-dir): the chunk is keyed by its lines, the options that change the features and code_stamp, and
    stored with chunk-local group numbers (base 0), so another source order, another --limit or a re-run after an interruption reuses it"""
    lines, base_group, o, cdir, stamp = args
    h = hashlib.sha1(stamp.encode())
    h.update(repr(sorted((k, o[k]) for k in ("cfg", "min_pieces", "stm", "qsearch", "filter_check"))).encode())
    if o.get("pawns"):
        h.update(b"pawns")                                          # a chunk without the pawn bitboards keeps its old key
    if o.get("boards"):
        h.update(b"boards")
    if o.get("ks2in"):
        h.update(b"ks2in")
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
    with open(path, "r", errors="replace") as fh:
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
    ap.add_argument("--min-pieces", type=int, default=6); ap.add_argument("--max-cp", type=int, default=3000)
    ap.add_argument("--per-game", type=int, default=0); ap.add_argument("--drop-adjudicated", action="store_true")
    ap.add_argument("--seed", type=int, default=1); ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--switches", default="", help="evaluation switches of the engine to be tuned, e.g. EV_THREATS=1,EV_KING2=1 (default: the defaults of "
                    "src/eval.asm; must match the build that the tuned values go into)")
    ap.add_argument("--compress", action="store_true")
    ap.add_argument("--cache-dir", default="", help="EPD input: keep the features of every chunk of 20000 lines in this directory (keyed by the lines, the "
                    "switches and the model code), so that an interrupted run resumes, and sources that share chunks (a --limit that is a multiple of 20000, "
                    "another source order) are not extracted twice.  The output is the same as without it")
    ap.add_argument("--qsearch", action="store_true", help="resolve every position to the end of its quiescence PV (python-chess, a few hundred positions/s per core).  "
                    "Needed only for data that is NOT already quiet.  Uses the eval of src/eval.asm")
    ap.add_argument("--keep-noisy", action="store_true", help="game data: do not drop positions whose chosen move is a capture / check; resolve them with the capture-only quiescence search instead (python-chess).  "
                    "Keeping such hard positions can improve the tuned eval; default off (positions are dropped)")
    ap.add_argument("--filter-in-check", action="store_true", help="EPD data: drop positions where the side to move is in check (python-chess)")
    ap.add_argument("--pawns", action="store_true", help="also store the pawn bitboards (wpawn / bpawn) and the source of each position for tuner/pp_report.py")
    ap.add_argument("--ks2-inputs", action="store_true", help="also store the inputs of the king safety core (ks2in, n x 46) for tuner/fit_ks2.py")
    ap.add_argument("--boards", action="store_true", help="also store all 12 piece bitboards (boards, n x 12); implies --pawns (tuner/cand_report.py)")
    a = ap.parse_args()
    a.pawns = a.pawns or a.boards
    model.set_switches(a.switches)
    print(f"evaluation switches: {model.cfg_text()}")
    srcs = [(p, a.stm_wdl, a.limit) for p in a.inputs]
    if a.sources:
        for ln in open(a.sources):
            ln = ln.strip()
            if not ln or ln.startswith("#"): continue
            c = [x.strip() for x in ln.split(",")]
            srcs.append((c[0], len(c) > 1 and c[1] == "1", int(c[2]) if len(c) > 2 else 0))
    if not srcs:
        raise SystemExit("no input files")
    t0 = time.time(); parts = []; tot = {}
    stamp = code_stamp() if a.cache_dir else ""
    with Pool(a.workers) as pool:
        base = 0
        for si, (path, stm, limit) in enumerate(srcs):
            is_games = path.endswith(".jsonl") or path.endswith(".json")
            o = dict(cfg=model.cfg_mask(), min_pieces=a.min_pieces, max_cp=a.max_cp, per_game=a.per_game, drop_adj=a.drop_adjudicated, seed=a.seed, stm=stm,
                     qsearch=a.qsearch, filter_check=a.filter_in_check, keep_noisy=a.keep_noisy, pawns=a.pawns, boards=a.boards, ks2in=a.ks2_inputs)
            jobs = []
            for ch in chunks(path, 400 if is_games else 20000, limit):
                jobs.append((ch, base, o)); base += len(ch)
            fn = work_games if is_games else work_epd
            if a.cache_dir and not is_games:
                os.makedirs(a.cache_dir, exist_ok=True)
                jobs = [(ch, b, o, a.cache_dir, stamp) for ch, b, o in jobs]; fn = work_epd_cached
            n = 0
            for arr, st in pool.imap(fn, jobs):
                if a.pawns:
                    arr["src"] = np.full(len(arr["y"]), si, np.uint8)      # the source of each position, for per-source reports
                parts.append(arr); n += len(arr["y"])
                for k, v in st.items(): tot[k] = tot.get(k, 0) + v
            print(f"{path}: {n} positions  [{time.time() - t0:.0f}s]", flush=True)
    if not parts or not any(len(p["y"]) for p in parts):
        raise SystemExit("no usable position in the input files (nothing written)")
    cat = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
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
    offs = np.concatenate([[0], np.cumsum(cat["lens"], dtype=np.int64)])
    sel_len = cat["lens"][first]
    if len(first) < N0:
        idx = np.concatenate([cat["indices"][offs[i]:offs[i + 1]] for i in first])
        dat = np.concatenate([cat["data"][offs[i]:offs[i + 1]] for i in first])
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
    print(f"{N0} positions -> {N} after merging {N0 - N} duplicates; mean label {out['y'].mean():.3f}; mean non-zero features {out['indices'].size / max(N, 1):.1f}; "
          f"games/groups {len(np.unique(out['group']))}  -> {a.out}  [{time.time() - t0:.0f}s]")


if __name__ == "__main__":
    main()
