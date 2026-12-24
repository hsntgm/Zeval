#!/usr/bin/env python3
"""Self-play games for training: rounds of tests/match.py with the engine against itself, every move saved.

usage: python3 tuner/gen_data.py --engine ./zeval [--rounds 10] [--games 2000] [--movetime 50 | --tc 2+0.02 | --nodes 25000] [--workers N] [--seed0 401]
          [--out tuner/data] [--book random|auto|FILE] [--no-adj | --no-draw-adj] [--opt "Hash=16"] [--pool 0]
Writes DIR/sp_<seed>.jsonl, one file per round (added to if it exists).  Finished rounds stay after Ctrl-C; go on with a higher --seed0.
With --nodes the same start position gives the same game again: every opening is played once, the openings are random and a round whose file exists is
refused.  With a time per move or a clock every opening is played with both colours.
Use other seeds than in the matches that test the result.  About 80 quiet positions per game remain after extract.py."""
import argparse, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", required=True); ap.add_argument("--rounds", type=int, default=10); ap.add_argument("--games", type=int, default=2000)
    ap.add_argument("--movetime", type=int, default=None, help="ms per move (default 50)"); ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--tc", default="", help="clock instead of --movetime, e.g. 2+0.02 (seconds base + increment)")
    ap.add_argument("--nodes", type=int, default=None, help="fixed nodes per move instead of a time, e.g. 25000: the data does not depend on the speed or the load of the machine")
    ap.add_argument("--book", default="random", help="start positions: random (default, 8 random plies), auto (tests/books/noob_3moves.epd), or an EPD book")
    ap.add_argument("--seed0", type=int, default=401); ap.add_argument("--out", default=os.path.join(HERE, "data"))
    ap.add_argument("--pool", type=int, default=0); ap.add_argument("--opt", default="")
    ap.add_argument("--no-adj", action="store_true", help="play every game to its real end (no win / draw adjudication): slower, but the labels are not the engine's own opinion")
    ap.add_argument("--no-draw-adj", action="store_true", help="no draw adjudication, win adjudication kept")
    a = ap.parse_args()
    if a.no_adj and a.no_draw_adj: raise SystemExit("--no-adj already switches off the draw adjudication")
    if a.nodes is not None:
        if a.nodes < 1: raise SystemExit("--nodes: at least 1")
        if a.tc or a.movetime is not None: raise SystemExit("--nodes, --tc and --movetime exclude each other")
        if a.book != "random":
            raise SystemExit("--nodes needs --book random: every round draws its own sample of a book, and an opening that comes twice gives the same game twice")
        for r in range(a.rounds):
            f = os.path.join(a.out, f"sp_{a.seed0 + r}.jsonl")
            for f in (f, f + ".gz"):
                if os.path.exists(f): raise SystemExit(f"{f} exists: with --nodes the same seed gives the same games again. Go on with a higher --seed0")
    os.makedirs(a.out, exist_ok=True)
    match = os.path.join(HERE, "..", "tests", "match.py")
    for r in range(a.rounds):
        seed = a.seed0 + r
        out = os.path.join(a.out, f"sp_{seed}.jsonl")
        cmd = [sys.executable, match, a.engine, a.engine, "--nosprt", "--games", str(a.games), "--movetime", str(50 if a.movetime is None else a.movetime), "--workers", str(a.workers),
               "--seed", str(seed), "--save-games", out, "--book", a.book]
        if a.tc: cmd += ["--tc", a.tc]
        if a.nodes: cmd += ["--nodes", str(a.nodes), "--single"]
        if a.pool: cmd += ["--pool", str(a.pool)]
        if a.no_adj: cmd += ["--no-adj"]
        if a.no_draw_adj: cmd += ["--no-draw-adj"]
        if a.opt: cmd += ["--optA", a.opt, "--optB", a.opt]
        print(f"=== round {r + 1}/{a.rounds}: seed {seed} -> {out}", flush=True)
        rc = subprocess.run(cmd).returncode
        if rc: raise SystemExit(f"tests/match.py ended with exit code {rc}")

if __name__ == "__main__":
    main()
