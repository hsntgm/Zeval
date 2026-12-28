#!/usr/bin/env python3
"""tools/spsa.py: the arithmetic, the scheduling, stop and resume.

1. Arithmetic: r at the last iteration is --r-end, the step is r_k * c_k, both sides are integers within the bounds, their means are
   theta +- c_k (rounding with one random number), and they always differ away from a bound.
2. Scheduling with simulated games that end in random order: every pair is counted once, no worker waits, a run finds the optimum of a
   quadratic strength function, also when a worker dies and when the run is stopped and resumed.
3. Engine (only when ENGINE is a -DTUNE build): engines that stay alive over changes of the options search the same trees as new ones; a
   short run with a stop (Ctrl-C) and --resume plays every pair and leaves no engine process behind.  The groups of tools/tune_group.py
   hold every option of the build exactly once, with bounds that spsa.py accepts.
  sh tests/build1.sh zeval_tune -DTUNE
  ENGINE=./zeval_tune python3 tests/t_spsa.py          (without ENGINE: parts 1 and 2)
Exit code 0 = no FAIL.
"""
import json, os, random, signal, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
SPSA = os.path.join(HERE, "..", "tools", "spsa.py")
sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(SPSA))
import match, spsa, tune_group  # noqa: E402
INF = float("inf")
bad = 0


def chk(name, ok, info=""):
    global bad
    if not ok: bad += 1
    print(("PASS " if ok else "FAIL ") + name + ("" if ok or info == "" else "  [" + str(info)[:300] + "]"), flush=True)


# ---- 1. arithmetic
def arithmetic():
    N, P, R = 1000, 2, 0.02
    c0 = [8.0, 0.5, 1.5, 300.0]
    sp = spsa.Spsa([82.3, 4.2, -5.0, 7490.0], c0, [-INF] * 4, [INF] * 4, N, P, R, 1)
    ok = True
    for n in (0, 1, 2, 777, 2 * N - 1):
        k = n // P; step = sp.sides(n)[2]
        for i, c in enumerate(c0):
            ck = max(c / (k + 1) ** 0.101, 0.5); cend = max(c / N ** 0.101, 0.5)
            rk = R * cend ** 2 * ((0.1 * N + N) / (0.1 * N + k + 1)) ** 0.602 / ck ** 2
            ok &= abs(abs(step[i]) - rk * ck) < 1e-9 * rk * ck
            if k == N - 1: ok &= abs(rk - R) < 1e-12
    chk("schedule: the step is r_k * c_k, r is --r-end at the last iteration", ok)
    sums = [[0.0, 0.0] for _ in c0]; same = 0; sign = [0] * 4; both = 0; M = 40000
    sp.pairs = 10 ** 9                                                  # iteration 0 for every n
    for n in range(M):
        p, m, st = sp.sides(n)
        for i in range(4):
            d = 1 if st[i] > 0 else -1; sign[i] += d
            hi, lo = (p[i], m[i]) if d > 0 else (m[i], p[i])
            sums[i][0] += hi; sums[i][1] += lo; same += hi <= lo
        both += (st[0] > 0) == (st[1] > 0)
    err = max(max(abs(s[0] / M - t - c), abs(s[1] / M - t + c)) for s, t, c in zip(sums, sp.theta, c0))
    chk("rounding: the mean of both sides is theta +- c", err < 0.02, err)
    chk("rounding: the two sides always differ (c >= 0.5)", same == 0, same)
    chk("signs: balanced and independent", max(abs(x) for x in sign) < 4.5 * M ** 0.5 and abs(both - M / 2) < 2.25 * M ** 0.5, (sign, both))
    b = spsa.Spsa([1.0, 9.6], [2.0, 2.0], [1, -INF], [20, 10], N, P, R, 1); vals = [b.sides(n)[:2] for n in range(2000)]
    chk("bounds: no value outside [min, max]", all(1 <= s[0] <= 20 and s[1] <= 10 and all(isinstance(x, int) for x in s) for v in vals for s in v))
    b.update([0.0, 5.0], 1.0); chk("bounds: theta stays within [min, max]", b.theta == [1.0, 10], b.theta)
    chk("a pair is the same pair in every run", spsa.Spsa([5.0], [1.0], [-INF], [INF], N, P, R, 7).sides(123) == spsa.Spsa([5.0], [1.0], [-INF], [INF], N, P, R, 7).sides(123))


# ---- 2. scheduling
class Fake:
    """stands in for spsa.Workers: n jobs in flight, one ends at a time in random order; strength = -sum(((x - OPT) / W)^2) Elo"""
    OPT = {"T0": 100.0, "T62": 6.0}; W = {"T0": 5.0, "T62": 0.6}
    seen = []; low = 10 ** 9; die = 0; stop_after = 0
    def __init__(self, n, *args): self.idle = list(range(n)); self.n = n; self.jobs = []; self.rng = random.Random(3); self.k = 0
    def close(self): pass
    def give(self, tag, job): self.jobs.append((tag, job, self.idle.pop()))
    def elo(self, o): return -sum(((int(v) - self.OPT[k]) / self.W[k]) ** 2 for k, v in (x.split("=") for x in o))
    def results(self):
        self.k += 1; F = Fake
        if self.k < F.left: F.low = min(F.low, len(self.jobs))
        tag, (p, m, op), c = self.jobs.pop(self.rng.randrange(len(self.jobs))); self.idle.append(c)
        if F.die and self.k % F.die == 0: return [(tag, None)]
        F.seen.append((tag, op))
        if F.stop_after and self.k == F.stop_after: os.kill(os.getpid(), signal.SIGINT) if os.name != "nt" else signal.raise_signal(signal.SIGINT)
        e = (self.elo(p) - self.elo(m)) * 2 / 695                        # expected (points - points) / 2 of the pair
        return [(tag, (max(-1.0, min(1.0, self.rng.gauss(e, 0.1))), 0))]           # less noise than real games: the test is about the direction


def run(args):
    old = sys.argv; sys.argv = ["spsa.py", "engine", "--no-check", "--workers", "12"] + args
    try: spsa.main(); return 0
    except SystemExit as ex: return ex.code
    finally: sys.argv = old


def scheduling(tmp):
    real = spsa.Workers; spsa.Workers = Fake; out = os.path.join(tmp, "s.json")
    err = sys.stdout; sys.stdout = open(os.devnull, "w")
    base = ["--param", "T0=82,8,20,200", "--param", "T62=4,1,1,12", "--iters", "10000", "--pairs", "2", "--out", out]
    res = {}
    try:
        for name, die, stop in (("plain", 0, 0), ("a worker dies", 97, 0), ("stop and resume", 0, 7001)):
            Fake.seen = []; Fake.low = 10 ** 9; Fake.die = die; Fake.stop_after = stop; Fake.left = 20000 - 12
            rc = run(base); mid = None
            if stop:
                mid = (rc, json.load(open(out))); Fake.stop_after = 0; Fake.left = 0
                rc = run(base + ["--resume"])
            res[name] = (rc, json.load(open(out)), Fake.seen, Fake.low, mid)
        other = run(base[:-2] + ["--seed", "2", "--out", out, "--resume"])
    finally: sys.stdout.close(); sys.stdout = err; spsa.Workers = real
    for name, (rc, st, seen, low, mid) in res.items():
        chk(f"{name}: every pair counted once", rc in (0, None) and sorted(t for t, _ in seen) == list(range(20000)) and st["pairs_done"] == 20000
            and st["games"] == 40000 and st["iters"] == 10000 and len(st["history_full"]) == 10000 and not st["running"], (rc, len(seen), st["pairs_done"]))
        chk(f"{name}: finds the optimum (T0 100, T62 6)", abs(st["theta_mean"][0] - 100) < 2 and abs(st["theta_mean"][1] - 6) < 0.3, st["theta_mean"])
        if not mid: chk(f"{name}: all 12 workers have a pair all the time", low == 12, low)
        else: chk(f"{name}: the stop keeps the running pairs", mid[0] == 130 and mid[1]["pairs_done"] == 7001 and len(mid[1]["running"]) == 11 and mid[1]["next"] == 7012, (mid[0], mid[1]["pairs_done"], mid[1]["running"], mid[1]["next"]))
    chk("every pair has its own opening", len({o for _, o in res["plain"][2]}) == 20000)
    chk("--resume refuses other arguments", isinstance(other, str) and "seed" in other, other)


# ---- 3. engine
def nodes(e, fens, depth):
    out = []
    for f in fens:
        e.newgame(); e.send("position fen " + f); e.send(f"go depth {depth}"); n = 0
        while True:
            t = e.readline(60).split()
            if "nodes" in t: n = int(t[t.index("nodes") + 1])
            if t[:1] == ["bestmove"]: break
        out.append((n, t[1]))
    return out


def engine(eng, tmp):
    slots = spsa.engine_slots(eng)
    if not slots: chk("ENGINE is a -DTUNE build", False); return
    groups = tune_group.GROUPS; held = sorted(t for g in groups.values() for t in tune_group.options(g))
    chk("tools/tune_group.py: every option of the build is in one group", len(held) == len(set(held)) and set(held) ^ set(slots) <= tune_group.SWITCHED - set(slots),
        set(held) ^ set(slots))
    chk("tools/tune_group.py: --only takes lists and ranges", tune_group.parse_only("T2, T93-T95,6") == {2, 6, 93, 94, 95}
        and tune_group.label({2, 93, 94, 95}) == "_T2_T93-T95" and tune_group.label(set()) == "")
    off = [t for g in groups.values() if g["kind"] == "spsa" for t, (c, lo, hi) in g["params"].items()
           if t in slots and not (lo <= slots[t] <= hi and hi - lo >= 2 * c * g["iters"] ** 0.101)]
    chk("tools/tune_group.py: the defaults are within the bounds, the bounds wider than the first step", not off, off)
    names = [f"T{n}" for n in sorted(slots) if n not in spsa.TM_SLOTS | spsa.CACHED_SLOTS]
    rng = random.Random(4); live = match.Eng(eng); diff = []; trees = set()
    for i in range(12):
        o = [f"{m}={max(1, round(slots[int(m[1:])] * rng.uniform(0.7, 1.4)))}" if slots[int(m[1:])] > 0 else f"{m}={slots[int(m[1:])]}" for m in names]
        spsa.set_options(live, o); new = match.Eng(eng, ";".join(o))
        a, b = nodes(live, spsa.CHECK_FENS, 9), nodes(new, spsa.CHECK_FENS, 9); new.quit(); trees.add(str(a))
        if a != b: diff.append((i, a, b))
    live.quit()
    # a FAIL here: a cache of the engine keeps a product of a T constant over ucinewgame: clear it there, or add the slot to spsa.CACHED_SLOTS
    chk(f"an engine that stays alive searches the trees of a new one ({len(names)} options, 12 sets, {len(trees)} different trees)", not diff and len(trees) > 6, diff)
    out = os.path.join(tmp, "e.json"); mark = os.path.join(tmp, "spsa_test_engine" + (".exe" if os.name == "nt" else ""))
    with open(eng, "rb") as f, open(mark, "wb") as g: g.write(f.read())
    os.chmod(mark, 0o755)
    cmd = [sys.executable, SPSA, mark, "--param", "T0=82,8,20,200", "--param", "T62=4,1,1,12", "--iters", "10", "--pairs", "2", "--tc", "0.5+0.005", "--workers", "2",
           "--no-check", "--out", out, "--opt", "Hash=4"]
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    if os.name != "nt":                                                   # a console Ctrl-C cannot be sent to one process group under Windows
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **group); time.sleep(8); os.killpg(p.pid, signal.SIGINT)
        txt = p.communicate(timeout=30)[0]; st = json.load(open(out))
        chk("Ctrl-C saves the state and ends the run", p.returncode == 130 and "--resume" in txt and "Traceback" not in txt and 0 < st["pairs_done"] < 20 and len(st["running"]) in (1, 2) and st["fails"] == 0,
            (p.returncode, txt[-250:], st["pairs_done"], st["running"], st["fails"]))
        cmd.append("--resume")
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300); st = json.load(open(out))
    chk("a real run ends with every pair played and no failure", p.returncode == 0 and "SPSADONE" in p.stdout and st["pairs_done"] == 20 and st["fails"] == 0, p.stdout[-300:])
    if os.name != "nt":
        time.sleep(1); left = subprocess.run(["pgrep", "-f", mark], capture_output=True, text=True).stdout.split()
        chk("no engine process is left", not left, left)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory() as tmp:
        arithmetic(); scheduling(tmp)
        if os.environ.get("ENGINE"): engine(os.environ["ENGINE"], tmp)
        else: print("note: ENGINE is not set: the engine part is skipped")
    print("PASSED" if bad == 0 else f"FAILED ({bad})")
    sys.exit(1 if bad else 0)
