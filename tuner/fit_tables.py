#!/usr/bin/env python3
"""Fit a big table of the evaluation on top of the rest of it: the king-zone values (EV_KZONE), the piece-pair values (EV_PAIRS), or both together.

The engine is a build without the table (both: without the two).  Its static evaluation is a fixed offset; the table is fitted to what is missing to the
labels.  The two tables share information: where a piece stands to a king is in both.  A table that is fitted alone keeps the share of the other as it is.
Data: tuner/labelled.py.  Numeric part: tuner/fit_tables.c, compiled here (environment variable CC, default cc).

usage: python3 tuner/fit_tables.py kzone|pairs --engine ENGINE --data FILE [FILE ..] [--test FILE ..] --out WEIGHTS
       python3 tuner/fit_tables.py both --engine ENGINE --data FILE [FILE ..] [--test FILE ..] --out FOLDER      writes FOLDER/pairs.f64 and kzone.f64
       python3 tuner/fit_tables.py mix FOLDER --step 50 --out FOLDER2      from the tables of src/eval.asm the given share of the way to those of FOLDER
       python3 tuner/fit_tables.py --selftest
  --test    positions that the fit does not use; their loss is printed too
  --l2      weight decay (3e-10), to be judged by the validation loss
  --steps   Adam steps (200)
  --val     share of the games for validation (0.05), for files without set=val
mix: the other tables of the evaluation were tuned next to the present pair and zone values.  A new fit at 70 % (tools/gen_*.py --pct) is weaker than
these and predicts worse; a part of the way from the present values to the fit keeps the balance.  FOLDER2 is written for --pct 100.
Workflow: tuner/README.md, "Piece-pair and king-zone tables"."""
import argparse, os, shutil, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import labelled, model
from extract import need_files, out_file

SIZE = {"kzone": 12 * 2 * 6 * 64, "pairs": 2 * 6 * 6 * 120}
FLAG = {"kzone": "EV_KZONE", "pairs": "EV_PAIRS"}
PARTS = {"kzone": ("kzone",), "pairs": ("pairs",), "both": ("pairs", "kzone")}                 # the order of the features in fit_tables.c
NEXT = {"kzone": "python3 tools/gen_kzone.py {} --pct 70 --write src/eval.asm", "pairs": "python3 tools/gen_pairs.py {} 1 --pct 70 --write src/eval.asm"}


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


def cut(table, w):
    """[(name, its values)] of the tables in the result of a fit"""
    out = []; at = 0
    for p in PARTS[table]: out.append((p, w[at:at + SIZE[p]])); at += SIZE[p]
    return out


def present(table):
    """the values in src/eval.asm, [feature][mg, eg]"""
    return (model.kzone_pf() if table == "kzone" else model.pairs_pf()).reshape(-1, 2).astype(float)


def read(table, path):
    w = np.fromfile(path)
    if w.size != 2 * SIZE[table] or not np.isfinite(w).all(): raise SystemExit(f"{path}: not the values of a {table} table")
    return w.reshape(-1, 2) if table == "kzone" else w.reshape(2, -1).T


def mix(argv):
    ap = argparse.ArgumentParser(prog="fit_tables.py mix"); ap.add_argument("fit"); ap.add_argument("--step", type=float, required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv); names = [p for p in PARTS["both"] if os.path.isfile(os.path.join(a.fit, p + ".f64"))]
    if not names: raise SystemExit(f"{a.fit}: no pairs.f64 or kzone.f64")
    if not 0 <= a.step <= 100: ap.error("--step: percent, 0 to 100")
    if not os.path.isdir(a.out): raise SystemExit(f"{a.out}: no such folder")
    if os.path.samefile(a.fit, a.out): raise SystemExit("--out must be another folder than the fit: a second run would mix the mixed values again")
    for p in names:
        w, old, out = read(p, os.path.join(a.fit, p + ".f64")), present(p), os.path.join(a.out, p + ".f64"); write(p, old + a.step / 100 * (w - old), out)
        print(f"{out}: {a.step:g} % of the way, {np.sqrt(((w - old) ** 2).mean()) * a.step / 100:.2f} cp (root mean square) from the present table")
        print("next: " + NEXT[p].format(out).replace("--pct 70", "--pct 100"))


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
        for table in PARTS:
            w = rng.integers(-40, 41, (sum(SIZE[p] for p in PARTS[table]), 2)); put(tmp, "w.f64", w, np.float64); offs = []
            for p, x in cut(table, w):
                if p == "kzone":
                    model._KZ = x.reshape(12, 2, 6, 64, 2); offs.append(model.kzone_offset)
                else:                                                      # the entries that the fit leaves out are 0 in the table
                    x = x.reshape(2, 6, 6, 120, 2); x[:, 0, 0] = 0; x[0, 5, 5] = 0; x[1, range(6), range(6)] = 0; model._PF = x; offs.append(model.pair_offset)
            off = lambda f: tuple(map(sum, zip(*(o(f) for o in offs))))
            subprocess.run([exe, table, tmp, str(len(fens)), "score"], check=True); s = np.fromfile(os.path.join(tmp, "s.f64")).reshape(-1, 2)
            bad = sum(tuple(int(round(x)) for x in s[i]) != tuple(off(f)) for i, f in enumerate(fens[:3000]))
            print(f"{'PASS' if not bad else 'FAIL'} {table}: features against tuner/model.py, 3000 positions, {bad} differences"); ok = ok and not bad
            n = len(fens); y = 1 / (1 + np.exp(-0.0035 * (ph * s[:, 0] + (1 - ph) * s[:, 1])))
            for name, a, t in (("ph.f32", ph, np.float32), ("stm.f32", np.ones(n), np.float32), ("base.f32", np.zeros(n), np.float32), ("y.f32", y, np.float32), ("part.i32", np.zeros(n), np.int32)): put(tmp, name, a, t)
            o = subprocess.run([exe, table, tmp, str(n), "1e-12", "200", "2"], check=True, capture_output=True, text=True).stdout
            l = [float(x.split()[3]) for x in o.splitlines() if x.startswith("step")]; good = l[-1] < 0.02 * l[0]
            print(f"{'PASS' if good else 'FAIL'} {table}: planted table, loss {l[0]:.6f} -> {l[-1]:.6f}"); ok = ok and good
    model._KZ = model._PF = None; src = open(model.ASM, encoding="utf-8").read()                     # the present tables, written and read, are the same text
    with tempfile.TemporaryDirectory(prefix="fit_tables_") as tmp:
        for p, gen in (("pairs", ["gen_pairs.py", "1"]), ("kzone", ["gen_kzone.py"])):
            f = os.path.join(tmp, p + ".f64"); write(p, present(p), f); same = np.array_equal(read(p, f), present(p))
            o = subprocess.run([sys.executable, os.path.join(HERE, "..", "tools", gen[0]), f, *gen[1:], "--pct", "100"], check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
            print(f"{'PASS' if same and o in src else 'FAIL'} {p}: the present table through the weight file and tools/{gen[0]}"); ok = ok and same and o in src
    for p, x in (("pairs", read("pairs", os.path.join(HERE, "weights", "pairs.f64"))), ("kzone", read("kzone", os.path.join(HERE, "weights", "kzone.f64")))):
        same = np.array_equal(np.rint(x), present(p)); print(f"{'PASS' if same else 'FAIL'} {p}: tuner/weights/{p}.f64, rounded, is the table of src/eval.asm"); ok = ok and same
    print("fit_tables selftest", "PASSED" if ok else "FAILED"); sys.exit(0 if ok else 1)


def main():
    if "--selftest" in sys.argv: selftest()
    if sys.argv[1:2] == ["mix"]: return mix(sys.argv[2:])
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("table", choices=sorted(PARTS)); ap.add_argument("--engine", required=True); ap.add_argument("--data", nargs="+", required=True)
    ap.add_argument("--test", nargs="+", default=[]); ap.add_argument("--out", required=True); ap.add_argument("--l2", type=float, default=3e-10)
    ap.add_argument("--steps", type=int, default=200); ap.add_argument("--threads", type=int, default=2); ap.add_argument("--val", type=float, default=0.05)
    a = ap.parse_args()
    if a.steps < 1: ap.error("--steps must be at least 1")
    if a.table == "both":
        if not os.path.isdir(a.out): raise SystemExit(f"{a.out}: no such folder (both writes two files into it)")
        out = {p: out_file(os.path.join(a.out, p + ".f64")) for p in PARTS["both"]}
    else: out = {a.table: out_file(a.out)}
    need_files(*a.data, *a.test); c = labelled.cfg(a.engine); has = [FLAG[p] for p in PARTS[a.table] if c >> model.FLAG_BITS.index(FLAG[p]) & 1]
    if has: raise SystemExit(f"{a.engine} has the table already: build it with {' '.join(f'-D{f}=0' for f in has)}")
    for p, w in cut(a.table, fit(a.table, a.data, a.test, a.engine, a.l2, a.steps, a.threads, a.val)):
        write(p, w, out[p]); print(f"{out[p]}: {len(w)} values x mg / eg, mean |value| {np.abs(w[w != 0]).mean():.1f} cp, largest {np.abs(w).max():.0f}")
    if a.table == "both": print(f"next: python3 tuner/fit_tables.py mix {a.out} --step 50 --out ANOTHER_FOLDER")
    else: print("next: " + NEXT[a.table].format(out[a.table]))


if __name__ == "__main__":
    main()
