#!/usr/bin/env python3
"""TT_R50 (src/p1_data.asm; on by default, ablation X25_noTTR50): a decided score read from the transposition table (a mate; with SYZYGY a
tablebase score) is used only when the fifty-move counter of the node leaves room for it (halfm + d <= 100 for a mate d plies
away, 99 without R50MATE; halfm + k <= 100 for a tablebase position k plies away).

  golden   the switch changes no search that does not reach such a node: every golden reference (15 variants, with their flags
           plus -DTT_R50=1; the default one also with -DSYZYGY=1; the DEV8SEARCH ones have it off by default) is reproduced exactly
  verify   test build -DTT_R50=1 -DTTR50VERIFY (every decision recomputed in another way, exit code 21 on a difference), also with
           -DR50MATE=0 (limit 99): mate positions are searched at counter 0 and then, with the table kept, at counters around the
           limit of their mate (the entries of the first search are read at a higher counter).  The engine never stops; the
           counters ("ttr50") show dropped scores, scores kept at slack 0 and dropped at slack -1.  Every mate reported at
           counter h <= 99, with the kept table and by a fresh engine, fits (plies + h <= limit; these positions have no capture or
           pawn move on the way).  Where the two verdicts differ (a mate close to the limit that one of the two searches finds) the
           split is printed: which search finds it depends on the tree, not on the rule.
  tb       (--tb DIR) the same with a SYZYGY build and the tables, on random 6-men positions with a capture into the tables at
           counters 0 and 92 .. 99: no stop, decided tablebase scores dropped, and the line of every tablebase score printed at the
           root never passes a fifty-move draw.  Pawnless positions of 6 men at counters 96 / 99 after a search at counter 0: every
           decided score has the sign of the true value (searched to the end of the counter, the tables after a capture); the
           number of wrong ones of a build without TT_R50 is printed (a kept loss for every move of the defender reaches the root)

usage: python3 tests/t_ttr50.py [--tb DIR] [--depth 24] [--n 40] [--quick]      (Linux: nasm, ld; --tb needs python-chess)
Exit code 0 = all passed, 1 = a check failed, 2 = a tool failed."""
import argparse, os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from _eng import start, expect, finish
FAILS = []
MATE, TBW = 30000, 29799
GOLDEN = {"golden_depth8.json": "", "golden_depth8_nopairs.json": "-DEV_PAIRS=0", "golden_depth8_nokzone.json": "-DEV_KZONE=0",
          "golden_depth8_noscmg.json": "-DEV_SCMG=0", "golden_depth8_nostaged.json": "-DEV_SCMG=0 -DSTAGED=0",
          "golden_depth8_ttfirst.json": "-DEV_SCMG=0 -DSTAGED=0 -DTTFIRST=1",
          "golden_depth8_noklines.json": "-DEV_SCMG=0 -DSTAGED=0 -DEV_KLINES=0",
          "golden_depth8_zeval10.json": "-DEV_SCMG=0 -DSTAGED=0 -DCAPHIST=0 -DEV_KLINES=0 -DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0 -DEV_KS2=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0",
          "golden_depth8_sem2.json": "-DEV_SCMG=0 -DSTAGED=0 -DCAPHIST=0 -DEV_KLINES=0 -DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0 -DEV_KS2=0 "
                                     "-DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0 -DSE_M=2 -DSE_TTD=3",
          "golden_depth8_nosing.json": "-DEV_SCMG=0 -DSTAGED=0 -DCAPHIST=0 -DEV_KLINES=0 -DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0 -DEV_KS2=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0 -DSING=0",
          "golden_depth8_nosing_nocont.json": "-DEV_SCMG=0 -DSTAGED=0 -DCAPHIST=0 -DCONTHIST=0 -DSING=0 -DEV_KLINES=0 -DEV_KS2=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0",
          "golden_depth8_evalfull0.json": "-DSTAGED=0 -DCAPHIST=0 -DEVAL_FULL=0 -DSING=0 -DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0",
          "golden_depth8_dev8search.json": "-DSTAGED=0 -DDEV8SEARCH -DEVAL_FULL=0",
          "golden_depth8_0x88.json": "-DBB=0 -DDEV8SEARCH",
          "golden_depth8_0x88_nosee.json": "-DBB=0 -DDEV8SEARCH -DSEE_QS=0 -DSEE_ORD=0 -DSEE_BADLAST=0 -DSEE_PC=0 -DSEE_CM=0 -DSEE_PQ=0 "
                                           "-DSEE_QM=0"}
# positions with a mate (side to move mates: > 0, is mated: < 0), found at counter 0 by a depth-24 search (the rook mate of the
# third one needs depth 23 with the E34 tables)
MATES = ["7k/8/8/8/8/8/8/R3K3 w - -", "8/8/8/4k3/8/8/8/3QK3 w - -", "7k/R7/8/8/8/8/8/4K3 b - -", "8/5k2/8/8/8/2K5/8/1Q6 b - -",
         "6k1/8/6K1/8/8/8/8/7R b - -", "8/8/8/8/8/k7/2K5/1Q6 w - -"]


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)


def build(out, flags):
    p = subprocess.run(["sh", os.path.join(HERE, "build1.sh"), out] + flags.split(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True)
    if p.returncode:
        print(p.stdout)
        sys.exit(f"ERROR: build {flags} failed")


class Eng:
    def __init__(self, path, opts=()):
        self.p = start([path])
        self.w("uci")
        expect(self.p, "uciok")
        for o in opts:
            self.w(o)
        self.w("isready")
        expect(self.p, "readyok", timeout=300)

    def w(self, s):
        self.p.stdin.write(s + "\n")
        self.p.stdin.flush()

    def go(self, fen, depth, pv=False):
        """-> (kind, value) of the last info line of 'go depth' (with pv=True: (kind, value, [moves])), or None when the engine is gone"""
        self.w("position fen " + fen)
        self.w(f"go depth {depth}")
        lines = []
        try:
            expect(self.p, "bestmove", timeout=900, collect=lines)
        except Exception:
            return None
        info = [ln for ln in lines if ln.startswith("info depth") and " score " in ln]
        if not info:
            return ("none", 0)
        t = info[-1].split()
        i = t.index("score")
        if pv:
            return (t[i + 1], int(t[i + 2]), t[t.index("pv") + 1:] if "pv" in t else [])
        return (t[i + 1], int(t[i + 2]))

    def counters(self):
        self.w("ttr50")
        self.w("isready")
        lines = []
        expect(self.p, "readyok", timeout=60, collect=lines)
        for ln in lines:
            if ln.startswith("ttr50 "):
                return [int(x) for x in ln.split()[1:]]
        return None

    def close(self):
        self.w("quit")
        return finish(self.p)


def plies(r):
    """plies to the mate of a mate score (kind, moves): the mating side moves first, the mated side is to move"""
    return 2 * r[1] - 1 if r[1] > 0 else -2 * r[1]


def mate_scenario(eng, depth, limit, label):
    tot = [0] * 6
    bad_fit, bad_agree, gone = [], [], []
    for f in MATES:
        e = Eng(eng)
        r0 = e.go(f + " 0 1", depth)
        if r0 is None or r0[0] != "mate":
            gone.append((f, 0, r0))
            e.close()
            continue
        d = plies(r0)
        hs = sorted(h for h in {limit - d - 1, limit - d, limit - d + 1, limit - d + 2, 95, 99} if 0 <= h <= 99)  # 100: drawn already
        for h in hs:
            r = e.go(f"{f} {h} 1", depth)
            if r is None:
                gone.append((f, h, "the engine stopped"))
                break
            if r[0] == "mate" and plies(r) + h > limit:
                bad_fit.append((f, h, r))
            fresh = Eng(eng)
            rf = fresh.go(f"{f} {h} 1", depth)
            fresh.close()
            if rf is not None and rf[0] == "mate" and plies(rf) + h > limit:
                bad_fit.append((f, h, "fresh", rf))
            if (r[0] == "mate") != (rf is not None and rf[0] == "mate") or (r[0] == "mate" and r != rf):
                bad_agree.append((f, h, r, rf))         # a mate close to the limit that only one of the two searches finds
        c = e.counters()
        rc = e.close()
        if c is None or rc != 0:
            gone.append((f, "exit", rc))
        else:
            tot = [a + b for a, b in zip(tot, c)]
    check(not gone, f"{label}: the engine never stopped (exit code 21: a decision differs from ttr50_v) ({gone[:3]})")
    check(tot[2] > 0 and tot[3] > 0 and tot[4] > 0,
          f"{label}: decided mates read {tot[0]}, dropped {tot[2]}, kept at slack 0 {tot[3]}, dropped at slack -1 {tot[4]} "
          f"(of {tot[5]} decisions)")
    check(not bad_fit, f"{label}: every mate reported at counter h, with the kept table and by a fresh engine, fits the limit {limit} "
          f"({bad_fit[:3]})")
    kept = sum(1 for f, h, r, rf in bad_agree if r[0] == "mate" and not (rf is not None and rf[0] == "mate" and plies(rf) <= plies(r)))
    print(f"     {label}: {len(bad_agree)} verdicts differ from a fresh engine's ({kept} with the shorter or only mate found with the kept "
          f"table, {len(bad_agree) - kept} by the fresh engine) {bad_agree[:3]}")


def truth(b, t, memo):
    """the value of the position for the side to move under the fifty-move rule (1 win, 0 draw, -1 loss; a mate on the 100th
    half-move counts): searched to the end of the counter, positions of 5 men right after a capture by the tables (no pawns: a
    capture is the only reset)"""
    key = b.fen()
    if key in memo:
        return memo[key]
    if b.is_checkmate():
        v = -1
    elif b.is_stalemate() or b.is_insufficient_material() or b.halfmove_clock >= 100:
        v = 0
    elif len(b.piece_map()) <= 5 and b.halfmove_clock == 0:
        w = t.probe_wdl(b)
        v = 1 if w == 2 else -1 if w == -2 else 0
    else:
        v = -1
        for m in list(b.legal_moves):
            b.push(m)
            v = max(v, -truth(b, t, memo))
            b.pop()
            if v == 1:
                break
    memo[key] = v
    return v


def tb_truth(engs, tbdir, n, depth):
    """pawnless positions of 6 men at counters 96 .. 99, searched after the same position at counter 0 (the table kept): a
    decided score (tablebase band or mate) must have the sign of the true value under the fifty-move rule"""
    import chess, chess.syzygy
    from t_tbsearch import six_men
    from t_syzygy import disk_tables
    W, _ = disk_tables(tbdir)
    fens = [" ".join(f.split()[:4]) for f in six_men(W, 4 * n, 7) if "p" not in f.split()[0].lower()][:n]
    res = {}
    with chess.syzygy.open_tablebase(tbdir) as t:
        for name, eng in engs:
            e = Eng(eng, [f"setoption name SyzygyPath value {tbdir}"])
            wrong, claims = [], 0
            for f in fens:
                e.go(f + " 0 1", depth)
                for h in (92, 96, 99):
                    r = e.go(f"{f} {h} 1", depth)
                    if h == 92:
                        continue                            # (fills the table further; the truth search would be too deep)
                    dec = r[0] == "mate" or (r[0] == "cp" and abs(r[1]) >= TBW - 127)
                    if dec:
                        claims += 1
                        v = truth(chess.Board(f"{f} {h} 1"), t, {})
                        if v != (1 if r[1] > 0 else -1):
                            wrong.append((f, h, r, v))
            e.close()
            res[name] = (claims, wrong)
    return res


def tb_scenario(eng, tbdir, n, depth):
    from t_tbsearch import six_men
    from t_syzygy import disk_tables
    W, _ = disk_tables(tbdir)
    fens = [" ".join(f.split()[:4]) for f in six_men(W, n, 7)]
    import chess
    tot = [0] * 6
    bad_fit, gone, nband = [], [], [0]
    e = Eng(eng, [f"setoption name SyzygyPath value {tbdir}"])
    for f in fens:
        if e.go(f + " 0 1", depth) is None:
            gone.append((f, 0))
            break
        for h in (92, 96, 99):
            r = e.go(f"{f} {h} 1", depth, pv=True)
            if r is None:
                gone.append((f, h))
                break
            if r[0] == "cp" and TBW - 127 <= abs(r[1]) <= TBW:     # a tablebase score: its line never passes a fifty-move draw
                nband[0] += 1
                b = chess.Board(f"{f} {h} 1")
                for mv in r[2]:
                    if b.halfmove_clock >= 100:
                        bad_fit.append((f, h, r[:2], " ".join(r[2])))
                        break
                    b.push_uci(mv)
        if gone:
            break
    c = e.counters() if not gone else None
    rc = e.close()
    if c is None or rc != 0:
        gone.append(("exit", rc))
    else:
        tot = c
    check(not gone, f"tb: the engine never stopped ({gone[:3]})")
    check(tot[1] > 0 and tot[2] > 0, f"tb: {len(fens)} positions of 6 men: decided tablebase scores read {tot[1]}, mates {tot[0]}, "
          f"dropped {tot[2]}, kept at slack 0 {tot[3]}, dropped at slack -1 {tot[4]}")
    check(not bad_fit, f"tb: {nband[0]} tablebase scores at counters 92 .. 99: no line passes a fifty-move draw ({bad_fit[:3]})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tb", default="")
    ap.add_argument("--depth", type=int, default=24)
    ap.add_argument("--n", type=int, default=40, help="--tb: positions of 6 men")
    ap.add_argument("--quick", action="store_true", help="no golden matrix")
    a = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="t_ttr50_")
    try:
        eng = os.path.join(tmp, "z")
        if not a.quick:
            for gfile, flags in GOLDEN.items():
                for extra in ([" -DTT_R50=1", " -DTT_R50=1 -DSYZYGY=1"] if gfile == "golden_depth8.json" else [" -DTT_R50=1"]):
                    build(eng, flags + extra)
                    p = subprocess.run([sys.executable, os.path.join(HERE, "t_golden.py"), eng, os.path.join(HERE, gfile)],
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                    last = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
                    check(p.returncode == 0, f"golden: {gfile} with {(flags + extra).strip()}: {last}")
        for flags, limit, label in (("-DTT_R50=1 -DTTR50VERIFY", 100, "verify"),
                                    ("-DTT_R50=1 -DTTR50VERIFY -DR50MATE=0", 99, "verify R50MATE 0"),
                                    ("-DTT_R50=1 -DTTR50VERIFY -DSYZYGY=1", 100, "verify SYZYGY 1, no tables")):
            build(eng, flags)
            mate_scenario(eng, a.depth, limit, label)
        if a.tb:
            tbdir = os.path.abspath(a.tb)
            build(eng, "-DTT_R50=1 -DTTR50VERIFY -DSYZYGY=1")
            tb_scenario(eng, tbdir, a.n, 10)
            off = os.path.join(tmp, "z_off")
            build(off, "-DSYZYGY=1 -DTT_R50=0")
            r = tb_truth([("TT_R50 1", eng), ("TT_R50 0", off)], tbdir, a.n, 10)
            c1, w1 = r["TT_R50 1"]
            c0, w0 = r["TT_R50 0"]
            check(not w1, f"tb truth: {c1} decided scores at counters 96 / 99 of pawnless positions of 6 men, every one with the sign "
                  f"of the true value under the fifty-move rule ({len(w1)} not, e.g. {w1[:2]})")
            print(f"     tb truth: without TT_R50 {len(w0)} of {c0} decided scores are wrong, e.g. {w0[:2]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
