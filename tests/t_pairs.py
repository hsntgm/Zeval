#!/usr/bin/env python3
"""Piece-pair sum (EV_PAIRS) and its lazy update (PAIRS_LAZY): is the sum right at every point where the engine uses it or saves it?

PAIRS_LAZY leaves the pair change of a plain move or capture out of mgsc / egsc (flag pend) and adds it later (pair_flush) at eval, the next
domove, domove_null, verify_state.  The faults that design can have are timing faults: a path that reads or saves the scores while a sum is
still pending, a flag that survives an undo or a new position, a move class marked lazy that pair_flush cannot handle.  t_perft (verify)
flushes at every node and never searches; t_golden compares only the search output of the default build.  This test runs the search itself under a checker.

Linux only (nasm, ld, tests/build1.sh).  Builds in a temp dir:
  lazy   -DEV_PAIRS=1                         (the engine under test)
  ref    -DEV_PAIRS=1 -DPAIRS_LAZY=0          (every move updates at once)
  pv     -DEV_PAIRS=1 -DPAIRVERIFY            (pair_verify after every domove / undomove / null move / undo and at eval: the block with the
                                               pending sum added == recompute_all; pend is 0 / 1 and only after a lazy move; else exit code 22)
  pvmt   the pv build with --units units and -DUNITTEST (helper units: Unit=k and Threads)
Roots ("position fen F moves ..."): the golden positions, endgames, and generated roots whose LAST move is each move class: mover type x captured
type (or none) x colour (72 lazy classes), castling, en passant, promotions (quiet and capture) of both colours, a lazy move right after an
immediate one and the reverse, and a game longer than MAXGAME - 300 plies (the position command drops the old history).  A root without moves
follows a root with a pending sum, so a stale flag would be seen.

  1. coverage   every move class has at least one root (a gap = FAIL: the generator did not reach it)
  2. eval       console eval of every root: lazy == ref, and pv does not stop
  3. perft      lazy with verify (verify_state, every node against recompute_all): perft 3 of the class roots; perft 2 == python-chess
  4. same tree  go depth D: lazy == ref (score, nodes, seldepth, pv of every iteration, bestmove)
  5. checker    go depth D-1 with pv on every root; pvmt: every helper unit (Unit=k) and Threads=units with go nodes on a subset
  6. self-test  -DPAIRBREAK=1..8 (eight deliberate faults of the lazy sum, src/p1_data.asm): part 5 on a subset must stop each of them
  7. tables     (only with --syzygy DIR) the pv build with -DTBVERIFY and SyzygyPath: probes inside the search with a pending sum

usage:  python3 tests/t_pairs.py [--quick] [--depth 7] [--units 4] [--per-class 3] [--seed 1] [--syzygy DIR] [--no-selftest] [--keep]
        --quick: fewer roots, depth 6, self-test on 12 roots (~1 min).  Exit code 0 = passed, 1 = a check failed, 2 = a build or the harness failed.
"""
import os, re, sys, json, random, shutil, subprocess, tempfile, time, argparse
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from _eng import LineReader, EngineGone
try:
    import chess
except ImportError:
    sys.stderr.write("ERROR: needs python-chess (pip install chess)\n"); sys.exit(2)

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("--quick", action="store_true")
ap.add_argument("--depth", type=int, default=None)
ap.add_argument("--units", type=int, default=4)
ap.add_argument("--per-class", type=int, default=None)
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--syzygy", default=None)
ap.add_argument("--no-selftest", action="store_true")
ap.add_argument("--keep", action="store_true", help="keep the temp dir (builds and the root list)")
A = ap.parse_args()
DEPTH = A.depth or (6 if A.quick else 7)
PER = A.per_class or (1 if A.quick else 3)
NGOLD = 20 if A.quick else 60
NEND = 30 if A.quick else 150
MAXGAME = 4096
PAIRS = ["-DEV_PAIRS=1"]
SOURCES = ["p1_data.asm", "eval.asm", "p2_core.asm", "p2b_bb_data.inc", "p2b_bb.asm", "p3_cmd.asm", "p4_search.asm", "p5_main.asm",
           "p6_win.asm", "p7_units.asm", "p8_tb.asm", "p9_numa.asm"]

bad = 0
def check(ok, msg):
    global bad
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok: bad += 1

def die(msg):
    sys.stderr.write("ERROR: " + msg + "\n"); sys.exit(2)

# ------------------------------------------------------------------ builds
def build1(tmp, name, flags):
    out = os.path.join(tmp, name)
    r = subprocess.run(["sh", os.path.join(HERE, "build1.sh"), out] + flags, capture_output=True, text=True, env=dict(os.environ, R=ROOT))
    if r.returncode or not os.path.isfile(out): die(f"build {name} {' '.join(flags)} failed:\n{r.stdout[-800:]}{r.stderr[-1500:]}")
    return out

def buildn(tmp, name, flags, n):
    asm = os.path.join(tmp, "units.asm")
    if not os.path.isfile(asm):
        with open(asm, "wb") as o:
            for p in SOURCES: o.write(open(os.path.join(ROOT, "src", p), "rb").read())
    objs = []
    procs = []
    for k in range(n):
        ob = os.path.join(tmp, f"{name}_u{k}.o"); objs.append(ob)
        procs.append(subprocess.Popen(["nasm", "-f", "elf64", f"-DUNIT={k}", f"-DNUNITS={n}"] + flags + [asm, "-o", ob],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    for pr in procs:
        _, err = pr.communicate()
        if pr.returncode: die(f"nasm ({name}) failed: {err[-1500:]}")
    exe = os.path.join(tmp, name)
    r = subprocess.run(["ld"] + objs + ["-o", exe], capture_output=True, text=True)
    if r.returncode: die(f"ld ({name}) failed: {r.stderr[-800:]}")
    for ob in objs: os.remove(ob)
    return exe

# ------------------------------------------------------------------ engine session
class Stopped(Exception):
    def __init__(self, code, cmd): self.code, self.cmd = code, cmd

class Eng:
    """one engine process; a crash or an exit (e.g. code 22 of pair_verify) raises Stopped(exit code, the last position command)"""
    def __init__(self, path, opts=()):
        self.p = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.rd = LineReader(self.p.stdout); self.last = "(start)"
        self.send("uci"); self.until("uciok", 30)
        for k, v in opts: self.send(f"setoption name {k} value {v}")
        self.ready()
    def send(self, s):
        if s.startswith("position"): self.last = s.replace("\n", " | ")
        try: self.p.stdin.write(s + "\n"); self.p.stdin.flush()
        except (BrokenPipeError, OSError): self.gone()
    def _drop_stdin(self):
        try: self.p.stdin.close()
        except (BrokenPipeError, OSError): pass
    def gone(self):
        try: code = self.p.wait(timeout=10)
        except subprocess.TimeoutExpired: self.p.kill(); code = "hung"
        self._drop_stdin()
        raise Stopped(code, self.last)
    def until(self, tok, timeout=600):
        out = []
        while True:
            try: l = self.rd.get(timeout)
            except EngineGone: self.gone()
            if l is None: self.p.kill(); raise Stopped("timeout", self.last)
            out.append(l)
            if l.startswith(tok): return out
    def ready(self):
        self.send("isready"); self.until("readyok", 120)
    def search(self, root, go):
        self.send("ucinewgame"); self.ready(); self.send(root); self.send(go)
        rec = []
        for l in self.until("bestmove"):
            if l.startswith("info") and " pv " in l: rec.append(re.sub(r" (time|nps|hashfull|tbhits) \d+", "", l))
            elif l.startswith("bestmove"): rec.append(l)
        return rec
    def evaluate(self, root):
        self.send(root); self.send("eval")
        return self.until("eval ", 60)[-1]
    def perft(self, root, d):
        self.send(root); self.send(f"perft {d}")
        l = self.until("Nodes searched", 600)[-1]
        return int(l.split(":")[1])
    def close(self):
        if self.p.poll() is None:
            try:
                self.send("quit"); self.p.wait(timeout=10)
            except Exception: self.p.kill()
        self._drop_stdin()

def why(e):
    return {22: "exit 22 (pair_verify: the scores differ from recompute_all, or a bad pend)", 2: "exit 2 (verify_state)",
            20: "exit 20 (TBVERIFY)"}.get(e.code, f"stopped ({e.code})")

# ------------------------------------------------------------------ roots
TYPES = "PNBRQK"
def move_class(b, m):
    if b.is_castling(m): return "castle-" + ("K" if chess.square_file(m.to_square) == 6 else "Q") + "wb"[b.turn == chess.BLACK]
    if b.is_en_passant(m): return "ep-" + "wb"[b.turn == chess.BLACK]
    if m.promotion: return ("promox-" if b.is_capture(m) else "promo-") + "wb"[b.turn == chess.BLACK]
    pc = b.piece_at(m.from_square); cap = b.piece_at(m.to_square)
    return f"{'wb'[not pc.color]}{TYPES[pc.piece_type - 1]}x{TYPES[cap.piece_type - 1] if cap else '-'}"

LAZY = [f"{c}{t}x{x}" for c in "wb" for t in TYPES for x in "-PNBRQ"]
IMM = [f"castle-{s}{c}" for s in "KQ" for c in "wb"] + [f"{k}-{c}" for k in ("ep", "promo", "promox") for c in "wb"]
SEQ = ["imm>lazy", "lazy>imm", "lazy>lazy-x"]          # last two moves: immediate then lazy, lazy then immediate, two lazy captures
ALL = LAZY + IMM + SEQ

def fixfen(f):
    p = f.split()
    return " ".join(p + ["0", "1"][len(p) - 4:]) if len(p) < 6 else f

def gen_class_roots(starts, rng, per):
    """random walks; a walk prefers moves of classes still missing.  Returns {class: [root command, ...]}"""
    got = {c: [] for c in ALL}
    budget = 40000
    while budget > 0 and any(len(v) < per for v in got.values()):
        budget -= 1
        f = rng.choice(starts); b = chess.Board(f); mv = []; prev = None; prev_cap = False
        for ply in range(rng.randint(1, 60)):
            legal = list(b.legal_moves)
            if not legal: break
            need = [m for m in legal if len(got[move_class(b, m)]) < per]
            m = rng.choice(need) if need and rng.random() < 0.7 else rng.choice(legal)
            c = move_class(b, m); lz = c in LAZY
            b.push(m); mv.append(m.uci())
            if b.is_game_over(): break
            cmd = f"position fen {f} moves {' '.join(mv)}"
            keys = [c]
            if prev is not None:
                if not prev and lz: keys.append("imm>lazy")
                if prev and not lz: keys.append("lazy>imm")
                if prev and lz and "x-" not in c and prev_cap: keys.append("lazy>lazy-x")
            for k in keys:
                if len(got[k]) < per: got[k].append(cmd)
            prev, prev_cap = lz, (lz and not c.endswith("x-"))
    return got

def long_game():
    """more than MAXGAME - 300 plies: the position command drops the old history; ends with a lazy capture"""
    shuffle = ["g1f3", "g8f6", "f3g1", "f6g8"] * ((MAXGAME - 300) // 4 + 2)
    return "position startpos moves " + " ".join(shuffle + ["e2e4", "d7d5", "e4d5"])

def build_roots(rng):
    gold = json.load(open(os.path.join(HERE, "golden_depth8.json")))["fens"][:NGOLD]
    ends = [fixfen(l.split("#")[0].strip()) for l in open(os.path.join(HERE, "endgames.epd")) if l.strip() and not l.startswith("#")][:NEND]
    roots = []
    for f in gold + ends:
        b = chess.Board(f); mv = []
        for _ in range(rng.randint(1, 4)):
            L = list(b.legal_moves)
            if not L: break
            m = rng.choice(L); b.push(m); mv.append(m.uci())
            if b.is_game_over(): mv.pop(); b.pop(); break
        if mv: roots.append(f"position fen {f} moves {' '.join(mv)}")
        roots.append(f"position fen {f}")                   # no moves, right after a root with a pending sum: a stale pend shows here
    got = gen_class_roots(gold + ends + [chess.STARTING_FEN], rng, PER)
    croots = []
    for c in ALL:
        for r in got[c]:
            croots.append(r); croots.append("position fen " + r.split()[2] + " " + " ".join(r.split()[3:8]))
    # two position commands with nothing between them (a GUI may send the position twice): the second one must not inherit the pending
    # sum of the first (setfen -> recompute_all clears pend)
    pend_roots = [r for c in LAZY for r in got[c][:1]]
    twice = []
    for i, r in enumerate(pend_roots):
        nxt = pend_roots[(i + 1) % len(pend_roots)]
        twice.append(r + "\n" + "position fen " + " ".join(nxt.split()[2:8]))
        twice.append(r + "\n" + nxt)
        twice.append(r + "\nposition startpos")
    return roots, got, croots, twice

def playable(cmd):
    t = cmd.splitlines()[-1].split()
    if t[1] == "startpos": b = chess.Board(); mv = t[3:] if len(t) > 2 else []
    else:
        b = chess.Board(" ".join(t[2:8])); mv = t[9:] if len(t) > 8 else []
    for m in mv: b.push_uci(m)
    return b

# ------------------------------------------------------------------ parts
def part_eval(engs, roots):
    lz, rf, pv = engs
    diff = []
    try:
        for r in roots:
            a, b_, c = lz.evaluate(r), rf.evaluate(r), pv.evaluate(r)
            if not (a == b_ == c): diff.append((r, a, b_, c))
        check(not diff, f"eval: {len(roots)} roots, lazy == ref == pv" + (f"; {len(diff)} differ, first: {diff[0]}" if diff else ""))
    except Stopped as e:
        check(False, f"eval: {why(e)} at: {e.cmd[:200]}")

def part_perft(lz, croots):
    try:
        lz.send("verify")
        n = 0; wrong = []
        for r in croots:
            if " moves " not in r: continue
            lz.perft(r, 3)
            b = playable(r)
            want = 0
            for m in list(b.legal_moves):
                b.push(m); want += b.legal_moves.count(); b.pop()
            got = lz.perft(r, 2)
            if got != want: wrong.append((r, got, want))
            n += 1
        lz.send("verify")
        check(not wrong, f"perft: {n} class roots, perft 3 with verify (every node == recompute_all), perft 2 == python-chess"
              + (f"; first mismatch {wrong[0]}" if wrong else ""))
    except Stopped as e:
        check(False, f"perft with verify: {why(e)} at: {e.cmd[:200]}")

def part_same(lz, rf, roots, depth):
    diffs = []; nodes = 0
    try:
        for r in roots:
            a = lz.search(r, f"go depth {depth}"); b_ = rf.search(r, f"go depth {depth}")
            if a != b_: diffs.append(r)
            m = re.search(r" nodes (\d+)", a[-2] if len(a) > 1 else ""); nodes += int(m[1]) if m else 0
        check(not diffs, f"same tree: {len(roots)} roots, depth {depth}, {nodes:,} nodes: lazy == ref"
              + (f"; {len(diffs)} differ, first: {diffs[0][:200]}" if diffs else ""))
    except Stopped as e:
        check(False, f"same tree: {why(e)} at: {e.cmd[:200]}")

def run_checker(path, roots, go, opts=()):
    """-> None (all ran) or the Stopped exception"""
    e = Eng(path, opts)
    try:
        for r in roots: e.search(r, go)
    except Stopped as s:
        return s
    finally:
        e.close()
    return None

def main():
    rng = random.Random(A.seed)
    tmp = tempfile.mkdtemp(prefix="t_pairs_")
    try:
        t0 = time.time()
        lazy = build1(tmp, "lazy", PAIRS)
        ref = build1(tmp, "ref", PAIRS + ["-DPAIRS_LAZY=0"])
        pv = build1(tmp, "pv", PAIRS + ["-DPAIRVERIFY"])
        pvmt = buildn(tmp, "pvmt", PAIRS + ["-DPAIRVERIFY", "-DUNITTEST"], A.units) if A.units > 1 else None
        print(f"builds: {time.time() - t0:.0f} s", flush=True)

        roots, got, croots, twice = build_roots(rng)
        lg = long_game()
        if len(lg) + 1 >= 32768: die("long game command longer than LINEMAX")
        allroots = roots + croots + twice + [lg, "position startpos"]
        if A.keep: open(os.path.join(tmp, "roots.txt"), "w").write("\n".join(allroots) + "\n")

        # 1. coverage
        miss = [c for c in ALL if not got[c]]
        thin = [c for c in ALL if 0 < len(got[c]) < PER]
        check(not miss, f"coverage: {sum(1 for c in ALL if got[c])} / {len(ALL)} move classes as the last move of a root"
              + (f"; missing: {' '.join(miss)}" if miss else "") + (f"; fewer than {PER}: {' '.join(thin)}" if thin else ""))

        # 2. eval
        engs = [Eng(lazy), Eng(ref), Eng(pv)]
        part_eval(engs, allroots)
        for e in engs: e.close()

        # 3. perft with verify
        e = Eng(lazy); part_perft(e, croots); e.close()

        # 4. same tree
        a, b_ = Eng(lazy), Eng(ref)
        part_same(a, b_, allroots, DEPTH)
        a.close(); b_.close()

        # 5. checker
        s = run_checker(pv, allroots, f"go depth {DEPTH - 1}")
        check(s is None, f"checker: {len(allroots)} roots, depth {DEPTH - 1}, pair_verify at every make / unmake / null / eval"
              + ("" if s is None else f"; {why(s)} at: {s.cmd[:200]}"))
        s = run_checker(pv, croots[::2], "go nodes 20000")
        check(s is None, "checker: go nodes 20000 (searches stopped in the middle of a tree)" + ("" if s is None else f"; {why(s)} at: {s.cmd[:200]}"))
        if pvmt:
            sub = croots[::4] + [lg]
            for k in range(1, A.units):
                s = run_checker(pvmt, sub, f"go depth {DEPTH - 2}", [("Unit", k)])
                check(s is None, f"checker: helper unit {k} (position handed over with its pending sum), {len(sub)} roots"
                      + ("" if s is None else f"; {why(s)} at: {s.cmd[:200]}"))
            s = run_checker(pvmt, sub, "go nodes 200000", [("Threads", A.units)])
            check(s is None, f"checker: Threads {A.units}, {len(sub)} roots, go nodes 200000" + ("" if s is None else f"; {why(s)} at: {s.cmd[:200]}"))

        # 6. self-test: every deliberate fault must be stopped
        if not A.no_selftest:
            # roots that hold every class a fault needs: en passant, promotions, pawn captures of pieces, captures, and
            # the alternation of roots with and without a pending sum (stale pend)
            pick = []
            for c in ("ep-w", "ep-b", "promo-w", "promo-b", "promox-w", "promox-b", "wPxN", "bPxB", "wNxB", "bQxR", "wKxP", "lazy>imm", "imm>lazy"):
                for r in got[c][:1]: pick += [r, "position fen " + r.split()[2] + " " + " ".join(r.split()[3:8])]
            pick += twice[:12] + roots[:12 if A.quick else 40]
            for k in range(1, 9):
                br = build1(tmp, f"break{k}", PAIRS + ["-DPAIRVERIFY", f"-DPAIRBREAK={k}"])
                s = run_checker(br, pick, f"go depth {max(4, DEPTH - 2)}")
                check(s is not None and s.code == 22, f"self-test: fault PAIRBREAK={k} " + ("found (exit 22)" if s is not None and s.code == 22
                      else ("NOT found" if s is None else f"stopped otherwise: {why(s)}")))
                os.remove(br)

        # 7. tablebases
        if A.syzygy:
            tbv = build1(tmp, "pv_tbv", PAIRS + ["-DPAIRVERIFY", "-DTBVERIFY"])
            few = [r for r in allroots if len(playable(r).piece_map()) <= 7]
            s = run_checker(tbv, few, f"go depth {DEPTH}", [("SyzygyPath", A.syzygy)])
            check(s is None, f"tables: {len(few)} roots with at most 7 men, probes in the search (TBVERIFY + PAIRVERIFY)"
                  + ("" if s is None else f"; {why(s)} at: {s.cmd[:200]}"))
        print(f"t_pairs: {'PASSED' if bad == 0 else f'{bad} FAILED'} ({time.time() - t0:.0f} s)")
    finally:
        if A.keep: print("kept:", tmp)
        else: shutil.rmtree(tmp, ignore_errors=True)
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
