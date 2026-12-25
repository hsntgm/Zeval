#!/usr/bin/env python3
"""What is in the data and what has to be done with it, for tuner/autotune.py.

usage: python3 tuner/at_inspect.py look DIR --engine ENGINE [--workers N]        measure: DIR/sources.json (at_ingest.py) -> DIR/look.json
       python3 tuner/at_inspect.py plan DIR OPTIONS.json                         decide: -> DIR/plan.json
Measured on a random sample of every source, with the evaluation of this source tree:
  side    only positions with Black to move: the correlation of White's evaluation with the label, and z = how much better the labels fit read as
          White's than read as those of the side to move, in standard errors.  Results of games gave z of 8 or more on 1000 positions
  quiet   the share in check, and the share where the quiescence search ends more than 50 cp away.  Quiet sets: 0 % and 2 to 7 %;
          every move of self-play games: 9 % and 19 %.  And the tempo that fits the results best: where the side to move has a threat to
          answer or to carry out, it goes into the tempo.  Ends of searches gave 12 to 21 (the tables: 17), sets that only passed a quiescence search
          46 to 60.  Labels of an evaluation do not know who is to move: not for them
  speed   searches per second of this machine, when something has to be searched"""
import argparse, json, os, random, sys, time
from multiprocessing import Pool
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "tests"))
import chess                                    # noqa: E402
import extract, model                           # noqa: E402

N_SIDE, N_QUIET = 4000, 1500
Z_MIN, N_MIN, CORR_MIN = 6.0, 200, 0.15
CHECK_MAX, TAIL_MAX, TEMPO_MAX = 0.005, 0.10, 15    # TEMPO_MAX: cp above the present tempo, and at least three standard errors
SOFT_SHARE = 0.40                               # labels of an evaluation: at most this share of a set
MIN_TUNE, MIN_FULL, MIN_GAMES = 20000, 100000, 5000
KS2_POS, KS2_GAMES = 1000000, 100000


def sample(path, n, seed=1):
    """about n random lines of a file, by position in the file"""
    size = os.path.getsize(path); rng = random.Random(seed); out = set()
    with open(path, "rb") as f:
        if size < 400 * n:
            L = f.read().splitlines(); return [x.decode() for x in rng.sample(L, min(n, len(L)))]
        for _ in range(int(n * 1.1)):
            f.seek(rng.randrange(size)); f.readline(); l = f.readline()
            if l: out.add(l)
    out = sorted(out); rng.shuffle(out); return [x.decode().rstrip("\n") for x in out[:n]]


def look(item):
    """(White's evaluation, White to move, label, in check, |quiescence leaf - static| or None) of "FEN [label] .."; None: a special evaluation"""
    line, deep = item; fen, _, r = line.partition(" ["); y = float(r.partition("]")[0]); fen += " 0 1"; t = extract._tabs(); e = model.int_eval(fen, t)
    if e is None: return None
    b = chess.Board(fen); s = 1 if b.turn else -1; c = b.is_check()
    if not deep or c: return s * e, b.turn, y, c, None
    leaf = extract.qsearch_leaf(b); q = model.int_eval(leaf.fen(), t); sl = 1 if leaf.turn else -1
    return s * e, s > 0, y, False, 0.0 if q is None else float(abs((q - t["tempo"]) * sl - (e - t["tempo"]) * s))


def corr(e, y):
    return float(np.corrcoef(e, y)[0, 1]) if len(e) > 1 and np.std(e) > 0 and np.std(y) > 0 else 0.0


def side(rows, K=0.0065):
    """the labels of the rows with Black to move, read as White's and as those of the side to move"""
    r = [x for x in rows if x and not x[3]]; w, b = [x for x in r if x[1]], [x for x in r if not x[1]]
    e = np.clip([x[0] for x in b], -1000, 1000); y = np.array([x[2] for x in b], float); d = np.zeros(1)
    if len(b): p = 1 / (1 + np.exp(-K * e)); d = (1 - y - p) ** 2 - (y - p) ** 2
    return {"n": len(b), "corr": corr(e, y), "z": float(d.mean() / (d.std() / np.sqrt(len(d)) + 1e-12)) if len(b) > 1 else 0.0,
            "n_white": len(w), "corr_white": corr(np.clip([x[0] for x in w], -1000, 1000), [x[2] for x in w])}


def quiet(rows):
    r = [x for x in rows if x]; t = [x[4] for x in r if x[4] is not None]
    return {"n": len(r), "check": float(np.mean([x[3] for x in r])) if r else 0.0, "tail": float(np.mean(np.array(t) > 50)) if t else 0.0, "mean": float(np.mean(t)) if t else 0.0}


def tempo_gain(rows):
    """(cp, standard error): what the side to move has beyond the present tempo, fitted to the labels (White's view) together with K"""
    r = [x for x in rows if x and not x[3]]
    if len(r) < N_MIN: return 0.0, float("inf")
    e = np.clip([x[0] for x in r], -2000, 2000).astype(float); s = np.where([x[1] for x in r], 1.0, -1.0); y = np.array([x[2] for x in r], float); v = np.array([0.0065, 0.0]); H = np.eye(2)
    for _ in range(60):                                                     # v = (k, k * gain): Gauss-Newton with a limit on the step
        p = 1 / (1 + np.exp(-np.clip(v[0] * e + v[1] * s, -50, 50))); J = (p * (1 - p))[:, None] * np.stack([e, s], 1); H = J.T @ J + 1e-9 * np.eye(2)
        d = np.linalg.solve(H, J.T @ (y - p)); d *= min(1.0, 0.003 / max(abs(d[0]), 1e-12), 0.3 / max(abs(d[1]), 1e-12)); v = np.array([min(max(v[0] + d[0], 1e-4), 0.1), v[1] + d[1]])
        if abs(d[0]) < 1e-8 and abs(d[1]) < 1e-7: break
    G = np.linalg.inv(H); V = G @ (J.T @ (J * ((y - p) ** 2)[:, None])) @ G; g = v[1] / v[0]; c = np.array([-g, 1.0]) / v[0]
    return float(g), float(np.sqrt(c @ V @ c))


_E = None


def _start(engine):
    global _E
    from match import Eng
    _E = Eng(engine, "Hash=4;Threads=1")


def _search(a):
    from resolve import search_pv
    search_pv(_E, *a); return 1


def speed(engine, fens, depth, workers, seconds=12.0):
    """searches per second of all workers together"""
    with Pool(workers, initializer=_start, initargs=(engine,)) as pool:
        pool.map(_search, [(f, 4) for f in fens[:4 * workers]]); n = 0; t0 = time.time(); step = 8 * workers
        while time.time() - t0 < seconds and n < len(fens):
            n += sum(pool.map(_search, [(f, depth) for f in fens[n:n + step]], chunksize=1))
        return n / (time.time() - t0)


def cmd_look(a):
    with open(os.path.join(a.dir, "sources.json"), encoding="utf-8") as f: src = json.load(f)
    model.set_switches(""); res = {}; fens = []; search = False
    with Pool(a.workers) as pool:
        for s in src:
            if "refused" in s: continue
            path = os.path.join(a.dir, s["path"])
            if s["games_file"]:
                search = True; rng = random.Random(1)
                for l in sample(path, 300):
                    p = json.loads(l)["plies"]; fens += [x[0] for x in rng.sample(p, min(4, len(p)))]
                res[s["id"]] = {"quiet": False}; continue
            r = pool.map(look, [(l, i < N_QUIET) for i, l in enumerate(sample(path, N_SIDE))], chunksize=25)
            d = side(r); q = quiet(r[:N_QUIET]); q["gain"], q["gain_sd"] = (0.0, 0.0) if s["soft"] else tempo_gain([x and (*x[:2], 1 - x[2] if d["z"] < 0 and not x[1] else x[2], *x[3:]) for x in r])
            q["quiet"] = q["check"] <= CHECK_MAX and q["tail"] <= TAIL_MAX and not q["gain"] > max(TEMPO_MAX, 3 * q["gain_sd"]); res[s["id"]] = {"side": d, "tactics": q, "quiet": q["quiet"]}
            if not q["quiet"]: search = True; fens += [l.partition(" [")[0] + " 0 1" for l in sample(path, 1200)]
            print(f"{s['name']}: Black to move n {d['n']} correlation {d['corr']:+.2f} z {d['z']:+.1f};  in check {100 * q['check']:.1f} %, tail {100 * q['tail']:.1f} %"
                  + ("" if s["soft"] else f", tempo {model.load_tables()['tempo'] + q['gain']:.0f} +- {q['gain_sd']:.0f} (now {model.load_tables()['tempo']})"), flush=True)
    if search:
        random.Random(1).shuffle(fens); res["speed"] = {str(d): speed(a.engine, fens, d, a.workers) for d in (8, 12)}
        print("searches per second: " + ", ".join(f"depth {d} {v:.0f}" for d, v in res["speed"].items()), flush=True)
    with open(os.path.join(a.dir, "look.json"), "w", encoding="utf-8") as f: json.dump(res, f, indent=1)


# ---------------------------------------------------------------------------------------------------------------- the plan
def read_side(s, d, user):
    """(turn the labels of Black?, remark, problem) for one source"""
    if user == "white" and not s["stm_format"]: return False, "White's view (--label-pov)", None
    if user == "stm" and not s["text_result"]: return not s["stm_format"], "side to move (--label-pov)", None
    n, z, c, cw = d["n"], d["z"], d["corr"], d["corr_white"]
    if n < N_MIN and d["n_white"] < N_MIN: return False, "", f"only {n + d['n_white']} positions to measure the side of the labels"
    if d["n_white"] >= N_MIN and cw < CORR_MIN:
        if cw < -CORR_MIN: return False, "", f"the labels are those of the other side (correlation with the evaluation {cw:+.2f} with White to move)"
        if max(abs(c), abs(cw)) < CORR_MIN: return False, "", f"the labels have nothing to do with the positions (correlation {cw:+.2f} and {c:+.2f})"
    if n < 0.02 * (n + d["n_white"]): return False, "White to move in every position", None
    if n < N_MIN or abs(z) < Z_MIN or abs(c) < CORR_MIN: return False, "", (f"not clear whose view the labels are (Black to move: {n} positions, correlation {c:+.2f}, z {z:+.1f}): "
                                                                              "say it with --label-pov white or --label-pov stm")
    if z > 0: return False, f"White's view (z {z:+.0f})", None
    if s["text_result"] or s["stm_format"]: return False, "", f"the results contradict the format {s['format']} (correlation {c:+.2f} with Black to move)"
    return True, f"side to move (z {z:+.0f}): turned", None


def make_plan(src, looks, o):
    """o: pov, allow_soft, search_hours, max_pos, depth (0), per_game (0), workers, test, stages, phase_balance (0).  -> the plan; plan["stop"] = why nothing can be tuned"""
    P = {"sources": [], "notes": [], "stop": "", "test": o["test"], "options": o}; use = []
    for s in src:
        if "refused" in s: continue
        k = looks[s["id"]]; flip, note, bad = (False, "", None) if s["games_file"] else read_side(s, k["side"], o["pov"])
        if bad: P["stop"] = P["stop"] or f"{s['name']}: {bad}"; continue
        e = {x: s[x] for x in ("id", "name", "path", "games_file", "soft", "format")}
        e.update(flip=flip, side=note, quiet=k["quiet"], n=s["kept"], games=s["games"], ids=s["games_file"] or s["games"] > 0, keep_games=1.0, keep_pos=1.0, search=not k["quiet"], depth=0, per_game=0)
        if s.get("bad", 0) > 0.01 * s["lines"]: P["notes"].append(f"{s['name']}: {s['bad']} of {s['lines']} lines cannot be read and are left out")
        if not e["ids"]: P["notes"].append(f"{s['name']}: no game names, positions of one game can be in the training and in the test set: its test looks a little too good")
        if s.get("note"): P["notes"].append(f"{s['name']}: {s['note']}")
        use.append(e)
    P["sources"] = use
    if P["stop"]: return P
    if not use: P["stop"] = "no usable data"; return P
    # searches: depth 12 and 10 positions of a game, less when that takes too long
    sp = looks.get("speed", {}); G = [e for e in use if e["games_file"]]; Q = [e for e in use if e["search"] and not e["games_file"]]; hours = o["search_hours"]
    if G or Q:
        ways = [(o["depth"] or 12, o["per_game"] or 10)] if o["depth"] else [(12, o["per_game"] or 10), (8, o["per_game"] or 10)] + ([] if o["per_game"] else [(8, 5)])
        cost = lambda d, m: (sum(e["n"] for e in G) * m / rate(sp, d) + sum(e["n"] for e in Q) / rate(sp, o["depth"] or 8)) / 3600
        d, m = next((w for w in ways if cost(*w) <= hours), ways[-1]); f = min(1.0, hours / max(cost(d, m), 1e-9))
        for e in G: e.update(depth=d, per_game=m)
        for e in Q: e.update(depth=o["depth"] or 8)
        if f < 1:
            for e in G + Q: thin(e, f)
            P["notes"].append(f"the searches would take {cost(d, m):.0f} h: only {100 * f:.0f} % of that data is used (--search-hours {hours:g})")
    # labels of an evaluation beside results
    size = lambda e: e["n"] * e["keep_games"] * e["keep_pos"] * (e["per_game"] if e["games_file"] else 1)
    soft = sum(size(e) for e in use if e["soft"]); hard = sum(size(e) for e in use if not e["soft"])
    if soft and not o["allow_soft"]:
        if not hard:
            P["stop"] = ("every label is that of an evaluation, not a game result. A tune on such labels alone lost Elo (docs/README.md 2.5) and they hold no tempo: add games or "
                         "positions with results, or --add-selfplay N, or --allow-soft"); return P
        cap = hard * SOFT_SHARE / (1 - SOFT_SHARE)
        if soft > cap:
            for e in use:
                if e["soft"]: thin(e, cap / soft)
            P["notes"].append(f"labels of an evaluation: {100 * cap / soft:.0f} % of them are used, {100 * SOFT_SHARE:.0f} % of the set (--allow-soft lifts it)")
    total = sum(map(size, use))
    if total > o["max_pos"]:
        for e in use: thin(e, o["max_pos"] / total)
        P["notes"].append(f"{total / 1e6:.1f} million positions: {o['max_pos'] / 1e6:.1f} million of them are used, as much as the free memory allows"); total = o["max_pos"]
    games = sum((e["games"] or e["n"]) * e["keep_games"] for e in use); hardn = sum(size(e) for e in use if not e["soft"]); hardg = sum(e["games"] * e["keep_games"] for e in use if not e["soft"])
    b = o.get("phase_balance") or 1.0; total *= b; hardn *= b                          # what extract.py --phase-balance leaves
    if b < 1: P["notes"].append(f"--phase-balance {b:g}: that share of the training positions is kept, with more middlegames; the test set stays as it is")
    P.update(positions=int(total), games=int(games), tune=total >= MIN_TUNE, val=0.1 if total >= MIN_FULL and games >= MIN_GAMES else 0.2,
             priors=[100, 300, 1000] if total >= MIN_FULL else [2000, 6000], ks2=hardn >= KS2_POS and hardg >= KS2_GAMES if o["stages"] == "auto" else "ks2" in o["stages"].split(","))
    if not P["tune"]: P["notes"].append(f"{int(total)} positions are too few for a tune ({MIN_TUNE} are the least, a million is a good set): only the data is checked")
    elif games < MIN_GAMES: P["notes"].append(f"only {int(games)} games: the intervals will be wide")
    if o["stages"] == "auto" and not P["ks2"]: P["notes"].append(f"king safety constants: left as they are (need {KS2_POS} positions of {KS2_GAMES} games with results)")
    if not any(e["games_file"] for e in use): P["notes"].append("no games of this engine in the data: --add-selfplay N plays them")
    n_s = sum(size(e) for e in use if e["search"])
    P["hours"] = {"search": sum(size(e) / rate(sp, e["depth"]) for e in use if e["search"]) / 3600 if n_s else 0.0, "extract": total / (750 * o["workers"]) / 3600}
    return P


def rate(sp, d):
    """searches per second at a depth, from the two measured ones"""
    a, b = max(sp.get("8", 1.0), 1e-3), max(sp.get("12", 0.4), 1e-3)
    return max(a * (b / a) ** ((d - 8) / 4), 1e-3)


def thin(e, f):
    """keep the share f of a source: fewer positions of a game first (not below 10), then fewer games"""
    if not e["games_file"]:
        per = e["n"] * e["keep_pos"] / max(e["games"], 1) if e["ids"] else 1.0; p = max(f, min(1.0, 10 / max(per, 1e-9)))
        e["keep_pos"] *= p; f /= p
    e["keep_games"] *= f


def text(P, src):
    """the plan for a person"""
    L = ["DATA"]
    for s in src:
        if "refused" in s: L.append(f"  not used  {s['name']}: {s['refused']}"); continue
        e = next((x for x in P["sources"] if x["id"] == s["id"]), None); c = s["counts"]; y = [c.get("label " + k, 0) for k in ("1", "0.5", "0", "other")]; n = max(s["kept"], 1)
        L.append(f"  {s['name']}: {s['format']}, {s['kept']} {'games' if s['games_file'] else 'positions'}" + (f" of {s['games']} games" if s["games"] and not s["games_file"] else "")
                 + (f"; labels of an evaluation ({s['labels']} different)" if s.get("soft") else f"; White {100 * y[0] / n:.0f} %, draw {100 * y[1] / n:.0f} %, Black {100 * y[2] / n:.0f} %"))
        d = {k[5:]: v for k, v in c.items() if k.startswith("drop")}
        if d: L.append("     left out: " + ", ".join(f"{k} {v}" for k, v in sorted(d.items(), key=lambda x: -x[1])))
        if e is None: continue
        kept = e["keep_games"] * e["keep_pos"]; how = f"searched to depth {e['depth']}" + (f", {e['per_game']} positions of a game" if e["games_file"] else " (not quiet)") if e["search"] else "used as they are (quiet)"
        L.append(f"     labels: {e['side'] or 'the results of the games'};  {how}" + (f";  {100 * kept:.0f} % of them" if kept < 1 else ""))
    if P["stop"]: return "\n".join(L + ["", "STOP: " + P["stop"]])
    L += ["", "PLAN", f"  about {P['positions']} positions of {P['games']} games; {100 * P['test']:.0f} % of the games are kept away from the tune as the test set"]
    if P["tune"]: L.append(f"  tune: Newton, priors {', '.join(f'{x:g}' for x in P['priors'])} (more when the largest is the best), {100 * P['val']:.0f} % validation, the scale of the present tables")
    if P["ks2"]: L.append("  king safety constants (KS2_*): fitted as a candidate of their own")
    L.append(f"  time before the games: searches {P['hours']['search']:.1f} h, features {P['hours']['extract']:.1f} h")
    return "\n".join(L + ["  note: " + x for x in P["notes"]])


def cmd_plan(a):
    with open(os.path.join(a.dir, "sources.json"), encoding="utf-8") as f: src = json.load(f)
    with open(os.path.join(a.dir, "look.json"), encoding="utf-8") as f: looks = json.load(f)
    with open(a.options, encoding="utf-8") as f: o = json.load(f)
    P = make_plan(src, looks, o); P["text"] = text(P, src); print(P["text"])
    with open(os.path.join(a.dir, "plan.json"), "w", encoding="utf-8") as f: json.dump(P, f, indent=1)


def main():
    for s in (sys.stdout, sys.stderr): s.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("look"); p.add_argument("dir"); p.add_argument("--engine", required=True); p.add_argument("--workers", type=int, default=os.cpu_count() or 1); p.set_defaults(fn=cmd_look)
    p = sub.add_parser("plan"); p.add_argument("dir"); p.add_argument("options"); p.set_defaults(fn=cmd_plan)
    a = ap.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
