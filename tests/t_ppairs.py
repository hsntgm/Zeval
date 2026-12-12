#!/usr/bin/env python3
"""Pawn pairs (EV_PPAIRS): the engine's pawn-pair sum against the tuner's model, with values that are not 0.

So that every slot is tested (also the slots that the tuned table leaves near 0, and the 36 that always cancel), this test writes random
values into a copy of the source first (tuner/apply_params.py patch, seeded) and builds from the copy.
Linux only (nasm, ld, tests/build1.sh).  Builds in a temp dir:
  nc   -DEV_PPAIRS=1 -DEV_PHASH=0           (no pawn cache: the sum is computed at every evaluation)
  c    -DEV_PPAIRS=1                        (the pawn cache keeps the sum; the default of the switch)
  c4   -DEV_PPAIRS=1 -DEV_PHBITS=4          (16 cache entries: many replacements)
  1. model   tuner/check_eval.py on nc and c: engine eval == tuner/model.py (the slots of init_ppairs against pp_slot_own / pp_slot_enemy,
             the sums of ev_side against side_terms), random positions and endgames
  2. mirror  tests/t_mirror.py on c: eval(P) == eval(colour mirror of P) on the same positions
  3. tree    tests/prune_ab.py same nc c c4: the pawn cache does not change the search
  4. faults  -DPPBREAK=1..3 (a wrong fold of the files, an enemy pawn left out of the sum, inner / outer swapped): check_eval must fail on each
usage:  python3 tests/t_ppairs.py [--n 2000] [--seed 1] [--depth 9] [--no-selftest] [--keep]
Exit code 0 = passed, 1 = a check failed, 2 = a build or the harness failed."""
import argparse, os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tuner"))
if not (shutil.which("nasm") and shutil.which("ld")):
    print("SKIP t_ppairs: nasm / ld not found"); sys.exit(2)
try:
    import numpy as np
    import model, apply_params, check_eval
except ImportError as e:
    print(f"ERROR t_ppairs: {e} (needs numpy and python-chess)"); sys.exit(2)

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("--n", type=int, default=2000, help="random positions for check_eval and the mirror scan (plus 20 endgames per set)")
ap.add_argument("--seed", type=int, default=1); ap.add_argument("--depth", type=int, default=9)
ap.add_argument("--no-selftest", action="store_true"); ap.add_argument("--keep", action="store_true")
a = ap.parse_args()

fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        fails.append(msg)


def run(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)


def lines(o):
    """the result lines of a run: stdout only (check_eval writes a note to stderr when no default engine is built, although every script
    here is given its engine); stderr only when stdout is empty"""
    return o.stdout.decode().strip().splitlines() or ["(no output) " + o.stderr.decode().strip()[-300:]]


tmp = tempfile.mkdtemp(prefix="t_ppairs_")
try:
    src = os.path.join(tmp, "src")
    shutil.copytree(os.path.join(ROOT, "src"), src)
    asm = os.path.join(src, "eval.asm")
    t = model.load_tables(asm)
    rng = np.random.default_rng(a.seed)
    tab = dict(t)
    for k in ("evp_mg", "evp_eg"):
        v = t[k].copy()
        v[model.EVP_TAB:] = rng.integers(-60, 61, model.EV_N - model.EVP_TAB)
        tab[k] = v
    text = apply_params.patch(open(asm).read(), tab, "; (t_ppairs: random pawn-pair values)")
    open(asm, "w").write(text)
    r = model.load_tables(asm)
    if not all(np.array_equal(r[k], tab[k]) for k in ("evp_mg", "evp_eg")):
        print("ERROR t_ppairs: the random table does not read back"); sys.exit(2)

    builds = {"nc": ["-DEV_PPAIRS=1", "-DEV_PHASH=0"], "c": ["-DEV_PPAIRS=1"], "c4": ["-DEV_PPAIRS=1", "-DEV_PHBITS=4"]}
    if not a.no_selftest:
        builds.update({f"break{i}": ["-DEV_PPAIRS=1", f"-DPPBREAK={i}"] for i in (1, 2, 3)})
    exe = {}
    for name, flags in builds.items():
        exe[name] = os.path.join(tmp, "zeval_" + name)
        b = run(["sh", os.path.join(HERE, "build1.sh"), exe[name]] + flags, env=dict(os.environ, R=tmp))
        if b.returncode:
            print(f"ERROR t_ppairs: build {name} failed\n{b.stdout.decode()[-800:]}{b.stderr.decode()[-800:]}"); sys.exit(2)

    fens = check_eval.positions(a.n, a.seed) + check_eval.endgame_positions(20, a.seed)
    fenfile = os.path.join(tmp, "fens.txt")
    open(fenfile, "w").write("\n".join(" ".join(f.split()[:4]) for f in fens) + "\n")
    ce = [sys.executable, "-B", os.path.join(ROOT, "tuner", "check_eval.py"), "--asm", asm, "--n", "0", "--fens", fenfile]

    for name in ("nc", "c"):                                                        # 1. model
        o = run(ce + ["--engine", exe[name]])
        line = lines(o)[0]
        check(o.returncode == 0 and "EV_PPAIRS=1" in line, f"model  {name:3s} {line.split('(')[0].strip()}")
    o = run([sys.executable, "-B", os.path.join(HERE, "t_mirror.py"), "--engine", exe["c"], fenfile])          # 2. mirror
    check(o.returncode == 0, "mirror " + lines(o)[-1])
    o = run([sys.executable, "-B", os.path.join(HERE, "prune_ab.py"), "same", exe["nc"], exe["c"], exe["c4"], "--depth", str(a.depth)])   # 3. tree
    check(o.returncode == 0, "tree   " + lines(o)[-1])
    if not a.no_selftest:                                                           # 4. faults
        for i in (1, 2, 3):
            o = run(ce + ["--engine", exe[f"break{i}"]])
            line = lines(o)[0]
            check(o.returncode == 1, f"fault  PPBREAK={i} caught: {line.split('(')[0].strip()}")
finally:
    if a.keep:
        print("kept:", tmp)
    else:
        shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASSED" if not fails else f"FAILED ({len(fails)})")
sys.exit(1 if fails else 0)
