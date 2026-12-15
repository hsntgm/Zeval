#!/usr/bin/env python3
"""Syzygy tablebase support (a build with SYZYGY 1, the default of the bitboard build; src/p8_tb.asm): checks against the files on disk.

The table files:
  options   "uci" lists SyzygyPath, SyzygyProbeDepth, Syzygy50MoveRule, SyzygyProbeLimit once each; the values are clamped
            (ProbeDepth 1 .. 100, ProbeLimit 0 .. 5, 50MoveRule true / false; a value that is not a number or true / false
            leaves the option unchanged) and shown by the console command "tbinfo"
  scan      SyzygyPath = the table directory: every .rtbw file is found (names and sizes as on disk), the .rtbz files of the classes
            with a WDL file are counted, the most men are right, "info string Syzygy: <n> tables (<z> with DTZ), up to <m> men"
  paths     empty value, "<empty>", a missing directory: no table; several directories with empty entries; the first directory that
            holds a valid file wins; directory names with blanks and non-ASCII letters
  invalid   a file whose size is not 16 mod 64, a file shorter than 80 bytes and a file with a wrong magic number are reported
            ("info string Syzygy: invalid file <path>") and skipped (the next directory is tried); a DTZ file without its WDL file
            is not counted
  remap     setting the option 100 times does not leak mappings (Linux: /proc/<pid>/maps)
  index     (Linux, engine with symbols) tb_idx and tb_ms in the engine's memory (/proc/<pid>/mem) map every class and its colour
            swap to the right table
  decb      (Linux, engine with symbols) the decided bound tb_decb / tb_decbn follows SyzygyPath and SyzygyProbeLimit: MATEB - MAXPLY - 1
            when a table can be probed (tables found, limit at least 3), MATEB otherwise
The test directories are made of hard links (copies where links are not possible) under a temporary directory.

The tables and the probes:
  raw       (--raw N) N random legal positions of every class whose decoder is ready (tbinfo), both colours as the stronger side, either
            side to move: the console command "tbraw" (the value the WDL table stores, no capture resolution) must equal
            python-chess's probe_wdl_table on every position; every class with a WDL file must be ready (--expect-ready)

  dtz       (--dtz N) N random legal positions of every class, each probed with the WDL values -2, -1, 1, 2: the console command
            "tbrawz <wdl>" (the distance the DTZ table stores, in plies) must equal python-chess's probe_dtz_table, "other" where
            the table holds the other side to move
  probe     (--probe N) N random legal positions of every class (en passant squares and the side to move in check included):
            "tbprobe" (the WDL value with captures and en passant resolved) must equal python-chess's probe_wdl, "tbdtz" its
            probe_dtz; plus, from a larger random sample, N positions of each special kind: an en passant capture is legal, it is
            the only legal move, every legal move captures, the side to move is in check, checkmate, stalemate
  damaged   (--fuzz N) N copies of small WDL files and of small DTZ files with random bytes changed after the magic number (the
            size stays valid): the engine must neither crash nor hang while it reads them and answers 300 "tbraw" / "tbrawz"
            probes per copy (a value, "other" or "fail")

usage: python3 tests/t_syzygy.py --tb DIR [--engine ./zeval] [--keep] [--raw N] [--dtz N] [--fuzz N] [--workers W] [--seed S]
                                [--skip-files]
  --tb DIR   directory with the Syzygy files of 3 .. 5 men (.rtbw; .rtbz optional), e.g. 145 WDL files
  --raw N    positions per class for the raw table check (0 = skip; needs python-chess)
  --expect-ready all | nopawns   the classes whose decoder must be ready (default all)
  --probe N  positions per class for the probe check (0 = skip)
  --dtz N    positions per class for the DTZ table check (0 = skip; needs the .rtbz files and python-chess)
  --fuzz N   damaged copies per file for the robustness check (0 = skip)
  --skip-files  only the raw, dtz and fuzz checks
Exit code 0 = all passed, 1 = a check failed, 2 = engine error / not a SYZYGY build."""
import argparse, os, random, re, shutil, subprocess, sys, tempfile
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _eng
from _eng import resolve, need_engine

SEP = ";" if os.name == "nt" else ":"
MAGIC_W = bytes([0x71, 0xE8, 0x23, 0x5D])
MAGIC_Z = bytes([0xD7, 0x66, 0x0C, 0xA5])
FAILS = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


def run(engine, cmds, timeout=300):
    """run the engine with these console lines (then quit); returns its output lines"""
    p = subprocess.run(engine, input=("\n".join(cmds + ["quit"]) + "\n").encode("utf-8"), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=timeout)
    return p.stdout.decode("utf-8", "replace").splitlines()


def tbinfo(lines):
    """the last tbinfo block of the output: (head numbers, {name: (wdl bytes, dtz bytes)})"""
    head, tabs = None, {}
    for ln in lines:
        if ln.startswith("tbinfo "):
            head, tabs = [int(x) for x in ln.split()[1:]], {}
        elif ln.startswith("tb ") and head is not None:
            f = ln.split()
            tabs[f[1]] = tuple(int(x) for x in f[2:])
    return head, tabs


def setpath(value):
    return f"setoption name SyzygyPath value {value}" if value is not None else "setoption name SyzygyPath"


def place(src, dst):
    """hard link src to dst (a copy where links are not possible)"""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def disk_tables(d):
    w = {f[:-5]: os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".rtbw")}
    z = {f[:-5]: os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".rtbz")}
    return w, z


def men(name):
    return len(name.replace("v", ""))


def code(side):
    """side code of the engine: P + 4N + 16B + 64R + 256Q (the king left out)"""
    return sum(side.count(c) << s for c, s in (("P", 0), ("N", 2), ("B", 4), ("R", 6), ("Q", 8)))


PT = {"K": 6, "Q": 5, "R": 4, "B": 3, "N": 2, "P": 1}


def random_positions(name, n, seed):
    """n random legal positions of the class: either side as the first side of the name, either side to move, no castling;
    pawns on ranks 2 .. 7; a random en passant square where a double step could have been made (python-chess keeps it only
    when a capture is possible)"""
    import chess
    rnd = random.Random(f"{seed}-{name}")
    a, b = name.split("v")
    out = []
    while len(out) < n:
        wa = rnd.random() < 0.5
        bd = chess.Board(None)
        sqs = rnd.sample(range(64), len(a) + len(b))
        ok = True
        for i, (ch, sq) in enumerate(zip(a + b, sqs)):
            if ch == "P" and not 8 <= sq < 56:
                ok = False
                break
            bd.set_piece_at(sq, chess.Piece(PT[ch], (i < len(a)) == wa))
        if not ok:
            continue
        bd.turn = rnd.random() < 0.5
        if "P" in name and rnd.random() < 0.3:
            cand = [s for s in (range(32, 40) if bd.turn else range(24, 32))
                    if bd.piece_at(s) == chess.Piece(chess.PAWN, not bd.turn)
                    and bd.piece_at(s + (8 if bd.turn else -8)) is None and bd.piece_at(s + (16 if bd.turn else -16)) is None]
            if cand:
                bd.ep_square = rnd.choice(cand) + (8 if bd.turn else -8)
        if not bd.is_valid():
            continue
        out.append(bd.fen())
    return out


def raw_class(args):
    """worker: (engine, tbdir, class, n, seed) -> (class, positions, mismatches [(fen, engine, reference)])"""
    import chess, chess.syzygy
    eng, tbdir, name, n, seed = args
    fens = random_positions(name, n, seed)
    tb = chess.syzygy.open_tablebase(tbdir)
    probe = getattr(tb, "probe_wdl_table", None) or tb._probe_wdl_table      # python-chess 2.0 made it private
    ref = [probe(chess.Board(f)) for f in fens]
    cmds = ["setoption name SyzygyPath value " + tbdir]
    for f in fens:
        cmds += ["position fen " + f, "tbraw"]
    got = [ln.split()[1] for ln in run(eng, cmds, timeout=3600) if ln.startswith("tbraw ")]
    bad = [(f, g, r) for f, g, r in zip(fens, got, ref) if g != str(r)]
    if len(got) != len(fens):
        bad.append(("(count)", len(got), len(fens)))
    return name, len(fens), bad


def dtz_class(args):
    """worker: (engine, tbdir, class, n, seed) -> (class, probes, mismatches)"""
    import chess, chess.syzygy
    eng, tbdir, name, n, seed = args
    fens = random_positions(name, n, seed)
    tb = chess.syzygy.open_tablebase(tbdir)
    probe = getattr(tb, "probe_dtz_table", None) or tb._probe_dtz_table      # python-chess 2.0 made it private
    ref = []
    cmds = ["setoption name SyzygyPath value " + tbdir]
    for f in fens:
        bd = chess.Board(f)
        cmds.append("position fen " + f)
        for w in (-2, -1, 1, 2):
            v, ok = probe(bd, w)
            ref.append((f, w, "other" if ok == -1 else str(v)))
            cmds.append(f"tbrawz {w}")
    got = [ln.split()[1] for ln in run(eng, cmds, timeout=3600) if ln.startswith("tbrawz ")]
    bad = [(f, w, g, r) for (f, w, r), g in zip(ref, got) if g != r]
    if len(got) != len(ref):
        bad.append(("(count)", len(got), len(ref)))
    return name, len(ref), bad


def check_dtz(eng, tbdir, n, workers, seed):
    head, tabs = tbinfo(run(eng, [setpath(tbdir), "tbinfo"]))
    ready = sorted(k for k, v in tabs.items() if len(v) > 3 and v[3] == 1)
    withz = sorted(k for k, v in tabs.items() if v[1] > 0)
    check(ready == withz, f"dtz: decoder ready for {len(ready)} of the {len(withz)} classes with a DTZ file")
    tot = nbad = 0
    with Pool(workers) as pool:
        for name, cnt, bad in pool.imap_unordered(dtz_class, [(eng, tbdir, c, n, seed) for c in ready]):
            tot += cnt
            nbad += len(bad)
            if bad:
                print(f"FAIL dtz {name}: {len(bad)} of {cnt}, e.g. {bad[:3]}")
    check(nbad == 0, f"dtz: {tot} probes of {len(ready)} classes, {nbad} differ from probe_dtz_table")


def probe_class(args):
    """worker: (engine, tbdir, class, n, seed) -> (class, positions, WDL mismatches, DTZ mismatches)"""
    import chess, chess.syzygy
    eng, tbdir, name, n, seed = args
    fens = random_positions(name, n, seed)
    tb = chess.syzygy.open_tablebase(tbdir)
    cmds = ["setoption name SyzygyPath value " + tbdir]
    ref = []
    for f in fens:
        bd = chess.Board(f)
        ref.append((tb.probe_wdl(bd), tb.probe_dtz(bd)))
        cmds += ["position fen " + f, "tbprobe", "tbdtz"]
    out = run(eng, cmds, timeout=3600)
    w = [ln.split()[1] for ln in out if ln.startswith("tbprobe ")]
    z = [ln.split()[1] for ln in out if ln.startswith("tbdtz ")]
    badw = [(f, g, r[0]) for f, g, r in zip(fens, w, ref) if g != str(r[0])]
    badz = [(f, g, r[1]) for f, g, r in zip(fens, z, ref) if g != str(r[1])]
    if len(w) != len(fens) or len(z) != len(fens):
        badw.append(("(count)", len(w), len(z), len(fens)))
    return name, len(fens), badw, badz


KINDS = ("ep legal", "ep only move", "all moves capture", "in check", "checkmate", "stalemate")
EP_ONLY = [                                                     # en passant is the only legal move (rare in random samples)
    "8/8/5k2/6pP/7K/5q2/8/8 w - g6 0 1", "3K4/8/2q1k3/4Pp2/8/8/8/8 w - f6 0 1", "8/8/8/8/KpP5/1Q6/8/k7 b - c3 0 1",
    "8/8/5Q2/5K1k/5pP1/8/8/8 b - g3 0 1", "K7/8/1q6/pP4k1/8/8/8/8 w - a6 0 1", "7k/8/6Q1/8/5pP1/5K2/8/8 b - g3 0 1",
    "8/8/8/8/Pp6/1Q6/8/2k1K3 b - a3 0 1", "8/8/8/8/pP6/k2K4/8/1Q6 b - b3 0 1", "6q1/8/7K/6pP/4k3/8/8/8 w - g6 0 1",
    "8/8/8/5kpP/7K/2q5/8/8 w - g6 0 1", "8/8/8/8/pP6/Q2K4/8/1k6 b - b3 0 1", "8/8/8/8/6Pp/7k/2K5/6Q1 b - g3 0 1",
    "7k/8/6Q1/8/2pP4/2K5/8/8 b - d3 0 1", "8/8/8/8/4pP2/4Q3/7K/5k2 b - f3 0 1", "8/8/2K5/8/kPp5/2Q5/8/8 b - b3 0 1",
    "6q1/8/7K/6pP/8/5k2/8/8 w - g6 0 1", "3K4/1k6/4q3/4Pp2/8/8/8/8 w - f6 0 1"]


def ep_positions(name, n, seed):
    """positions of the class with an en passant capture set up: a pawn of the side to move on its fifth rank and an enemy pawn
    that has just made a double step next to it; the other men at random"""
    import chess
    rnd = random.Random(f"ep-{seed}-{name}")
    a, b = name.split("v")
    out = []
    tries = 0
    while len(out) < n and tries < 400 * n:
        tries += 1
        wa = rnd.random() < 0.5
        white_men, black_men = (a, b) if wa else (b, a)
        turn = rnd.random() < 0.5
        mine, theirs = (white_men, black_men) if turn else (black_men, white_men)
        if "P" not in mine or "P" not in theirs:
            continue
        f = rnd.randrange(8)
        g = f + rnd.choice((-1, 1))
        if not 0 <= g < 8:
            continue
        r5 = 4 if turn else 3                                   # rank index of the capturing pawn
        cap, dbl = r5 * 8 + f, r5 * 8 + g
        ep = dbl + (8 if turn else -8)
        start = dbl + (16 if turn else -16)
        bd = chess.Board(None)
        bd.set_piece_at(cap, chess.Piece(chess.PAWN, turn))
        bd.set_piece_at(dbl, chess.Piece(chess.PAWN, not turn))
        used = {cap, dbl, ep, start}
        rest = [(ch, turn) for ch in mine.replace("P", "", 1)] + [(ch, not turn) for ch in theirs.replace("P", "", 1)]
        for ch, col in rest:
            free = [x for x in range(64) if x not in used and (ch != "P" or 8 <= x < 56)]
            x = rnd.choice(free)
            used.add(x)
            bd.set_piece_at(x, chess.Piece(PT[ch], col))
        bd.turn = turn
        bd.ep_square = ep
        if not bd.is_valid() or not any(bd.is_en_passant(m) for m in bd.legal_moves):
            continue
        out.append(bd.fen())
    return out


def special_class(args):
    """worker: (engine, tbdir, class, n, seed) -> (class, {kind: fens}) from a random sample of the class"""
    import chess
    eng, tbdir, name, n, seed = args
    found = {k: [] for k in KINDS}
    sample = random_positions(name, 40 * n, seed + 1000)
    if name.count("P") >= 2:
        sample += ep_positions(name, 40 * n, seed)
    for f in sample:
        bd = chess.Board(f)
        legal = list(bd.legal_moves)
        kinds = []
        if any(bd.is_en_passant(m) for m in legal):
            kinds.append("ep legal")
            if all(bd.is_en_passant(m) for m in legal):
                kinds.append("ep only move")
        if legal and all(bd.is_capture(m) for m in legal):
            kinds.append("all moves capture")
        if bd.is_check():
            kinds.append("checkmate" if not legal else "in check")
        elif not legal:
            kinds.append("stalemate")
        for k in kinds:
            if len(found[k]) < (5 * n if k.startswith("ep") else n):
                found[k].append(f)
    return name, found


def probe_fens(args):
    """worker: (engine, tbdir, fens) -> mismatches [(fen, engine wdl, ref wdl, engine dtz, ref dtz)]"""
    import chess, chess.syzygy
    eng, tbdir, fens = args
    tb = chess.syzygy.open_tablebase(tbdir)
    cmds = ["setoption name SyzygyPath value " + tbdir]
    for f in fens:
        cmds += ["position fen " + f, "tbprobe", "tbdtz"]
    out = run(eng, cmds, timeout=3600)
    w = [ln.split()[1] for ln in out if ln.startswith("tbprobe ")]
    z = [ln.split()[1] for ln in out if ln.startswith("tbdtz ")]
    bad = []
    for f, a, b in zip(fens, w, z):
        bd = chess.Board(f)
        rw, rz = tb.probe_wdl(bd), tb.probe_dtz(bd)
        if a != str(rw) or b != str(rz):
            bad.append((f, a, rw, b, rz))
    if len(w) != len(fens) or len(z) != len(fens):
        bad.append(("(count)", len(w), len(z), len(fens), 0))
    return bad


def check_probe(eng, tbdir, n, workers, seed):
    tot = nw = nz = 0
    zs = []
    classes = sorted(disk_tables(tbdir)[0])
    with Pool(workers) as pool:
        special = {k: [] for k in KINDS}
        for name, found in pool.imap_unordered(special_class, [(eng, tbdir, c, max(1, n // 20), seed) for c in classes]):
            for k in KINDS:
                special[k] += found[k]
        special["ep only move"] += [f for f in EP_ONLY if f not in special["ep only move"]]
        for k in KINDS:
            fens = special[k]
            bad = []
            for part in pool.imap_unordered(probe_fens, [(eng, tbdir, fens[i::workers]) for i in range(workers)]):
                bad += part
            check(not bad and len(fens) > 0, f"probe: {len(fens)} positions of kind '{k}', {len(bad)} differ" + (f", e.g. {bad[:2]}" if bad else ""))
        for name, cnt, bw, bz in pool.imap_unordered(probe_class, [(eng, tbdir, c, n, seed) for c in classes]):
            tot += cnt
            nw += len(bw)
            nz += len(bz)
            zs += bz
            if bw:
                print(f"FAIL probe {name}: WDL {len(bw)} of {cnt}, e.g. {bw[:3]}")
            if bz:
                print(f"DTZ  probe {name}: {len(bz)} of {cnt} differ, e.g. {bz[:3]}")
    check(nw == 0, f"probe: {tot} positions, {nw} WDL values differ from probe_wdl")
    check(nz == 0, f"probe: {tot} positions, {nz} DTZ values differ from probe_dtz")


def check_raw(eng, tbdir, n, workers, seed, expect):
    head, tabs = tbinfo(run(eng, [setpath(tbdir), "tbinfo"]))
    ready = sorted(k for k, v in tabs.items() if v[2] == 1)
    want = sorted(k for k in tabs if expect == "all" or "P" not in k)
    check(set(want) <= set(ready), f"raw: decoder ready for {len(ready)} of {len(tabs)} classes (expected {len(want)})")
    tot = nbad = 0
    with Pool(workers) as pool:
        for name, cnt, bad in pool.imap_unordered(raw_class, [(eng, tbdir, c, n, seed) for c in ready]):
            tot += cnt
            nbad += len(bad)
            if bad:
                print(f"FAIL raw {name}: {len(bad)} of {cnt}, e.g. {bad[:3]}")
    check(nbad == 0, f"raw: {tot} positions of {len(ready)} classes, {nbad} differ from probe_wdl_table")


def check_fuzz(eng, tbdir, n, seed, tmp, names):
    """damaged copies of small WDL files: no crash, no hang, an answer to every probe"""
    rnd = random.Random(seed)
    by_size = sorted(names, key=lambda x: os.path.getsize(os.path.join(tbdir, x + ".rtbw")))
    small = [x for x in by_size if "P" not in x][:6] + [x for x in by_size if "P" in x][:6]
    crashes = 0
    runs = 0
    jobs = [(name, "rtbw") for name in small]
    zsmall = [x for x in sorted(names, key=lambda x: os.path.getsize(os.path.join(tbdir, x + ".rtbz")))
              if os.path.exists(os.path.join(tbdir, x + ".rtbz"))] if all(
        os.path.exists(os.path.join(tbdir, x + ".rtbz")) for x in names[:1]) else []
    jobs += [(name, "rtbz") for name in ([x for x in zsmall if "P" not in x][:6] + [x for x in zsmall if "P" in x][:6])]
    for name, ext in jobs:
        data = open(os.path.join(tbdir, name + "." + ext), "rb").read()
        fens = random_positions(name, 300, seed)
        for k in range(n):
            d = os.path.join(tmp, f"fuzz_{name}_{k}")
            os.makedirs(d, exist_ok=True)
            b = bytearray(data)
            hdr = min(len(b) - 16, 256)
            for _ in range(rnd.randint(1, 6)):
                pos = rnd.randrange(4, hdr) if rnd.random() < 0.7 else rnd.randrange(4, len(b) - 16)
                b[pos] = rnd.randrange(256)
            open(os.path.join(d, name + "." + ext), "wb").write(bytes(b))
            if ext == "rtbz":                                  # a DTZ file needs its WDL file
                place(os.path.join(tbdir, name + ".rtbw"), os.path.join(d, name + ".rtbw"))
            cmds = [setpath(d)]
            for f in fens:
                cmds += ["position fen " + f] + (["tbraw"] if ext == "rtbw" else ["tbrawz 2", "tbrawz -1"])
            try:
                out = run(eng, cmds, timeout=120)
                if ext == "rtbw":
                    ans = [ln for ln in out if ln.startswith("tbraw ")]
                    ok = len(ans) == len(fens) and all(re.fullmatch(r"tbraw (fail|-?[0-2])", x) for x in ans)
                else:
                    ans = [ln for ln in out if ln.startswith("tbrawz ")]
                    ok = len(ans) == 2 * len(fens) and all(re.fullmatch(r"tbrawz (fail|other|\d+)", x) for x in ans)
            except subprocess.TimeoutExpired:
                ok = False
            runs += 1
            if not ok:
                crashes += 1
                if crashes <= 3:
                    keep = os.path.join(tmp, "..", f"t_syzygy_fuzz_{name}_{k}.{ext}")
                    open(keep, "wb").write(bytes(b))
                    print(f"FAIL damaged {name} copy {k}: no complete answer (file kept: {os.path.abspath(keep)})")
            shutil.rmtree(d, ignore_errors=True)
    check(crashes == 0, f"damaged: {runs} damaged files, the engine answered every probe")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tb", required=True)
    ap.add_argument("--engine", default="")
    ap.add_argument("--keep", action="store_true", help="keep the temporary directories")
    ap.add_argument("--raw", type=int, default=0)
    ap.add_argument("--fuzz", type=int, default=0)
    ap.add_argument("--dtz", type=int, default=0)
    ap.add_argument("--probe", type=int, default=0)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--expect-ready", default="all", choices=["all", "nopawns"])
    ap.add_argument("--skip-files", action="store_true")
    a = ap.parse_args()
    eng = need_engine(resolve(a.engine) if a.engine else _eng.ENGINE)
    tbdir = os.path.abspath(a.tb)
    W, Z = disk_tables(tbdir)
    if not W:
        sys.exit(f"no .rtbw files in {tbdir}")

    if a.skip_files:
        if a.raw:
            check_raw(eng, tbdir, a.raw, a.workers, a.seed, a.expect_ready)
        if a.dtz:
            check_dtz(eng, tbdir, a.dtz, a.workers, a.seed)
        if a.probe:
            check_probe(eng, tbdir, a.probe, a.workers, a.seed)
        if a.fuzz:
            tmp = tempfile.mkdtemp(prefix="t_syzygy_")
            try:
                check_fuzz(eng, tbdir, a.fuzz, a.seed, tmp, sorted(W))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
        sys.exit(1 if FAILS else 0)

    # ---- options
    out = run(eng, ["uci"])
    if not any("SyzygyPath" in ln for ln in out):
        print("ERROR: the engine has no SyzygyPath option (a bitboard build, or NASMFLAGS=-DSYZYGY=1)", file=sys.stderr)
        sys.exit(2)
    for o in ("SyzygyPath", "SyzygyProbeDepth", "Syzygy50MoveRule", "SyzygyProbeLimit"):
        check(sum(ln.startswith(f"option name {o} ") for ln in out) == 1, f"options: {o} listed once")
    head, _ = tbinfo(run(eng, ["tbinfo"]))
    check(head == [0, 0, 0, 1, 1, 5, 0, 0], f"options: defaults, no table probed (tbinfo {head})")
    seq = [("SyzygyProbeDepth", "0", 3, 1), ("SyzygyProbeDepth", "37", 3, 37), ("SyzygyProbeDepth", "500", 3, 100),
           ("SyzygyProbeDepth", "x", 3, 100), ("Syzygy50MoveRule", "false", 4, 0), ("Syzygy50MoveRule", "TRUE", 4, 1),
           ("Syzygy50MoveRule", "nope", 4, 1), ("SyzygyProbeLimit", "0", 5, 0), ("SyzygyProbeLimit", "9", 5, 5),
           ("SyzygyProbeLimit", "4", 5, 4)]
    cmds = []
    for name, val, _, _ in seq:
        cmds += [f"setoption name {name} value {val}", "tbinfo"]
    heads = [[int(x) for x in ln.split()[1:]] for ln in run(eng, cmds) if ln.startswith("tbinfo ")]
    for (name, val, i, want), h in zip(seq, heads):
        check(h[i] == want, f"options: {name} = {val} -> {want} (got {h[i]})")

    # ---- scan of the table directory
    out = run(eng, [setpath(tbdir), "tbinfo"])
    head, tabs = tbinfo(out)
    zn = sum(1 for n in Z if n in W)
    check(set(tabs) == set(W), f"scan: the {len(W)} WDL files found (engine: {len(tabs)})")
    check(all(tabs[n][0] == W[n] for n in tabs if n in W), "scan: WDL sizes as on disk")
    check(all(tabs[n][1] == Z.get(n, 0) for n in tabs), "scan: DTZ sizes as on disk")
    check(not any("invalid" in ln for ln in out), "scan: no file or table reported invalid")
    check(head[:3] == [len(W), zn, max(men(n) for n in W)], f"scan: tbinfo {head[:3]}")
    msg = f"info string Syzygy: {len(W)} tables ({zn} with DTZ), up to {max(men(n) for n in W)} men"
    check(msg in out, "scan: summary line")

    tmp = tempfile.mkdtemp(prefix="t_syzygy_")
    try:
        # ---- path forms
        for val, what in ((None, "no value"), ("", "empty value"), ("<empty>", "<empty>")):
            out = run(eng, [setpath(tbdir), setpath(val), "tbinfo"])
            h, t = tbinfo(out)
            check(h[:3] == [0, 0, 0] and not t, f"paths: {what} = no tables")
        out = run(eng, [setpath(os.path.join(tmp, "missing")), "tbinfo"])
        check(tbinfo(out)[0][:3] == [0, 0, 0], "paths: a missing directory = no tables")
        check("info string Syzygy: 0 tables (0 with DTZ), up to 0 men" in out, "paths: summary of a missing directory")
        out = run(eng, [setpath(SEP + SEP + tbdir + SEP), "tbinfo"])
        check(tbinfo(out)[0][0] == len(W), "paths: empty entries are skipped")

        names = sorted(W)
        one, two = names[0], names[1]
        d1 = os.path.join(tmp, "first")                       # a valid file of another class under the name of `one`
        place(os.path.join(tbdir, two + ".rtbw"), os.path.join(d1, one + ".rtbw"))
        h, t = tbinfo(run(eng, [setpath(d1 + SEP + tbdir), "tbinfo"]))
        check(t.get(one, (0, 0))[0] == W[two] and h[0] == len(W), "paths: the first directory with a valid file wins")

        for dn in ("dir with blanks", "d\u00eczin \u00dc\u015e\u03a3"):          # blanks; Latin-1, Latin Extended-A and Greek letters (UTF-8 names)
            d = os.path.join(tmp, dn)
            for n in names[:5]:
                place(os.path.join(tbdir, n + ".rtbw"), os.path.join(d, n + ".rtbw"))
            h, t = tbinfo(run(eng, [setpath(d), "tbinfo"]))
            check(set(t) == set(names[:5]), f"paths: directory name {ascii(dn)}")

        # ---- invalid files
        d2 = os.path.join(tmp, "bad")
        os.makedirs(d2)
        data = open(os.path.join(tbdir, one + ".rtbw"), "rb").read()
        open(os.path.join(d2, one + ".rtbw"), "wb").write(data[:-1])          # size not 16 mod 64
        data2 = bytearray(open(os.path.join(tbdir, two + ".rtbw"), "rb").read())
        data2[0] ^= 0xFF
        open(os.path.join(d2, two + ".rtbw"), "wb").write(bytes(data2))       # wrong magic number
        three = names[2]
        open(os.path.join(d2, three + ".rtbw"), "wb").write(MAGIC_W + bytes(12))  # 16 bytes: too short
        out = run(eng, [setpath(d2 + SEP + tbdir), "tbinfo"])
        h, t = tbinfo(out)
        for n, why in ((one, "size not 16 mod 64"), (two, "wrong magic number"), (three, "too short")):
            p = os.path.join(d2, n + ".rtbw")
            check(f"info string Syzygy: invalid file {p}" in out, f"invalid: {why} reported")
            check(t.get(n, (0, 0))[0] == W[n], f"invalid: {why} skipped, the next directory used")
        check(h[0] == len(W), "invalid: all tables still found")

        d3 = os.path.join(tmp, "dtz")                          # DTZ files: only counted with their WDL file
        place(os.path.join(tbdir, one + ".rtbw"), os.path.join(d3, one + ".rtbw"))
        open(os.path.join(d3, one + ".rtbz"), "wb").write(MAGIC_Z + bytes(76))
        open(os.path.join(d3, two + ".rtbz"), "wb").write(MAGIC_Z + bytes(76))
        open(os.path.join(d3, three + ".rtbw"), "wb").write(MAGIC_Z + bytes(76))   # DTZ magic in a WDL file
        out = run(eng, [setpath(d3), "tbinfo"])
        h, t = tbinfo(out)
        check(t.get(one, (0, 0))[:2] == (W[one], 80) and h[:2] == [1, 1], "invalid: a DTZ file is counted with its WDL file only")
        check(f"info string Syzygy: invalid file {os.path.join(d3, three + '.rtbw')}" in out, "invalid: DTZ magic in a WDL file")

        # ---- remapping (Linux): no mapping is left behind
        if sys.platform.startswith("linux"):
            p = subprocess.Popen(eng, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

            def sync():
                p.stdin.write("isready\n"); p.stdin.flush()
                while p.stdout.readline().strip() != "readyok": pass

            def nmaps():
                return sum(1 for _ in open(f"/proc/{p.pid}/maps"))
            p.stdin.write("uci\n" + setpath(tbdir) + "\n"); sync()
            m0 = nmaps()
            for _ in range(100):
                p.stdin.write(setpath(tbdir) + "\n")
            sync()
            m1 = nmaps()
            p.stdin.write(setpath("") + "\n"); sync()
            m2 = nmaps()
            check(m1 == m0, f"remap: 100 settings keep the mappings ({m0} -> {m1})")
            check(m0 - m2 == len(W) + zn, f"remap: an empty path unmaps every file ({m0} -> {m2})")

            # ---- tb_idx / tb_ms in memory
            try:
                syms = subprocess.run(["nm", eng[0]], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
                adr = {m.group(2): int(m.group(1), 16) for m in re.finditer(r"^([0-9a-f]+) \w (tb_\w+)$", syms, re.M)}
                p.stdin.write(setpath(tbdir) + "\n"); sync()
                with open(f"/proc/{p.pid}/mem", "rb") as mem:
                    mem.seek(adr["tb_ms"]); ms = mem.read(1024)
                    mem.seek(adr["tb_idx"]); idx = mem.read(56 * 56 * 2)
                    mem.seek(adr["tb_ent"]); ent = mem.read(128 * 160)
                order = [c for c in range(1024) if sum((c >> s) & 3 for s in (0, 2, 4, 6, 8)) <= 3]
                check(all(ms[c] == (order.index(c) if c in order else 255) for c in range(1024)), "index: tb_ms")
                ok, nent = True, 0
                for i in range(160):
                    nm = ent[128 * i + 32: 128 * i + 48].split(b"\0")[0].decode()
                    if not nm: continue
                    nent += 1
                    s1, s2 = nm.split("v")
                    c1, c2 = code(s1[1:]), code(s2[1:])
                    v1 = int.from_bytes(idx[2 * (ms[c1] * 56 + ms[c2]): 2 * (ms[c1] * 56 + ms[c2]) + 2], "little")
                    v2 = int.from_bytes(idx[2 * (ms[c2] * 56 + ms[c1]): 2 * (ms[c2] * 56 + ms[c1]) + 2], "little")
                    ok &= v1 == i + 1 and v2 == (i + 1 if c1 == c2 else (i + 1) | 0x8000)
                    e = ent[128 * i: 128 * i + 128]
                    ok &= int.from_bytes(e[48:50], "little") == c1 and e[52] == men(nm) and e[53] == ("P" in nm)
                    ok &= e[54] == any(sd.count(p) == 1 for sd in (s1[1:], s2[1:]) for p in "PNBRQ") and e[55] == (s1 == s2)
                used = sum(1 for k in range(56 * 56) if idx[2 * k] | idx[2 * k + 1])
                check(ok and nent == len(W), f"index: tb_idx of the {nent} classes and their colour swaps")
                check(used == sum(1 if n.split("v")[0] == n.split("v")[1] else 2 for n in W), f"index: no other tb_idx entry ({used})")

                # the decided bound (src/p1_data.asm): TB_DECB = MATEB - MAXPLY - 1 when a table can be probed, else MATEB
                def decb():
                    sync()
                    with open(f"/proc/{p.pid}/mem", "rb") as mem:
                        mem.seek(adr["tb_decb"]); v = int.from_bytes(mem.read(4), "little", signed=True)
                        mem.seek(adr["tb_decbn"]); n = int.from_bytes(mem.read(4), "little", signed=True)
                    return v if n == -v else None
                states = []
                for cmd, want in ((None, 29671), ("setoption name SyzygyProbeLimit value 2", 29800),
                                  ("setoption name SyzygyProbeLimit value 3", 29671), ("setoption name SyzygyProbeLimit value 0", 29800),
                                  (setpath(""), 29800), ("setoption name SyzygyProbeLimit value 5", 29800), (setpath(tbdir), 29671),
                                  (setpath(""), 29800)):
                    if cmd:
                        p.stdin.write(cmd + "\n")
                    states.append(decb() == want)
                check(all(states), f"decb: the decided bound follows SyzygyPath and SyzygyProbeLimit ({states})")
                # the transposition table is cleared exactly when the bound changes (its band scores hold for one bound)
                tt = {m.group(2): int(m.group(1), 16) for m in re.finditer(r"^([0-9a-f]+) \w (ttbase|ttbytes)$", syms, re.M)}

                def ttused():
                    with open(f"/proc/{p.pid}/mem", "rb") as mem:
                        mem.seek(tt["ttbase"]); base = int.from_bytes(mem.read(8), "little")
                        mem.seek(tt["ttbytes"]); size = int.from_bytes(mem.read(8), "little")
                        mem.seek(base); data = mem.read(size)
                    return size - data.count(0)
                clears = []
                for cmd, cleared in ((setpath(tbdir), True), ("setoption name SyzygyProbeLimit value 4", False),
                                     ("setoption name SyzygyProbeLimit value 2", True), ("setoption name SyzygyProbeLimit value 5", True),
                                     ("setoption name SyzygyProbeDepth value 3", False), (setpath(tbdir), False), (setpath(""), True)):
                    p.stdin.write("position fen 4k3/7p/8/3r4/3Q4/8/P7/4K3 w - - 0 1\ngo depth 6\n"); p.stdin.flush()
                    while not p.stdout.readline().startswith("bestmove"): pass
                    before = ttused()
                    p.stdin.write(cmd + "\n"); sync()
                    after = ttused()
                    clears.append(before > 0 and (after == 0) == cleared)
                check(all(clears), f"decb: the transposition table is cleared exactly when the bound changes ({clears})")
            except (KeyError, OSError) as e:
                print(f"SKIP index: {e}")
            p.stdin.write("quit\n"); p.stdin.flush(); p.wait(timeout=60)
        if a.raw:
            check_raw(eng, tbdir, a.raw, a.workers, a.seed, a.expect_ready)
        if a.dtz:
            check_dtz(eng, tbdir, a.dtz, a.workers, a.seed)
        if a.probe:
            check_probe(eng, tbdir, a.probe, a.workers, a.seed)
        if a.fuzz:
            check_fuzz(eng, tbdir, a.fuzz, a.seed, tmp, sorted(W))
    finally:
        if not a.keep:
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print("kept", tmp)
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
