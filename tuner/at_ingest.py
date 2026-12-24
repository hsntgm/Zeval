#!/usr/bin/env python3
"""Read training data of any known kind into one form, for tuner/autotune.py.

usage: python3 tuner/at_ingest.py read OUTDIR PATH [PATH ..] [--workers N] [--max-games N]
       python3 tuner/at_ingest.py split SPEC.json
       python3 tuner/at_ingest.py clean SPEC.json
read   files, folders and archives (gz bz2 xz zst zip tar 7z, also inside each other).  The format is recognised by the content, never by the name:
         positions   FEN + result ("1-0", [0.5], | score | result, c9 / c2 / result= / wdl= / pgn= fields, a decimal), the "plain" text format (fen, move, score, ply, result, e)
         games       PGN, and the .jsonl of tests/match.py --save-games
       A file that is not clearly one of them is refused with the reason; nothing is guessed.  OUTDIR/sources.json lists every file.
       OUTDIR/sN.pos    FEN(4 fields) [label] game=HASH       White's view
       OUTDIR/sN.jsonl  one game per line, as tests/match.py writes it
split  the share of every source that is used, and its test positions (whole games)
clean  the final sets: resolved positions sorted, positions of the test set removed from the training set
Labels of the formats pgn= and plain are from the side to move and are turned.  Whether the labels of the others are White's is measured by at_inspect.py."""
import argparse, bz2, collections, gzip, hashlib, io, json, lzma, os, random, re, shutil, subprocess, sys, tarfile, tempfile, zipfile, zlib
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import extract                                                              # noqa: E402

BLOCK = 1 << 21                         # characters of text per piece of work
DEPTH = 5                               # layers of archives inside archives
SKIP_PLIES = 16                         # PGN: opening moves of a game from the start position that are left out
MIN_PIECES = 6
STM = ("pgn=", "plain")                 # formats whose result is that of the side to move
TEXT = ("result text", "PGN", "match.py games")          # results by name: they cannot be from the side to move
GAME = re.compile(r"\bgame=(\S+)")
RESULT = re.compile(r"\bresult=(\S+)")


class Refuse(Exception):
    """the file is not used; the text says why"""


# ---------------------------------------------------------------------------------------------------------------- archives
class Front(io.RawIOBase):
    """a byte stream whose beginning (.head) can be looked at; counts and hashes what is read"""
    def __init__(self, f, n=1 << 16):
        self.f = f; self.head = b""; self.at = 0; self.sha = hashlib.sha256(); self.size = 0
        while len(self.head) < n:
            d = f.read(n - len(self.head))
            if not d: break
            self.head += d

    def readable(self): return True

    def readinto(self, b):
        d = self.head[self.at:self.at + len(b)] if self.at < len(self.head) else self.f.read(len(b))
        if self.at < len(self.head): self.at += len(d)
        b[:len(d)] = d; self.sha.update(d); self.size += len(d); return len(d)


def zst(f):
    try:
        import zstandard
        return zstandard.ZstdDecompressor().stream_reader(f, read_across_frames=True)
    except ImportError: pass
    try:
        from compression import zstd
        return zstd.open(f)
    except ImportError: raise Refuse("zst archive: pip install zstandard, or unpack it")


def seven(path, tmp):
    """unpack a .7z into tmp"""
    exe = shutil.which("7z") or shutil.which("7za") or shutil.which("7zz") or next((p for p in (r"C:\Program Files\7-Zip\7z.exe",) if os.path.isfile(p)), None)
    if exe:
        if subprocess.run([exe, "x", "-y", "-p", "-o" + tmp, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            raise Refuse("7z archive: 7z cannot unpack it")
        return
    try: import py7zr
    except ImportError: raise Refuse("7z archive: pip install py7zr, or unpack it")
    with py7zr.SevenZipFile(path) as z: z.extractall(tmp)


def members(name, f, tmp, depth=0):
    """(name, Front) of every file inside f, f itself when it is no archive.  Nothing is unpacked to a path from the archive.  An error of an archive
    comes as (name, exception)"""
    try:
        s = Front(f); h = s.head
        if depth > DEPTH: raise Refuse("too many archives inside each other")
        if h[:2] == b"\x1f\x8b": yield from members(name, gzip.GzipFile(fileobj=io.BufferedReader(s)), tmp, depth + 1)
        elif h[:3] == b"BZh": yield from members(name, bz2.BZ2File(io.BufferedReader(s)), tmp, depth + 1)
        elif h[:6] == b"\xfd7zXZ\0": yield from members(name, lzma.LZMAFile(io.BufferedReader(s)), tmp, depth + 1)
        elif h[:4] == b"\x28\xb5\x2f\xfd": yield from members(name, zst(io.BufferedReader(s)), tmp, depth + 1)
        elif h[257:262] == b"ustar":
            with tarfile.open(fileobj=io.BufferedReader(s), mode="r|") as t:
                for m in t:
                    if m.isfile(): yield from members(f"{name}/{m.name}", t.extractfile(m), tmp, depth + 1)
        elif h[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"7z\xbc\xaf"):
            with tempfile.TemporaryDirectory(dir=tmp) as d:                          # both need a file they can jump in
                p = os.path.join(d, "a")
                with open(p, "wb") as o: shutil.copyfileobj(io.BufferedReader(s), o, 1 << 20)
                if h[:2] == b"7z":
                    q = os.path.join(d, "x"); os.mkdir(q); seven(p, q)
                    for r in walk([q]):
                        with open(r, "rb") as g: yield from members(f"{name}/{os.path.relpath(r, q)}", g, tmp, depth + 1)
                else:
                    with zipfile.ZipFile(p) as z:
                        for m in z.infolist():
                            if m.is_dir(): continue
                            if m.flag_bits & 1: yield f"{name}/{m.filename}", Refuse("the archive has a password")
                            else:
                                with z.open(m) as g: yield from members(f"{name}/{m.filename}", g, tmp, depth + 1)
        else: yield name, s
    except Refuse as e: yield name, e
    except (EOFError, OSError, RuntimeError, NotImplementedError, zlib.error, lzma.LZMAError, tarfile.TarError, zipfile.BadZipFile) as e:
        yield name, Refuse(f"broken archive ({type(e).__name__}: {e})")


def walk(paths):
    """the files of the paths, folders in the order of their names; hidden files are left out"""
    for p in paths:
        if os.path.isdir(p): yield from walk(os.path.join(p, x) for x in sorted(os.listdir(p)) if not x.startswith("."))
        else: yield p


def blocks(s):
    """the lines of a text stream in pieces of about BLOCK characters"""
    h = s.head; enc = "utf-16" if h[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    t = io.TextIOWrapper(io.BufferedReader(s, 1 << 20), encoding=enc, errors="replace"); rest = ""
    while True:
        d = t.read(BLOCK)
        if not d: break
        a, sep, b = (rest + d).rpartition("\n")
        if sep: yield a.split("\n")
        rest = b
        if len(rest) > 64 * BLOCK: raise Refuse("a line of more than 100 million characters")
    if rest: yield [rest]


# ---------------------------------------------------------------------------------------------------------------- formats
def label_kind(rest):
    """(format, label) of the text after the 4th FEN field; the order of extract.parse_label, with the name of the rule.  (None, None): no result"""
    t = extract._NAME.sub(" ", rest)
    m = extract._Q.search(t) or extract._R.search(t)
    if m: return "result text", extract.RES[m.group(1)]
    m = RESULT.search(t)
    if m:
        y = extract._V.fullmatch(m.group(1).rstrip(";")); return ("result=", float(y.group(1))) if y else (None, None)
    y = extract.parse_label(rest)
    if y is None: return None, None
    if extract._B.search(t): return "[x]", y
    if "|" in t: return "| score | x", y
    got = {k for k, v in extract._F.findall(t) if extract._V.fullmatch(v)}
    for k in ("wdl", "pgn", "c9", "c2", "c0"):
        if k in got: return k + "=" if k in ("wdl", "pgn") else k, y
    return "decimal", y


def line_kind(line):
    """(format or None, label, fields): None = a position without a result; fields None = no position"""
    f = line.split(None, 4)
    if len(f) < 4 or f[1] not in ("w", "b") or f[0].count("/") != 7 or f[0].upper().count("K") < 1: return None, None, None
    k, y = label_kind(f[4]) if len(f) > 4 else (None, None)
    return k, y, f


def recognise(head, lines):
    """the format of a text file from its first bytes and lines"""
    if not head: raise Refuse("empty")
    if head[:2] not in (b"\xff\xfe", b"\xfe\xff") and (b"\0" in head or sum(c < 9 or 13 < c < 32 for c in head) > len(head) // 50):
        raise Refuse("binary data (binpack, .bin, .data, ...): convert it to text (plain, or FEN | score | result)")
    L = [x.strip() for x in lines if x.strip()]
    if not L: raise Refuse("empty")
    if len(L) > 2000: L = L[:500] + random.Random(1).sample(L[500:], 1500)
    n = len(L)
    if sum(x[0] == "{" for x in L) > n // 2: return "match.py games"
    if any(re.match(r"\[(Event|White|Result) \"", x) for x in L[:40]): return "PGN"
    if sum(x == "e" or re.match(r"(fen|move|score|ply|result) \S", x) is not None for x in L) > 0.9 * n: return "plain"
    K = [(line_kind(x), x) for x in L]; pos = [(k[0], x) for k, x in K if k[2]]
    if len(pos) < 0.5 * n: raise Refuse("no training data" if not pos else f"only {len(pos)} of {n} lines are positions, e.g. {next(x for k, x in K if not k[2])[:80]!a}")
    c = collections.Counter(k for k, _ in pos); top, m = c.most_common(1)[0]; ex = {k: x for k, x in reversed(pos)}
    if top is None: raise Refuse(f"positions without a game result (evaluations cannot be used), e.g. {ex[None][:110]!a}")
    other = [k for k in c if k not in (None, top) and c[k] > 0.01 * n]
    if other: raise Refuse(f"two formats in one file: {ex[top][:100]!a} and {ex[other[0]][:100]!a}")
    return top


def tag_hash(*a):
    return hashlib.blake2b("|".join(map(str, a)).encode(), digest_size=8).hexdigest()


def pos_line(st, ex, out, fen, y, tag, line):
    """check one position and add it; counts in st"""
    import chess
    fault = extract.fen_fault(fen, False)
    if fault: st["drop " + fault] += 1; ex.setdefault(fault, line[:160]); return
    f = fen.split(); b = chess.Board(f"{f[0]} {f[1]} {f[2]} - 0 1")
    if b.was_into_check(): st["drop king can be taken"] += 1; ex.setdefault("king can be taken", line[:160]); return
    n = chess.popcount(b.occupied)
    if n < MIN_PIECES: st[f"drop fewer than {MIN_PIECES} pieces"] += 1; return
    if not any(b.generate_legal_moves()): st["drop game over"] += 1; return
    st["kept"] += 1; st["check"] += b.is_check(); st["black"] += f[1] == "b"; st[f"pieces {min(n, 31) // 8}"] += 1
    s = f"{y:.4f}"; st["label " + ("1" if y == 1 else "0.5" if y == 0.5 else "0" if y == 0 else "other")] += 1
    out.append((" ".join(f[:4]), s, tag))


def work_pos(a):
    """lines of positions -> (text, counts, examples, labels seen, games seen)"""
    lines, kind, src, no = a; st = collections.Counter(); ex = {}; out = []; ids = set()
    for i, l in enumerate(lines):
        if not l.strip(): continue
        st["lines"] += 1; k, y, f = line_kind(l)
        if f is None: st["drop no position"] += 1; ex.setdefault("no position", l[:160]); continue
        if k != kind: st["drop no label"] += 1; ex.setdefault("no label", l[:160]); continue
        if kind in STM and f[1] == "b": y = 1 - y
        g = GAME.search(f[4]); t = tag_hash(src, g.group(1)) if g else tag_hash(src, no, i)
        if g: ids.add(t)
        pos_line(st, ex, out, " ".join(f[:4]), y, t, l)
    return "".join(f"{a} [{b}] game={c}\n" for a, b, c in out), st, ex, {b for _, b, _ in out}, ids


def work_plain(a):
    """records of the plain format; a new game starts where ply does not grow"""
    lines, kind, src, no = a; st = collections.Counter(); ex = {}; out = []; ids = set(); r = {}; game = 0; last = -1
    for l in lines:
        t = l.split(None, 1)
        if not t: continue
        if t[0] != "e": r[t[0]] = t[1].strip() if len(t) > 1 else ""; continue
        st["lines"] += 1; y = {"1": 1.0, "0": 0.5, "-1": 0.0}.get(r.get("result")); fen = r.get("fen", "")
        ply = int(r["ply"]) if r.get("ply", "").isdigit() else -1
        if ply <= last or ply < 0: game += 1
        last = ply
        if y is None or len(fen.split()) < 4: st["drop no label"] += 1; ex.setdefault("no label", str(r)[:160])
        else:
            if fen.split()[1] == "b": y = 1 - y
            h = tag_hash(src, no, game); ids.add(h); pos_line(st, ex, out, fen, y, h, fen)
        r = {}
    return "".join(f"{a} [{b}] game={c}\n" for a, b, c in out), st, ex, {b for _, b, _ in out}, ids


def work_jsonl(a):
    lines, kind, src, no = a; st = collections.Counter(); ex = {}; out = []
    for l in lines:
        if not l.strip(): continue
        st["lines"] += 1
        try: g = json.loads(l)
        except ValueError: g = None
        if not isinstance(g, dict) or not isinstance(g.get("plies"), list) or g.get("result_white") not in (0, 0.5, 1):
            st["drop no game of tests/match.py"] += 1; ex.setdefault("no game of tests/match.py", l[:160]); continue
        if g.get("adj") == "fail": st["drop engine failure"] += 1; continue
        add_game(st, out, g, l.strip())
    return out, st, ex, set(), set()


def add_game(st, out, g, text):
    """the game with its key (start and moves): read_one keeps a game once"""
    if len(g["plies"]) < 20: st["drop shorter than 20 plies"] += 1; return
    y = g["result_white"]; out.append((extract.game_key(g["plies"]), "1" if y == 1 else "0.5" if y == 0.5 else "0", len(g["plies"]), text))


def new_games(rows, st, known):
    """the text of the games that no file had before.  Both games of a pair with fixed nodes are the same game: one of them could be a training and the
    other a test game"""
    out = []
    for key, y, n, text in rows:
        if key in known: st["drop repeats another game"] += 1; continue
        known.add(key); st["kept"] += 1; st["plies"] += n; st["label " + y] += 1; out.append(text + "\n")
    return "".join(out)


def work_pgn(a):
    """PGN games -> the records of tests/match.py (score 0: a PGN has none that can be trusted)"""
    import chess, chess.pgn, logging
    logging.getLogger("chess.pgn").setLevel(logging.CRITICAL)
    games, kind, src, no = a; st = collections.Counter(); ex = {}; out = []
    for text in games:
        st["lines"] += 1; g = chess.pgn.read_game(io.StringIO(text))
        if g is None: st["drop no game"] += 1; continue
        h = g.headers; y = extract.RES.get(h.get("Result")); why = None; end = h.get("Termination", "").lower()
        if y is None: why = "no result"
        elif h.get("Variant", "Standard").lower() not in ("standard", "chess", "normal", "from position"): why = "variant"
        elif any(x in end for x in ("time forfeit", "abandon", "unterminated", "illegal", "disconnect", "stall", "crash", "infraction")): why = "time loss or abandoned"
        elif g.errors: why = "illegal move"; ex.setdefault(why, str(g.errors[0])[:160])
        if why is None:
            b = g.board()
            if extract.fen_fault(b.fen()): why = "start position"
        if why: st["drop " + why] += 1; continue
        P = []
        for m in g.mainline_moves():
            cap = b.is_capture(m); fen = b.fen(); chk = b.gives_check(m); P.append([fen, 0, m.uci(), int(cap), int(chk)]); b.push(m)
        if "FEN" not in h: P = P[SKIP_PLIES:]
        r = {"opening": P[0][0] if P else "", "adj": "", "plies": P, "result_white": y}
        add_game(st, out, r, json.dumps(r, separators=(",", ":")))
    return out, st, ex, set(), set()


def pieces(bl, kind, max_games):
    """the blocks of a file cut at the borders of its records"""
    if kind not in ("PGN", "plain"): yield from bl; return
    cur = []; n = 0
    if kind == "plain":
        for lines in bl:
            cur += lines; k = next((i for i in range(len(cur) - 1, -1, -1) if cur[i].strip() == "e"), -1)
            if k >= 0: yield cur[:k + 1]; cur = cur[k + 1:]
        return
    games = []; body = False
    for lines in bl:
        for l in lines:
            if l.startswith("[") and body:                                     # a tag after the moves: the next game
                games.append("\n".join(cur)); cur = []; body = False; n += 1
                if len(games) >= 200: yield games; games = []
                if n >= max_games: return
            elif l.strip() and not l.startswith("["): body = True
            cur.append(l)
    if body: games.append("\n".join(cur))
    if games: yield games


def ahead(pool, fn, items, n):
    """pool.imap with at most n pieces waiting (imap would read the whole file into memory)"""
    q = collections.deque()
    for x in items:
        q.append(pool.apply_async(fn, (x,)))
        if len(q) >= n: yield q.popleft().get()
    while q: yield q.popleft().get()


def read_one(name, s, no, out, pool, workers, max_games, known):
    """read one file; the record for sources.json.  known: the keys of the games of the files before"""
    r = {"name": name, "id": f"s{no}"}; path = None
    try:
        if isinstance(s, Refuse): raise s
        bl = blocks(s); first = next(bl, [])
        kind = r["format"] = recognise(s.head, first)
        games = kind in ("PGN", "match.py games"); fn = {"PGN": work_pgn, "plain": work_plain, "match.py games": work_jsonl}.get(kind, work_pos)
        path = os.path.join(out, r["id"] + (".jsonl" if games else ".pos")); st = collections.Counter(); ex = {}; ys = set(); ids = set(); thin = False
        def all_blocks():
            yield first
            yield from bl
        with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            work = ((x, kind, name, i) for i, x in enumerate(pieces(all_blocks(), kind, max_games)))
            for text, c, e, y, g in ahead(pool, fn, work, 3 * workers):
                st.update(c); f.write(new_games(text, st, known) if games else text); ex = {**e, **ex}; ys |= y; ids |= {x for x in g if not thin or int(x[-2:], 16) < 4}
                if not thin and len(ids) > 500000: thin = True; ids = {x for x in ids if int(x[-2:], 16) < 4}          # an estimate from 1 of 64 is enough
                if shutil.disk_usage(out).free < 2 << 30: raise SystemExit("the disk is almost full")
        os.replace(path + ".tmp", path); n = st["lines"]; bad = sum(v for k, v in st.items() if k in ("drop no position", "drop no label", "drop no game of tests/match.py"))
        r.update(path=os.path.basename(path), games_file=games, sha256=s.sha.hexdigest(), bytes=s.size, lines=n, kept=st["kept"], counts=dict(st), examples=ex, bad=bad,
                 games=st["kept"] if games else len(ids) * (64 if thin else 1), labels=len(ys), stm_format=kind in STM, text_result=kind in TEXT)
        if kind == "PGN" and n >= max_games: r["note"] = f"only the first {n} games are read (--max-games)"
        if bad > 0.1 * max(n, 1): raise Refuse(f"{bad} of {n} lines cannot be read, e.g. {next(iter(ex.values()), '')[:110]!a}")
        if not st["kept"]: raise Refuse("no usable " + ("game" if games else "position") + ": " + ", ".join(f"{k[5:]} {v}" for k, v in st.items() if k.startswith("drop")))
        r["soft"] = not games and st["label other"] > 0.05 * st["kept"]
    except (Refuse, EOFError, OSError, RuntimeError, zlib.error, lzma.LZMAError, zipfile.BadZipFile) as e:
        if isinstance(e, OSError) and e.errno == 28: raise SystemExit("the disk is full")
        r["refused"] = str(e) if isinstance(e, Refuse) else f"broken file ({type(e).__name__}: {e})"
        for p in (path, (path or "") + ".tmp"):
            if p and os.path.exists(p): os.remove(p)
    return r


def read(a):
    os.makedirs(a.out, exist_ok=True); src = []; seen = {}; known = set()
    with Pool(max(1, a.workers)) as pool:
        for p in walk(a.paths):
            with open(p, "rb") as f:
                for name, s in members(os.path.basename(p), f, a.out):
                    if any(x.startswith((".", "__MACOSX")) and x != ".." for x in name.split("/")): continue
                    r = read_one(name, s, len(src) + 1, a.out, pool, max(1, a.workers), a.max_games, known)
                    if "refused" not in r and r["sha256"] in seen:
                        os.remove(os.path.join(a.out, r["path"])); r["refused"] = f"the same content as {seen[r['sha256']]}"
                    elif "refused" not in r: seen[r["sha256"]] = name
                    src.append(r)
                    print(f"{name}: " + (f"NOT USED: {r['refused']}" if "refused" in r else f"{r['format']}, {r['kept']} {'games' if r['games_file'] else 'positions'} of {r['lines']}"), flush=True)
    with open(os.path.join(a.out, "sources.json"), "w", encoding="utf-8") as f: json.dump(src, f, indent=1)


# ---------------------------------------------------------------------------------------------------------------- the sets
def share(salt, text):
    """a reproducible number in 0 .. 1 for a game or a position"""
    return int.from_bytes(hashlib.blake2b(f"{salt}|{text}".encode(), digest_size=4).digest(), "little") / 2 ** 32


def split(a):
    """SPEC: {out, seed, test, sources: [{id, path, games_file, ids, flip, keep_games, keep_pos}]} -> out/ID.train, out/ID.test"""
    with open(a.spec, encoding="utf-8") as f: S = json.load(f)
    seed = S["seed"]; os.makedirs(S["out"], exist_ok=True); res = {}
    for s in S["sources"]:
        ext = ".jsonl" if s["games_file"] else ".epd"; n = [0, 0]; o = [os.path.join(S["out"], s["id"] + x + ext) for x in (".train", ".test")]
        with open(s["path"], encoding="utf-8") as f, open(o[0], "w", encoding="utf-8", newline="\n") as tr, open(o[1], "w", encoding="utf-8", newline="\n") as te:
            for l in f:
                if s["games_file"]: key = l
                else:
                    fen, _, r = l.partition(" ["); y, _, g = r.partition("] game="); key = g if s["ids"] else fen
                    if s["keep_pos"] < 1 and share(f"p{seed}", fen) >= s["keep_pos"]: continue
                    if s["flip"] and fen.split(" ", 2)[1] == "b": l = f"{fen} [{1 - float(y):.4f}] game={g}"
                if s["keep_games"] < 1 and share(f"g{seed}", key) >= s["keep_games"]: continue
                t = share(f"t{seed}", key) < S["test"]; (te if t else tr).write(l); n[t] += 1
        res[s["id"]] = n; print(f"{s['id']}: train {n[0]}, test {n[1]} {'games' if s['games_file'] else 'positions'}", flush=True)
    print("result: " + json.dumps(res))


def lines_sorted(path):
    """the different lines of a file in a fixed order (the workers of resolve.py finish in any order), a part of the file in memory at a time"""
    k = os.path.getsize(path) // (64 << 20) + 1
    for i in range(k):
        with open(path, encoding="utf-8") as f: yield from sorted({l for l in f if l.endswith("\n") and zlib.crc32(l.encode()) % k == i})


def clean(a):
    """SPEC: {out, sources: [{id, train, test, resolved}]} -> out/ID.train.epd, out/ID.test.epd, out/test.epd"""
    with open(a.spec, encoding="utf-8") as f: S = json.load(f)
    os.makedirs(S["out"], exist_ok=True); test = set(); res = {}
    def rows(s, part):
        if s["resolved"]: yield from lines_sorted(s[part])
        else:
            with open(s[part], encoding="utf-8") as f: yield from f
    key = lambda l: extract.key_hash(l.split(" [", 1)[0])
    with open(os.path.join(S["out"], "test.epd"), "w", encoding="utf-8", newline="\n") as al:
        for s in S["sources"]:
            n = 0
            with open(os.path.join(S["out"], s["id"] + ".test.epd"), "w", encoding="utf-8", newline="\n") as o:
                for l in rows(s, "test"):
                    k = key(l)
                    if k not in test: test.add(k); o.write(l); al.write(l); n += 1
            res[s["id"]] = {"test": n}
    for s in S["sources"]:
        n = d = 0
        with open(os.path.join(S["out"], s["id"] + ".train.epd"), "w", encoding="utf-8", newline="\n") as o:
            for l in rows(s, "train"):
                if key(l) in test: d += 1
                else: o.write(l); n += 1
        res[s["id"]].update(train=n, also_in_test=d); print(f"{s['id']}: train {n}, test {res[s['id']]['test']}, left out because the test set has them {d}", flush=True)
    print("result: " + json.dumps(res))


def main():
    for s in (sys.stdout, sys.stderr): s.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("read"); p.add_argument("out"); p.add_argument("paths", nargs="+"); p.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    p.add_argument("--max-games", type=int, default=200000, help="PGN: games per file"); p.set_defaults(fn=read)
    for n, fn in (("split", split), ("clean", clean)): p = sub.add_parser(n); p.add_argument("spec"); p.set_defaults(fn=fn)
    a = ap.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
