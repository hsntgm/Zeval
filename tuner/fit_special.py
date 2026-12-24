#!/usr/bin/env python3
"""Fit the constants of EV_ENDG2 (EG2_* of src/eval.asm: KQ-KR, KR-KB, KR-KN without pawns) to Syzygy WDL verdicts.

--n random quiet positions per class, win 1, draw 0.5 (also cursed wins and blessed losses).  Loss: that of tune.py; search: intfit.py.
usage: python3 tuner/fit_special.py --tb DIR [--n 4000] [--k K] [--seed 1] [--out special.json]        Needs numpy and python-chess."""
import argparse, json, math, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model, intfit  # noqa: E402
from extract import out_file  # noqa: E402
from fit_scale import tb_positions  # noqa: E402

LIMITS = {"EG2_QR": (0, 3000), "EG2_QEDGE": (0, 100), "EG2_QCLOSE": (0, 100), "EG2_RB": (0, 400), "EG2_RN": (0, 400), "EG2_REDGE": (0, 60),
          "EG2_RNFAR": (0, 60)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tb", required=True); ap.add_argument("--n", type=int, default=4000)
    ap.add_argument("--k", type=float, default=model.K_TUNE); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--out", default="")
    a = ap.parse_args(); a.out = out_file(a.out)
    model.load_cfg(); model.CFG["EV_ENDG"] = 1; model.CFG["EV_ENDG2"] = 1
    t = model.load_tables(); tempo = int(t["tempo"])
    rows = []
    for cls in ("KQvKR", "KRvKB", "KRvKN"):
        for fen, y in tb_positions(a.tb, [cls], a.n, a.seed):
            f = fen.split(); bbw = [0] * 7; bbb = [0] * 7; k = 0
            for ch in f[0]:
                if ch == "/": continue
                if "1" <= ch <= "8": k += ord(ch) - 48; continue
                ty, white = model.PIECE_CODE[ch]
                (bbw if white else bbb)[ty] |= 1 << ((7 - (k >> 3)) * 8 + (k & 7)); k += 1
            c, swhite = model.spec2_class(bbw, bbb)
            wk, bk = bbw[6].bit_length() - 1, bbb[6].bit_length() - 1
            o = bbb if swhite else bbw
            rows.append((c, wk if swhite else bk, bk if swhite else wk, o[2].bit_length() - 1, swhite, f[1] == "w", y))
    print(f"{len(rows)} positions: " + ", ".join(f"{c} {sum(1 for r in rows if r[0] == c)} (wins {sum(1 for r in rows if r[0] == c and r[6] != 0.5)})"
                                                  for c in ("qr", "rb", "rn")), flush=True)
    y = np.array([r[6] for r in rows])

    cls = np.array([r[0] for r in rows])

    def resid(c):
        """label - prediction per position"""
        e = np.array([(v if sw else -v) + (tempo if wtm else -tempo) for k, sk, wk, kn, sw, wtm, _ in rows for v in [model.spec2_value(k, sk, wk, kn, c)]], float)
        return y - 1 / (1 + np.exp(-a.k * e / 400))

    def show(tag, _l, c):
        d = resid(c) ** 2
        print(f"{tag:20s} {d.mean():.6f}  " + "  ".join(f"{k} {d[cls == k].mean():.6f}" for k in ("qr", "rb", "rn") if (cls == k).any()) + "  "
              + " ".join(f"{k[4:]}={v}" for k, v in c.items()), flush=True)
    c0 = model.eg2_consts(); show("start", 0, c0)
    _, c = intfit.search(lambda c: resid(c) / math.sqrt(len(y)), c0, model.EG2_NAMES, LIMITS, (64, 16, 4, 1), log=show)
    if a.out:
        with open(a.out, "w") as fh: json.dump(c, fh, indent=1)


if __name__ == "__main__":
    main()
