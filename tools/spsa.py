#!/usr/bin/env python3
"""SPSA tuning of the numeric options T<n> of a -DTUNE build (search margins T0 .. T19, evaluation constants T20 .. T39, endgame scale T40 .. T57, qsearch delta margin T58, continuation history T59 .. T61,
further search constants T62 .. T79, time curve T80 .. T84, history feedback T85 .. T86,
king danger conversion T87 .. T88 (EV_KS2), quiet-move SEE margin T89 (SEE_PQ 2), quiescence SEE limit T90
(QS_SEEM), stop point with movestogo T91 (TM_MTG), double extension margin T92 (SE_DBL), malus scales T93 .. T95, weights of the move order T96, T99,
correction sum T97, T98, bonus of a TT cutoff T100, value of a reverse futility cutoff T101, parent malus T102, share of the best move in the time management T103, T104 (TM_EFFORT 2): see tune_def
in src/p5_main.asm).

The unit of work is a game pair (colours swapped, same opening) between theta + c_k*delta and theta - c_k*delta with the same engine binary;
delta = random signs, new for every pair.  Each of the --workers processes plays one pair after the other: a worker that has finished gets the
next pair at once, from the theta of that moment, so no core waits for the others.  A finished pair moves theta along delta by
r_k * c_k * result, result = (points of the + side - points of the - side) / 2 in [-1, +1] (+1: the + side won both games).  In a tool that counts wins
minus losses (-2 .. +2 per pair) the same step has half the r.
An iteration is --pairs pairs; it only sets the schedule: pair n belongs to iteration k = n / pairs, with
c_k = c / (k + 1)^0.101, a_k = a / (A + k + 1)^0.602, A = iters / 10, r_k = a_k / c_k^2, and a chosen so that r at the last iteration equals --r-end.
The options are integers.  Both sides of a pair are rounded with one random number u: floor(value + u), so the mean of what is played is theta
+- c_k also for a constant of a few units, and the two sides differ by 2 c_k on average.  c_k does not fall below 0.5: the two sides always differ
(except at a bound).  Negative values work too: the -DTUNE build accepts "setoption name Tn value -5".
An engine failure (crash, illegal move, no answer, time forfeit; tests/match.py adj="fail") loses the game as in match.py and is counted and
reported (fails=), so that a parameter region that breaks the engine is seen.  The two engines of a worker stay alive from pair to pair; they are
started again after a failure, and for every pair when T88 is tuned (its product is kept in the shelter cache, which ucinewgame does not clear).
Games use tests/match.py (Eng / play / openings), so the time controls and adjudication are those of match.py,
but a game is won at |score| >= --win-cp 400 for 6 plies (match.py: 700).

usage:  python3 tools/spsa.py ENGINE --param T0=68,8 --param T4=94,10 ... [--iters 750] [--pairs 2] [--movetime 20 | --tc 10+0.1]
                                     [--workers N] [--r-end 0.02] [--seed 1] [--out spsa.json] [--epd tests/endgames.epd --no-adj]
        --param Tn=start,c[,min,max]   start value, perturbation c of the first iteration (in the parameter's own
                             units, at least 0.5; it falls to c / iters^0.101 at the last one, which should be about 10 to 15 % of the value: for
                             10000 iterations give 2.5 times that; the start of the run prints both) and optional bounds: theta and both
                             perturbed values stay within [min, max] (a divisor or a window that must not reach 0, a margin that must stay > 0)
        --avg-last N         the result also gives the mean of theta over the last N iterations (default: the last fifth), which is less
                             noisy than the final point
        --no-check           skip the start-up check: every parameter must be an option of the engine (a -DTUNE build declares the
                             slots its code uses), and a search to depth 9 on 4 positions with start - c and start + c is compared (no
                             difference only gives a note: a parameter may act only in some positions or deeper searches)
        --book auto|random|FILE   start positions as tests/match.py --book (default auto: tests/books/noob_3moves.epd when present)
        --iters, --pairs     iterations x pairs = the number of pairs; the load of the cores does not depend on --pairs
        --workers            pairs played at the same time (default: one per logical processor)
        --opt "Hash=16"      UCI options for both sides (';'-separated)
The result (rounded theta, history) is written to --out every 30 seconds, at the end and on Ctrl-C (atomically); --resume continues a run from that
file: the pairs that were running are played again (opening, signs and rounding of pair n depend on --seed and n only).  Verify it with an SPRT (tests/match.py --optA "T0=..;T4=..").
A few thousand games only move the parameters coarsely; real runs use tens of thousands.
Parameters that do nothing in the default -DTUNE build (their switch is off; build with the switch on to tune them): T17 (EVALDIFF_HIST),
T18 (NMP_VER), T19 (IIR_CUT; the live IIR depth is T77), T28 / T29 (EV_LAZY), T30 (EV_R50), T31 .. T39 (EV_INIT), T59 (CH_LMR) and
T103 / T104 (TM_EFFORT 2, which replaces T15); T105 .. T127 are unused.  The build does not declare them as options, and the start-up check refuses them.
T12 .. T16, T80 .. T84, T91, T103 and T104 are time-management constants: they act only with --tc (go wtime / btime), not with --movetime (refused);
T91 acts only with movestogo, that is with a repeating control (--tc 40/10; refused without the moves).  Adjudication (win / draw by the engines' own scores) leans towards the engine's own judgement: for
evaluation constants (T20 .. T57) use --no-adj.
"""
import argparse, hashlib, json, math, multiprocessing, os, random, signal, sys, time
from multiprocessing.connection import wait

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tests"))
import match  # noqa: E402


def start(engine, fixed):
    """an engine, tried again a few times: a stalled start (loaded or paused machine) is not fatal"""
    for _ in range(3):
        try: return match.Eng(engine, fixed, detach=True)
        except RuntimeError: time.sleep(2)
    return match.Eng(engine, fixed, detach=True)


def set_options(e, setopts):
    for o in setopts: e.send("setoption name {} value {}".format(*o.split("=")))
    e.send("isready"); e.wait("readyok", 60)


def serve(conn, engine, fixed, mode, adj, win_cp, keep):
    """worker process: (options of the + side, of the - side, start position) -> (result of the pair, engine failures) or an error text.
    keep: the engines stay alive for the next pair"""
    signal.signal(signal.SIGINT, signal.SIG_IGN)                        # Ctrl-C is handled by the main process
    e = []
    while True:
        try: opt_p, opt_m, opening = conn.recv()
        except (EOFError, OSError): break
        try:
            try:
                if not e: raise RuntimeError("not started")
                for x, o in zip(e, (opt_p, opt_m)): set_options(x, o)
            except RuntimeError:                                         # first pair, or an engine that died between two pairs
                for x in e: x.quit()
                e = []
                for o in (opt_p, opt_m): e.append(start(engine, fixed)); set_options(e[-1], o)
            r1, w1 = match.play(e[0], e[1], opening, mode, None, adj, win_cp)
            r2, w2 = match.play(e[1], e[0], opening, mode, None, adj, win_cp)
            fails = (w1 == "fail") + (w2 == "fail")
            if fails or not keep:                                        # after a failure a late answer must not reach the next game
                for x in e:
                    if fails: x.p.kill()
                    x.quit()
                e = []
            res = (r1 - r2, fails)                                       # (points of the + side - of the - side) / 2 = r1 + (1 - r2) - 1: both are White's score
        except (RuntimeError, OSError) as ex: res = f"cannot run {engine}: {ex}"
        try: conn.send(res)
        except OSError: break                                            # the main process is gone
    for x in e: x.quit()


class Workers:
    """n processes, each with one job at a time"""
    def __init__(self, n, *args):
        self.ctx = multiprocessing.get_context("spawn"); self.args = args; self.deaths = 0
        self.idle = []; self.busy = {}; self.procs = {}                  # connections; busy: connection -> tag of its job
        for _ in range(n): self.add()

    def add(self):
        here, there = self.ctx.Pipe()
        p = self.ctx.Process(target=serve, args=(there,) + self.args, daemon=True)
        p.start(); there.close(); self.procs[here] = p; self.idle.append(here)

    def give(self, tag, job):
        c = self.idle.pop()
        try: c.send(job)
        except OSError: pass                                             # a dead worker: results() sees the end of its pipe
        self.busy[c] = tag

    def results(self):
        """[(tag, result)] of the jobs that have ended, after at most a second (Ctrl-C does not end a wait under Windows); None = worker died"""
        out = []
        for c in wait(list(self.busy), 1.0):
            tag = self.busy.pop(c)
            try: r = c.recv()
            except (EOFError, OSError):
                self.deaths += 1; self.procs.pop(c).join(5); c.close()
                if self.deaths > 20: raise SystemExit("the worker processes keep dying (memory?)")
                self.add(); out.append((tag, None)); continue
            if isinstance(r, str): raise SystemExit(r)
            self.idle.append(c); out.append((tag, r))
        return out

    def close(self):
        for p in self.procs.values(): p.terminate()
        for p in self.procs.values(): p.join(5)


class Spsa:
    """the arithmetic: the two sides of pair n and the step for its result"""
    def __init__(self, theta, c0, lo, hi, iters, pairs, r_end, seed):
        self.theta = list(theta); self.c0 = c0; self.lo = lo; self.hi = hi; self.pairs = pairs; self.seed = seed
        self.A = 0.1 * iters
        c_end = [max(c / iters ** 0.101, 0.5) for c in c0]
        self.a = [r_end * c * c * (self.A + iters) ** 0.602 for c in c_end]   # r_k = a_k / c_k^2 is r_end at the last iteration

    def sides(self, n):
        """pair n: (values of the + side, of the - side, the step of theta for a result of +1)"""
        k = n // self.pairs
        rng = random.Random(self.seed * 1000003 + n)
        plus, minus, step = [], [], []
        for t, c, a, l, h in zip(self.theta, self.c0, self.a, self.lo, self.hi):
            ck = max(c / (k + 1) ** 0.101, 0.5)
            d = rng.choice((-1, 1)); u = rng.random()
            for side, x in ((plus, t + ck * d), (minus, t - ck * d)):
                v = math.floor(x + u)
                if v < l: v = math.ceil(l)
                if v > h: v = math.floor(h)
                side.append(v)
            step.append(a / (self.A + k + 1) ** 0.602 / ck * d)          # r_k * c_k * delta
        return plus, minus, step

    def update(self, step, res):
        self.theta = [min(h, max(l, t + s * res)) for t, s, l, h in zip(self.theta, step, self.lo, self.hi)]


TM_SLOTS = set(range(12, 17)) | set(range(80, 85)) | {91, 103, 104}   # time-management constants: they act with a clock only
MTG_SLOTS = {91}                                             # ... and T91 with movestogo only (a repeating control)
CACHED_SLOTS = {88}                                          # constants inside a cache that ucinewgame does not clear (KS2_EGS, shelter cache): new engines per pair
CHECK_FENS = ["r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
              "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
              "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
              "r2q1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP3PPP/R2QKB1R w KQ - 0 9"]


CHECK_DEPTH = 9
CHECK_TIMEOUT = 300     # seconds for one start-up search: an engine that stops answering is reported, not waited for


def engine_slots(engine):
    """{n: current value} of the options T<n> the engine declares (a -DTUNE build declares the slots its code uses)"""
    try: e = match.Eng(engine)
    except RuntimeError as ex: raise SystemExit(f"start-up check: {engine}: {ex}")
    slots = {}
    try:
        e.send("uci")
        end = time.time() + 60
        while True:
            if time.time() > end: raise RuntimeError("timeout waiting uciok")
            t = e.readline(1.0).split()
            if t[:1] == ["uciok"]: break
            if len(t) >= 6 and t[:2] == ["option", "name"] and t[2][:1] == "T" and t[2][1:].isdigit() and "default" in t:
                slots[int(t[2][1:])] = int(t[t.index("default") + 1])
    except RuntimeError as ex: raise SystemExit(f"start-up check: {engine}: {ex}")
    finally: e.quit()
    return slots


def nodes_with(engine, setopts):
    """total nodes of a depth-9 search on CHECK_FENS with the given 'Tn=v' options"""
    try: e = match.Eng(engine, ";".join(setopts))
    except RuntimeError as ex: raise SystemExit(f"start-up check: {engine}: {ex}")
    total = 0
    try:
        for fen in CHECK_FENS:
            e.newgame(); e.send("position fen " + fen); e.send(f"go depth {CHECK_DEPTH}")
            end = time.time() + CHECK_TIMEOUT; last = 0
            while True:
                if time.time() > end: raise RuntimeError(f"no bestmove within {CHECK_TIMEOUT} s")
                line = e.readline(1.0); t = line.split()
                if "nodes" in t: last = int(t[t.index("nodes") + 1])
                if line.startswith("bestmove"): break
            total += last
    except RuntimeError as ex: raise SystemExit(f"start-up check: {engine}: {ex}")
    finally: e.quit()
    return total


def check_active(engine, names, theta, c0, lo, hi):
    """refuse a parameter the build does not use (not declared as an option); note one that a short search does not see"""
    slots = engine_slots(engine)
    if not slots:
        raise SystemExit(f"start-up check: {engine} declares no T options: not a -DTUNE build, or one older than this check "
                         "(build with NASMFLAGS=-DTUNE; --no-check skips the check)")
    dead = [n for n in names if int(n[1:]) not in slots]
    if dead:
        raise SystemExit(f"start-up check: this build of {engine} does not use {', '.join(dead)}: the code that reads it is behind a switch "
                         "that is off (see the list at the top of tools/spsa.py and tune_def in src/p5_main.asm; build with the switch on)")
    quiet = []
    for n, t, c, l, h in zip(names, theta, c0, lo, hi):
        if int(n[1:]) in TM_SLOTS: continue                       # a clock only: a fixed-depth search never reads them
        a = int(round(max(l, t - c))); b = int(round(min(h, t + c)))
        if a == b or nodes_with(engine, [f"{n}={a}"]) == nodes_with(engine, [f"{n}={b}"]): quiet.append(n)
    if quiet:
        print(f"start-up check: note: a depth-{CHECK_DEPTH} search of {len(CHECK_FENS)} positions does not change with {', '.join(quiet)} "
              "(start - c against start + c).  The build uses them, so they act only in some positions (endgames, rare thresholds) or in "
              "deeper searches; the run goes on.", flush=True)
    print(f"start-up check: this build uses all {len(names)} parameters", flush=True)


def opts(names, vals):
    return [f"{n}={int(round(v))}" for n, v in zip(names, vals)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("engine")
    ap.add_argument("--param", action="append", required=True, help="Tn=start,c[,min,max]")
    ap.add_argument("--iters", type=int, default=750)
    ap.add_argument("--pairs", type=int, default=2)
    ap.add_argument("--movetime", type=int, default=20)
    ap.add_argument("--tc", default="")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1, help="pairs played at the same time (default: one per logical processor)")
    ap.add_argument("--opt", default="", help='UCI options for both sides, e.g. "Hash=16;Move Overhead=5"')
    ap.add_argument("--win-cp", type=int, default=400, help="a game is adjudicated as won at this |score| for 6 plies (tests/match.py: 700)")
    ap.add_argument("--r-end", type=float, default=0.02)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default="spsa.json")
    ap.add_argument("--epd", default="", help="start positions from a FEN / EPD file (tests/match.py --epd) instead of random openings")
    ap.add_argument("--no-adj", action="store_true", help="no win / draw adjudication (tests/match.py --no-adj)")
    ap.add_argument("--resume", action="store_true", help="continue the run of --out (same arguments) from its last saved iteration")
    ap.add_argument("--avg-last", type=int, default=0, help="mean of theta over the last N iterations in the result (0 = the last fifth)")
    ap.add_argument("--no-check", action="store_true", help="skip the start-up check that every parameter changes the search")
    ap.add_argument("--book", default="auto", help="start positions: auto (tests/books/noob_3moves.epd when present), random, or an EPD file")
    a = ap.parse_args()
    names, theta, c0, lo, hi = [], [], [], [], []
    for p in a.param:
        n, _, rest = p.partition("=")
        f = rest.split(",")
        n = n.strip()
        if not (n[:1] in "Tt" and n[1:].isdigit()) or len(f) not in (2, 4):
            raise SystemExit(f"--param {p!r}: expected Tn=start,c or Tn=start,c,min,max")
        try:
            names.append(n.upper()); theta.append(float(f[0])); c0.append(float(f[1]))
            lo.append(float(f[2]) if len(f) == 4 else -float("inf")); hi.append(float(f[3]) if len(f) == 4 else float("inf"))
        except ValueError: raise SystemExit(f"--param {p!r}: start, c, min and max must be numbers")
        if not lo[-1] <= theta[-1] <= hi[-1]: raise SystemExit(f"--param {p!r}: start outside [min, max]")
        if hi[-1] - lo[-1] < 2 * c0[-1]: raise SystemExit(f"--param {p!r}: [min, max] narrower than 2 c")
    if len(set(names)) != len(names): raise SystemExit("--param: a parameter is given twice")
    if a.iters < 1 or a.pairs < 1 or a.workers < 1: raise SystemExit("--iters, --pairs and --workers must be >= 1")
    if a.r_end <= 0: raise SystemExit("--r-end must be > 0")
    for n, c in zip(names, c0):
        if c < 0.5: raise SystemExit(f"--param {n}: c must be >= 0.5 (the options are integers)")
    for n, l, h in zip(names, lo, hi):
        if l > -float("inf") and math.floor(h) <= math.ceil(l): raise SystemExit(f"--param {n}: fewer than two integers in [min, max]")
    if a.win_cp < 1: raise SystemExit("--win-cp must be >= 1")
    if a.workers > (os.cpu_count() or 1): print(f"WARNING: {a.workers} workers > {os.cpu_count()} logical processors: the clocks are distorted", flush=True)
    for o in filter(None, (x.strip() for x in a.opt.split(";"))):
        if "=" not in o: raise SystemExit(f"--opt {o!r}: expected Name=value")
        if o.partition("=")[0].strip().upper() in names: raise SystemExit(f"--opt {o!r}: this option is tuned with --param")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)   # the folder of --out (e.g. results\) need not exist yet
    mode = ("tc",) + match.parse_tc(a.tc) if a.tc else ("movetime", a.movetime)
    tm = [n for n in names if int(n[1:]) in TM_SLOTS]
    if tm and not a.tc: raise SystemExit(f"--param {', '.join(tm)}: time-management constants act only with --tc (a clock), not with --movetime")
    mtg = [n for n in names if int(n[1:]) in MTG_SLOTS]
    if mtg and len(mode) < 4: raise SystemExit(f"--param {', '.join(mtg)}: acts only with movestogo: use a repeating control (--tc 40/10)")
    if not a.no_check and not a.resume: check_active(a.engine, names, theta, c0, lo, hi)
    N = a.iters
    total = N * a.pairs
    if a.resume and a.book == "auto" and os.path.exists(a.out):
        try: old_args = json.load(open(a.out)).get("args") or {}
        except (OSError, ValueError): old_args = {}
        if "book" not in old_args: a.book = "random"                 # a run started before --book (random openings) resumes as it began
    book = "" if a.epd or a.book == "random" else (a.book if a.book != "auto" else (match.BOOK if os.path.isfile(match.BOOK) else ""))
    if book and not os.path.isfile(book): raise SystemExit(f"--book {book!r} not found")
    if a.epd: ops = match.epd_starts(a.epd, total, a.seed)
    elif book: ops = match.book_starts(book, total, a.seed)
    else: ops = match.get_openings(total, 0, a.seed, a.engine, 8, 90)
    print(f"spsa: {len(names)} parameters, {N} iterations x {a.pairs} pairs = {2 * total} games, {a.workers} workers, start positions: "
          + (a.epd if a.epd else (f"book {os.path.basename(book)}" if book else "random openings")), flush=True)
    print("c at the first and the last iteration: " + "  ".join(f"{n} {c:g} -> {max(c / N ** 0.101, 0.5):.3g}" for n, c in zip(names, c0)), flush=True)
    run_args = {"start": theta[:], "c": c0, "iters": N, "pairs": a.pairs, "seed": a.seed, "r_end": a.r_end, "mode": list(mode), "epd": a.epd, "no_adj": a.no_adj}
    if any(x != -float("inf") for x in lo) or any(x != float("inf") for x in hi): run_args["bounds"] = [[l if l > -float("inf") else None, h if h < float("inf") else None] for l, h in zip(lo, hi)]
    if book: run_args["book"] = os.path.basename(book)
    if a.opt: run_args["opt"] = a.opt
    if a.win_cp != 700: run_args["win_cp"] = a.win_cp
    exe = match.resolve(a.engine)[0]
    build = hashlib.sha256(open(exe, "rb").read()).hexdigest() if os.path.isfile(exe) else ""
    hist = []; done = nxt = fails = 0; again = []                        # pairs finished, the next new pair, pairs to play again after a stop
    if a.resume:
        if not os.path.exists(a.out): raise SystemExit(f"--resume: {a.out} does not exist")
        st = json.load(open(a.out))
        if st.get("names") != names or "theta_float" not in st:
            raise SystemExit(f"--resume: {a.out} belongs to another parameter set")
        old = st.get("args")
        if old is not None and old != json.loads(json.dumps(run_args)):
            new = json.loads(json.dumps(run_args)); diff = ", ".join(k for k in sorted(set(new) | set(old)) if old.get(k) != new.get(k))
            raise SystemExit(f"--resume: {a.out} was started with other arguments ({diff}); a resumed run must use the same ones")
        if st.get("engine", build) != build: print(f"WARNING: {a.engine} is not the build that {a.out} was started with", flush=True)
        theta = list(st["theta_float"]); hist = st.get("history_full", []); fails = st.get("fails", 0)
        done = st.get("pairs_done", st["iters"] * a.pairs); nxt = st.get("next", done); again = st.get("running", [])
        print(f"resumed after {2 * done} of {2 * total} games", flush=True)
    sp = Spsa(theta, c0, lo, hi, N, a.pairs, a.r_end, a.seed)

    def save(running, tries):
        navg = min(len(hist), a.avg_last if a.avg_last > 0 else max(1, len(hist) // 5))
        mean = [sum(h[i] for h in hist[-navg:]) / navg for i in range(len(names))] if hist else sp.theta
        out = {"names": names, "theta": [int(round(x)) for x in sp.theta], "theta_float": sp.theta, "iters": done // a.pairs,
               "games": 2 * done, "pairs_done": done, "next": nxt, "running": sorted(running), "fails": fails, "args": run_args, "engine": build,
               "history": hist[::10], "history_full": hist, "mean_last": navg, "theta_mean": [round(x, 2) for x in mean],
               "theta_mean_int": [int(round(x)) for x in mean]}
        match.save_state(a.out, out, tries)                              # atomic: an interrupted run leaves the last complete state

    def hms(x): return f"{int(x) // 3600}:{int(x) // 60 % 60:02d}:{int(x) % 60:02d}"
    t0 = t_save = time.perf_counter(); done0 = done; steps = {}
    w = Workers(min(a.workers, max(1, total - done)), a.engine, a.opt, mode, not a.no_adj, a.win_cp,
                not any(int(n[1:]) in CACHED_SLOTS for n in names))
    stop = []                                                            # a flag, not KeyboardInterrupt: that could lose the pair being counted
    old_handler = signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    try:
        while done < total and not stop:
            while w.idle and (again or nxt < total):
                if again: n = again.pop(0)
                else: n = nxt; nxt += 1
                plus, minus, steps[n] = sp.sides(n)
                w.give(n, (opts(names, plus), opts(names, minus), ops[n % len(ops)]))
            for n, r in w.results():
                step = steps.pop(n)
                if r is None: again.append(n); continue                  # its worker died: played again
                sp.update(step, r[0]); fails += r[1]; done += 1
                if done % a.pairs == 0: hist.append([round(x, 2) for x in sp.theta])
                if done % (10 * a.pairs) == 0 or done == total:
                    t = time.perf_counter() - t0; rate = (done - done0) / t
                    print(f"iter {done // a.pairs}/{N}  games {2 * done}  " + "  ".join(f"{m}={x:.1f}" for m, x in zip(names, sp.theta))
                          + (f"  fails={fails}" if fails else "") + f"  ({hms(t)}, {rate * 7200:.0f} games/h, {hms((total - done) / rate)} left)", flush=True)
            if time.perf_counter() - t_save >= 30: save(list(steps) + again, 2); t_save = time.perf_counter()
        save(list(steps) + again, 200)
    finally:
        w.close(); signal.signal(signal.SIGINT, old_handler)
    if done < total:
        print(f"stopped after {2 * done} of {2 * total} games; the same command with --resume goes on from {a.out}", flush=True)
        sys.exit(130)
    theta = sp.theta
    navg = min(len(hist), a.avg_last if a.avg_last > 0 else max(1, len(hist) // 5))
    if hist:
        mean = [sum(h[i] for h in hist[-navg:]) / navg for i in range(len(names))]
        print("final  " + "  ".join(f"{n}={x:.1f}" for n, x in zip(names, theta)), flush=True)
        print(f"mean of the last {navg} iterations  " + "  ".join(f"{n}={x:.1f}" for n, x in zip(names, mean))
              + "   (verify: tests/match.py --optA \"" + ";".join(opts(names, mean)) + "\")", flush=True)
    print("SPSADONE", flush=True)


if __name__ == "__main__":
    main()
