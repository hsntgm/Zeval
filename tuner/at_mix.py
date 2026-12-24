#!/usr/bin/env python3
"""Candidates out of a tune, and what they do on positions no tune has seen; for tuner/autotune.py.

usage: python3 tuner/at_mix.py ladder DATA.npz OUTDIR PARAMS.json ... [--val 0.1] [--seed 1] [--max 5]
       python3 tuner/at_mix.py report OUT.json --engines NAME=EXE ... --data FILE ...
       python3 tuner/at_mix.py define CONSTANTS.json PREFIX
ladder  PARAMS.json are the tune.py runs of a prior sweep.  Written: the tables of the best prior (validation loss), a half and a quarter of the way
        from the present tables to them, the largest prior the validation games cannot tell from the best one, and the second best prior.  A step
        is taken on the unrounded values and rounded with tune.round_best.  The validation split is that of the tune (--val, --seed)
report  the loss of engines on test positions, engine_report.py as JSON; the first engine is the base
define  write constants (KS2_*, SC_*) into the defaults of src/eval.asm of this tree and read them back"""
import argparse, json, os, re, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model, tune                                              # noqa: E402


def flat(P):
    f = P["merged_float"]; return np.r_[f["mg"], f["eg"], f["tempo"]]


def ladder(a):
    Ps = []
    for p in a.params:
        with open(p, encoding="utf-8") as f: Ps.append(json.load(f))
    Ps.sort(key=lambda P: (P["loss"]["tuned_val"], -P["prior"])); best = Ps[0]; K = best["K"]; v0, t = model.initial_flat()
    train, va = tune.split(tune.load(a.data), a.val, a.seed); base = tune.mse(train, tune.scores(train, v0), K), tune.mse(va, tune.scores(va, v0), K)
    if any(abs(base[1] - P["loss"]["asm_val"]) > 1e-9 or P["K"] != K for P in Ps): raise SystemExit("not the data, the split or the source of these tunes")
    mean_abs = lambda x: float(np.mean(np.abs(tune.scores(train, x)))); m0 = mean_abs(v0); vb = flat(best); same = []
    for P in Ps:
        _, lo, hi = tune.paired_ci(*tune.game_sums(va, flat(P), vb, K), seed=a.seed)
        if lo <= 0 <= hi: same.append(P)
    big = max(same, key=lambda P: P["prior"]); todo = [(best, 1.0), (best, 0.5), (best, 0.25), (big, 1.0)] + [(P, 1.0) for P in Ps[1:2]]; seen = {tuple(v0.astype(int))}; out = []; cache = {}
    for P, al in todo:
        name = f"p{P['prior']:g}" + (f"_{round(100 * al)}" if al < 1 else "")
        if len(out) >= a.max or any(o["name"] == name for o in out): continue
        w, T, _, rounded = tune.round_best(train, v0 + al * (flat(P) - v0), t, K, cache=cache)
        if tuple(w.astype(int)) in seen: continue
        seen.add(tuple(w.astype(int))); val = tune.mse(va, tune.scores(va, w), K); ci = tune.paired_ci(*tune.game_sums(va, w, v0, K), seed=a.seed)
        Q = dict(P, tables=tune.tables_json(T), alpha=al, mean_abs_eval={"asm": m0, "tuned": mean_abs(w)},
                 loss=dict(P["loss"], asm_train=base[0], asm_val=base[1], rounded_train=rounded, rounded_val=val, delta_val_ci=[float(x) for x in ci]))
        path = os.path.join(a.out, name + ".json")
        with open(path, "w", encoding="utf-8") as f: json.dump(Q, f)
        r = {"name": name, "file": os.path.basename(path), "prior": P["prior"], "step": al, "train": rounded - base[0], "val": [float(x) for x in ci], "tempo": T["tempo"], "bp": [T["bp_mg"], T["bp_eg"]], "usable": val <= base[1] + 1e-9}
        out.append(r); print(f"{name}: training loss {r['train']:+.6f}, validation {ci[0]:+.6f} [{ci[1]:+.6f}, {ci[2]:+.6f}]" + ("" if r["usable"] else "  no better than the present tables: dropped"), flush=True)
    with open(os.path.join(a.out, "ladder.json"), "w", encoding="utf-8") as f: json.dump(out, f, indent=1)


def report(a):
    import engine_report, labelled
    E = [e.split("=", 1) for e in a.engines]; res = []
    for path in a.data:
        d = labelled.load(path); y, ph, stm = d.y.astype(float), d.ph.astype(float), d.stm.astype(float); base = None; r = {"data": os.path.basename(path), "n": len(y), "games": len(np.unique(d.game)), "engines": {}}
        if len(y) < 1000: r["note"] = "fewer than 1000 positions"; res.append(r); continue
        floor = float(-(engine_report.xlogy(y, y) + engine_report.xlogy(1 - y, 1 - y)).mean())
        for name, exe in E:
            v = labelled.evals(exe, d, a.threads); l = engine_report.loss(v, ph, stm, y); q = {"loss": float(l.mean() - floor), "mean_abs": float(np.abs(v).mean())}
            if base is None: base = l; b0 = q["loss"]
            else:
                c, (lo, hi) = engine_report.change(base, l, d.game); q.update(change=100 * float(c) / b0, lo=100 * float(lo) / b0, hi=100 * float(hi) / b0, phases=[])
                for p0, p1 in ((0, .2), (.2, .45), (.45, .7), (.7, 1.01)):
                    m = (ph >= p0) & (ph < p1); q["phases"].append(float((l - base)[m].mean()) if m.any() else None)
            r["engines"][name] = q
            if "change" in q: print(f"{r['data']}: {name} {q['change']:+.2f} % [{q['lo']:+.2f}, {q['hi']:+.2f}]", flush=True)
        res.append(r)
    with open(a.out, "w", encoding="utf-8") as f: json.dump(res, f, indent=1)


def define(a):
    with open(a.constants, encoding="utf-8") as f: C = json.load(f)
    C = {n if n.startswith(a.prefix) else a.prefix + n: int(v) for n, v in C.items()}
    with open(model.ASM, encoding="utf-8", newline="") as f: s = f.read()
    n = 0
    for k, v in C.items():
        s2, m = re.subn(r"(?m)^(%ifndef " + k + r"\r?\n%define " + k + r"[ \t]+)-?\d+", lambda x: x.group(1) + str(v), s)
        if m != 1: raise SystemExit(f"{k}: no default with a number in {model.ASM}")
        n += s2 != s; s = s2
    with open(model.ASM, "w", encoding="utf-8", newline="") as f: f.write(s)
    if a.prefix == "KS2_":
        import ks2
        got = {"KS2_" + k: v for k, v in ks2.constants([]).items()}
    else: got = model.sc_consts()
    if any(got[k] != v for k, v in C.items()): raise SystemExit("the constants read back are not those that were written")
    print(f"{n} constants changed: " + " ".join(f"{k}={v}" for k, v in C.items()))


def main():
    for s in (sys.stdout, sys.stderr): s.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ladder"); p.add_argument("data"); p.add_argument("out"); p.add_argument("params", nargs="+"); p.add_argument("--val", type=float, default=0.1)
    p.add_argument("--seed", type=int, default=1); p.add_argument("--max", type=int, default=5); p.set_defaults(fn=ladder)
    p = sub.add_parser("report"); p.add_argument("out"); p.add_argument("--engines", nargs="+", required=True); p.add_argument("--data", nargs="+", required=True)
    p.add_argument("--threads", type=int, default=2); p.set_defaults(fn=report)
    p = sub.add_parser("define"); p.add_argument("constants"); p.add_argument("prefix"); p.set_defaults(fn=define)
    a = ap.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
