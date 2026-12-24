#!/usr/bin/env python3
"""Fit a big table of the evaluation on top of the rest of it: the king-zone values (EV_KZONE) or the piece-pair values (EV_PAIRS).

The engine is a build without the table.  Its static evaluation is a fixed offset; the table is fitted to what is missing to the labels.
Data: tuner/labelled.py.  Numeric part: tuner/fit_tables.c, compiled here (environment variable CC, default cc).

usage: python3 tuner/fit_tables.py kzone|pairs --engine ENGINE --data FILE [FILE ..] [--test FILE ..] --out WEIGHTS
       python3 tuner/fit_tables.py --selftest
  --test    positions that the fit does not use; their loss is printed too
  --l2      weight decay (3e-10), to be judged by the validation loss
  --steps   Adam steps (200)
  --val     share of the games for validation (0.05), for files without set=val
Workflow: tuner/README.md, "Piece-pair and king-zone tables"."""
import argparse, os, shutil, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import labelled, model
from extract import need_files, out_file

SIZE = {"kzone": 12 * 2 * 6 * 64, "pairs": 2 * 6 * 6 * 120}
FLAG = {"kzone": "EV_KZONE", "pairs": "EV_PAIRS"}


def kernel(tmp):
    exe = os.path.join(tmp, "fit_tables"); cc = os.environ.get("CC", "cc")
    if not shutil.which(cc): raise SystemExit(f"C compiler '{cc}' not found (set CC)")
    subprocess.run([cc, "-O3", "-march=native", "-ffast-math", "-o", exe, os.path.join(HERE, "fit_tables.c"), "-lm", "-lpthread"], check=True)
    return exe


def put(tmp, name, a, t):
    np.ascontiguousarray(a, t).tofile(os.path.join(tmp, name))


def fit(table, data, test, engine, l2, steps, threads, val):
    """-> the values in cp, array [feature][mg, eg]"""
    sets = [(labelled.load(s, val), 0) for s in data] + [(labelled.load(s), 2) for s in test]
    with tempfile.TemporaryDirectory(prefix="fit_tables_") as tmp:
        exe = kernel(tmp); cat = lambda f: np.concatenate([f(d, p) for d, p in sets])
        put(tmp, "board.i8", cat(lambda d, p: d.board), np.int8); put(tmp, "ph.f32", cat(lambda d, p: d.ph), np.float32); put(tmp, "stm.f32", cat(lambda d, p: d.stm), np.float32)
        put(tmp, "y.f32", cat(lambda d, p: d.y), np.float32); put(tmp, "part.i32", cat(lambda d, p: np.full(len(d.y), 2) if p else d.val.astype(int)), np.int32)
        put(tmp, "base.f32", cat(lambda d, p: labelled.evals(engine, d, threads)), np.float32); n = sum(len(d.y) for d, _ in sets)
        print(f"{n} positions, {sum(int((~d.val).sum()) for d, p in sets if not p)} of them for training", flush=True)
        subprocess.run([exe, table, tmp, str(n), repr(l2), str(steps), str(threads)], check=True)
        return np.fromfile(os.path.join(tmp, "w.f64")).reshape(-1, 2)


def write(table, w, path):
    """the layout that tools/gen_kzone.py (mg and eg in turn) and tools/gen_pairs.py (all mg, then all eg) read"""
    (w if table == "kzone" else w.T).astype(np.float64).tofile(path)


def selftest():
    """1. the features are those of the engine's model: random tables, the sums of the C part == model.kzone_offset / model.pair_offset
    2. a planted table is found again: labels made from it, the loss falls to a small part"""
    import random, chess
    rnd = random.Random(3); fens = []; ok = True
    while len(fens) < 6000:
        b = chess.Board()
        for _ in range(rnd.randint(4, 120)):
            l = list(b.legal_moves)
            if not l: break
            b.push(rnd.choice(l))
        fens.append(b.fen())
    b, ph = labelled.boards(fens); rng = np.random.default_rng(4)
    with tempfile.TemporaryDirectory(prefix="fit_tables_") as tmp:
        exe = kernel(tmp); put(tmp, "board.i8", b, np.int8)
        for table in SIZE:
            w = rng.integers(-40, 41, (SIZE[table], 2)); put(tmp, "w.f64", w, np.float64)
            if table == "kzone":
                model._KZ = w.reshape(12, 2, 6, 64, 2); off = model.kzone_offset
            else:                                                          # the entries that the fit leaves out are 0 in the table
                w = w.reshape(2, 6, 6, 120, 2); w[:, 0, 0] = 0; w[0, 5, 5] = 0; w[1, range(6), range(6)] = 0; model._PF = w; off = model.pair_offset
            subprocess.run([exe, table, tmp, str(len(fens)), "score"], check=True); s = np.fromfile(os.path.join(tmp, "s.f64")).reshape(-1, 2)
            bad = sum(tuple(int(round(x)) for x in s[i]) != tuple(off(f)) for i, f in enumerate(fens[:3000]))
            print(f"{'PASS' if not bad else 'FAIL'} {table}: features against tuner/model.py, 3000 positions, {bad} differences"); ok = ok and not bad
            n = len(fens); y = 1 / (1 + np.exp(-0.0035 * (ph * s[:, 0] + (1 - ph) * s[:, 1])))
            for name, a, t in (("ph.f32", ph, np.float32), ("stm.f32", np.ones(n), np.float32), ("base.f32", np.zeros(n), np.float32), ("y.f32", y, np.float32), ("part.i32", np.zeros(n), np.int32)): put(tmp, name, a, t)
            o = subprocess.run([exe, table, tmp, str(n), "1e-12", "200", "2"], check=True, capture_output=True, text=True).stdout
            l = [float(x.split()[3]) for x in o.splitlines() if x.startswith("step")]; good = l[-1] < 0.02 * l[0]
            print(f"{'PASS' if good else 'FAIL'} {table}: planted table, loss {l[0]:.6f} -> {l[-1]:.6f}"); ok = ok and good
    print("fit_tables selftest", "PASSED" if ok else "FAILED"); sys.exit(0 if ok else 1)


def main():
    if "--selftest" in sys.argv: selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("table", choices=sorted(SIZE)); ap.add_argument("--engine", required=True); ap.add_argument("--data", nargs="+", required=True)
    ap.add_argument("--test", nargs="+", default=[]); ap.add_argument("--out", required=True); ap.add_argument("--l2", type=float, default=3e-10)
    ap.add_argument("--steps", type=int, default=200); ap.add_argument("--threads", type=int, default=2); ap.add_argument("--val", type=float, default=0.05)
    a = ap.parse_args()
    if a.steps < 1: ap.error("--steps must be at least 1")
    a.out = out_file(a.out); need_files(*a.data, *a.test)
    bit = model.FLAG_BITS.index(FLAG[a.table])
    if labelled.cfg(a.engine) >> bit & 1: raise SystemExit(f"{a.engine} has the table already: build it with -D{FLAG[a.table]}=0")
    w = fit(a.table, a.data, a.test, a.engine, a.l2, a.steps, a.threads, a.val); write(a.table, w, a.out)
    print(f"{a.out}: {len(w)} values x mg / eg, mean |value| {np.abs(w[w != 0]).mean():.1f} cp, largest {np.abs(w).max():.0f}")
    if a.table == "kzone": print(f"next: python3 tools/gen_kzone.py {a.out} --pct 70 --write src/eval.asm")
    else: print(f"next: python3 tools/gen_pairs.py {a.out} 1 --pct 70 --write src/eval.asm")


if __name__ == "__main__":
    main()
