#!/usr/bin/env python3
"""Tune one group of the options T<n> of a -DTUNE build with the settings that suit it.  Windows: tune.bat GROUP [options].

usage:  python3 tools/tune_group.py                      list the groups
        python3 tools/tune_group.py GROUP [options]      run one: search, time, movestogo (tools/spsa.py), ply, qsee (tests/match.py)
        --engine FILE     the -DTUNE build (default zeval_tune, under Windows zeval_tune.exe, in the root of the checkout)
        --workers N       games at the same time (default: search all logical processors but two, the other groups half of them)
        --resume          SPSA groups: go on after a stop (same options, --start is not needed again; --workers may change).  Matches always go on where they were
        --iters N         SPSA groups: iterations of two pairs (four games)
        --out FILE        SPSA groups: the state and result file (default results/spsa_GROUP.json, with --only also the options)
        --start FILE      SPSA groups: start from the result (theta_mean) of an earlier spsa.py run; options it does not have start at the default
        --only T2,T6      only these options of the group, also as a range (T93-T101); an SPSA run then has a result file of its own
        --tc TC           another time control than the one of the group
        --show            print the commands without running them
        Anything else goes to spsa.py / match.py, after the options given here, so it wins (e.g. --r-end 0.02).

The start value of every option is the default of the engine, read from the build: after a new default is set and the engine is built again, the
next run starts from it.  GROUPS has only the step and the bounds.  The step is c at the LAST iteration (about 10 to 15 % of the value);
spsa.py takes the first one, c * iters^0.101.
SPSA is for constants that change the search smoothly.  Whole plies and other coarse steps are played as matches, value against default, SPRT [0, 4]."""
import argparse, hashlib, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
SPSA = os.path.join(HERE, "spsa.py"); MATCH = os.path.join(ROOT, "tests", "match.py")
sys.path.insert(0, HERE)
import spsa  # noqa: E402  (it also puts tests/ on the path)
import sprt  # noqa: E402

GROUPS = {
    "search": {"kind": "spsa", "about": "continuous search constants: margins, reductions, history, move order, correction", "tc": "5+0.05", "iters": 10000, "r_end": 0.01,
               "params": {   # option: (c at the last iteration, min, max)
                   0: (8, 30, 200), 1: (6, 0, 120), 3: (24, 60, 400), 4: (10, 0, 250), 5: (10, 20, 250), 7: (900, 1000, 16000), 8: (20, 0, 400),
                   9: (30, 50, 800), 10: (12, 0, 250), 11: (2.4, 0, 40), 58: (20, 40, 500), 60: (350, 300, 9000), 64: (3, 3, 80), 65: (17, 20, 500),
                   66: (240, 300, 8000), 67: (2, 2, 60), 68: (250, 300, 8000), 69: (15, 15, 500), 70: (180, 200, 6000), 71: (60, 0, 1800),
                   72: (130, 800, 4500), 73: (2, 4, 80), 76: (1, 0, 16), 78: (12, -150, 80), 85: (180, 0, 6000), 86: (1.2, 0, 30), 89: (1.6, 1, 50),
                   92: (4.8, 1, 150), 93: (16, 32, 384), 94: (16, 32, 384), 95: (16, 32, 384), 96: (15, 32, 224), 97: (15, 32, 320), 98: (8, 16, 160),
                   99: (2, 4, 40), 100: (10, 8, 256), 101: (75, 128, 1024)}},
    "time": {"kind": "spsa", "about": "time management with a clock", "tc": "10+0.1", "iters": 5000, "r_end": 0.01,
             "params": {12: (4, 0, 80), 13: (2, 0, 60), 14: (80, 300, 1200), 15: (80, 300, 1200), 16: (110, 300, 3000), 80: (16, 60, 200),
                        81: (32, 200, 600), 82: (8, 10, 200), 83: (5, 15, 100), 84: (1.5, 4, 30), 103: (110, 1024, 3000), 104: (110, 0, 2600)}},
    "movestogo": {"kind": "spsa", "about": "time management with a repeating control (40 moves in ...)", "tc": "40/10", "iters": 2000, "r_end": 0.01,
                  "params": {91: (90, 200, 1600)}},
    "ply": {"kind": "match", "about": "whole plies and other coarse steps: one below and one above the default", "tc": "10+0.1",
            "params": {t: (-1, 1) for t in (2, 6, 61, 62, 63, 74, 75, 77, 79, 102)}},
    "qsee": {"kind": "match", "about": "SEE limit of quiescence (every SEE value is a multiple of 10)", "tc": "10+0.1", "values": {90: (15, 100)}},
    "eval": {"kind": "tuner", "about": "evaluation constants: tuner/README.md, not games", "params": dict.fromkeys(list(range(40, 58)) + [87, 88])},
}
SWITCHED = {15, 103, 104}     # options that depend on the setting of a switch (T15: TM_EFFORT 1, T103 and T104: TM_EFFORT 2): left out when the build has none


def options(g): return list(g.get("params") or g["values"])


def run(cmd):
    """run a command; Ctrl-C reaches it too: it ends by itself and saves its state.  -> (exit code, Ctrl-C seen)"""
    p = subprocess.Popen(cmd); stop = False
    while True:
        try: return p.wait(), stop
        except KeyboardInterrupt: stop = True


def text(cmd): return subprocess.list2cmdline(cmd)


def parse_only(s):
    """"T2,T6-T9" -> {2, 6, 7, 8, 9}"""
    r = set()
    for x in filter(None, (y.strip() for y in s.split(","))):
        lo, _, hi = x.partition("-"); lo, hi = (int(y.strip().lstrip("Tt")) for y in (lo, hi or lo))
        if hi < lo: raise ValueError(x)
        r.update(range(lo, hi + 1))
    return r


def label(only):
    """the options as they stand in the name of a result file: {2, 93, 94, 95} -> _T2_T93-T95"""
    r = []
    for t in sorted(only):
        if r and t == r[-1][1] + 1: r[-1][1] = t
        else: r.append([t, t])
    return "".join(f"_T{lo}" + (f"-T{hi}" if hi > lo else "") for lo, hi in r)


def spsa_cmd(g, a, start, only, out, extra):
    iters = a.iters or g["iters"]
    cmd = [sys.executable, SPSA, a.engine]
    for t, (c, lo, hi) in g["params"].items():
        if only and t not in only: continue
        cmd += ["--param", f"T{t}={start[t]},{max(c * iters ** 0.101, 0.5):.4g},{lo},{hi}"]
    cmd += ["--iters", str(iters), "--pairs", "2", "--tc", a.tc or g["tc"], "--r-end", str(g["r_end"]), "--workers", str(a.workers), "--out", out]
    return cmd + ["--resume"] * a.resume + extra


def match_cmds(g, a, start, only, extra):
    """[(option, default, value, state file, command)]"""
    r = []; tc = a.tc or g["tc"]
    with open(a.engine, "rb") as f: build = hashlib.sha256(f.read()).hexdigest()[:8]   # another build or clock is another match, with a file of its own
    for t in options(g):
        if only and t not in only: continue
        vals = g["values"][t] if "values" in g else [start[t] + d for d in g["params"][t]]
        for v in vals:
            if v < 0 or v == start[t]: continue
            state = os.path.join("results", f"tune_T{t}_{v}_vs_{start[t]}_{tc.replace('/', 'in')}_{build}.json")
            r.append((t, start[t], v, state, [sys.executable, MATCH, a.engine, a.engine, "--optA", f"T{t}={v}", "--tc", tc, "--games", "20000", "--elo0", "0",
                                             "--elo1", "4", "--seed", str(1000 * (t + 1) + v), "--workers", str(a.workers), "--state", state] + extra))
    return r


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, usage="%(prog)s [GROUP] [options]", description="Groups: " + ", ".join(GROUPS))
    ap.add_argument("group", nargs="?")
    ap.add_argument("--engine", default="zeval_tune.exe" if os.name == "nt" else "./zeval_tune")
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--iters", type=int, default=0)
    ap.add_argument("--out", default="")
    ap.add_argument("--start", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--tc", default="")
    ap.add_argument("--show", action="store_true")
    a, extra = ap.parse_known_args()
    if not a.group:
        if len(sys.argv) > 1: raise SystemExit("no group given: " + ", ".join(GROUPS))
        for n, g in GROUPS.items():
            how = {"spsa": f"SPSA at {g.get('tc')}", "match": f"matches at {g.get('tc')}", "tuner": "tuner/autotune.py"}[g["kind"]]
            print(f"{n:10} {how:20} {g['about']}\n{'':31} " + " ".join(f"T{t}" for t in options(g)))
        return 0
    if a.group not in GROUPS: raise SystemExit(f"unknown group {a.group!r}: " + ", ".join(GROUPS))
    g = GROUPS[a.group]; kind = g["kind"]
    if kind == "tuner":
        print("The evaluation constants are fitted to positions, not tuned with games: python tuner/autotune.py (tuner/README.md)."); return 2
    if a.workers < 0 or a.iters < 0: raise SystemExit("--workers and --iters must be >= 1")
    if kind == "match" and (a.iters or a.out or a.start): raise SystemExit(f"--iters, --out and --start are for the SPSA groups; {a.group} plays matches")
    try: only = parse_only(a.only)
    except ValueError: raise SystemExit(f"--only {a.only!r}: expected e.g. T2,T6 or T93-T101")
    if only - set(options(g)): raise SystemExit("--only: not in this group: " + ", ".join(f"T{t}" for t in sorted(only - set(options(g)))))
    cpus = os.cpu_count() or 1
    a.workers = a.workers or max(1, cpus - 2 if a.group == "search" else cpus // 2)
    for k in ("engine", "start"):                                        # as given, from the folder of the caller; else from the root of the checkout
        if os.path.isfile(getattr(a, k)): setattr(a, k, os.path.abspath(getattr(a, k)))
    os.chdir(ROOT)
    if not os.path.isfile(a.engine): raise SystemExit(f"{a.engine} not found: build it with tune.bat build (Linux: sh tests/build1.sh zeval_tune -DTUNE)")
    start = spsa.engine_slots(a.engine)
    gone = [f"T{t}" for t in options(g) if t not in start and (t not in SWITCHED or t in only)]
    if gone: raise SystemExit(f"{a.engine} does not declare {', '.join(gone)}: not a -DTUNE build, or a switch is off")
    if "params" in g: g = {**g, "params": {t: v for t, v in g["params"].items() if t in start}}
    if a.start and not a.resume:
        try: st = json.load(open(a.start)); old = dict(zip((int(n[1:]) for n in st["names"]), st["theta_mean_int"]))
        except (OSError, ValueError, KeyError) as ex: raise SystemExit(f"--start {a.start}: not a result of spsa.py ({ex})")
        chosen = [t for t in options(g) if not only or t in only]; used = [t for t in chosen if t in old]
        if not used: raise SystemExit(f"--start {a.start}: it has none of these options")
        start.update((t, old[t]) for t in used)
        print(f"{len(used)} of {len(chosen)} options start from {a.start} ({st['games']} games), the others at the default", flush=True)
    state = a.out or os.path.join("results", f"spsa_{a.group}{label(only)}.json")
    if kind == "spsa" and a.resume and os.path.isfile(state):           # a run goes on from the start values it was given
        try: st = json.load(open(state)); start.update(zip((int(n[1:]) for n in st["names"]), (f"{x:g}" for x in st["args"]["start"])))
        except (OSError, ValueError, KeyError) as ex: raise SystemExit(f"--resume {state}: not a state of spsa.py ({ex})")
    os.makedirs("results", exist_ok=True)
    if kind == "spsa":
        cmd = spsa_cmd(g, a, start, only, state, extra)
        if a.show: print(text(cmd)); return 0
        if os.path.exists(state) and not a.resume:
            raise SystemExit(f"{state} exists: --resume goes on with that run; for a new one move the file away or give --out")
        return run(cmd)[0]
    todo = match_cmds(g, a, start, only, extra); stop = False
    if a.show: print("\n".join(text(x[4]) for x in todo)); return 0
    for i, (t, d, v, state, cmd) in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] T{t}={v} against the default {d}", flush=True)
        rc, stop = run(cmd)
        if rc and not stop: print(f"the match ended with an error; if {state} was started with other options, move it away"); return rc
        if stop: break
    print("\noption  value  default   games  Elo of the value")
    for t, d, v, state, _ in todo:
        P = json.load(open(state))["P"] if os.path.exists(state) else [0] * 5
        if not sum(P): print(f"T{t:<6} {v:5}  {d:7}       0"); continue
        elo, err = sprt.elo_and_error(P, sprt.PENTA_X)
        print(f"T{t:<6} {v:5}  {d:7}  {2 * sum(P):6}  {elo:+.1f} +-{err:.1f}")
    if stop: print("stopped; the same command goes on")
    return 130 if stop else 0


if __name__ == "__main__":
    sys.exit(main())
