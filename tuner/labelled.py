"""Labelled positions for fit_tables.py and engine_report.py, and the static evaluation of an engine for them.

One position per line, plain text or .gz:   FEN LABEL [game=NAME] [result=1|0.5|0] [set=val]
  LABEL    expected score of White, 0..1, in a form that extract.py reads: [0.62], c9 "1-0"; ...
  game     positions of one game stay on one side of the validation split; without it a line is a game of its own
  result   the game result, when the label is something else
  set=val  a validation position.  A file without this token gets a split by a hash of the game names"""
import re, shutil, subprocess, zlib
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from extract import fen_fault, need_files, open_text, parse_label

Labelled = namedtuple("Labelled", "fens board ph stm y result val game")        # y = label, result = game result (nan: unknown), game = number of the game
CODE = {c: i for i, c in enumerate("PNBRQKpnbrqk")}
PHASE = (0, 1, 1, 2, 4, 0)
TOKEN = re.compile(r"\b(game|result|set)=(\S+)")


def boards(fens):
    """-> board (n x 64 codes, a1 first, -1 = empty) and game phase 0..1"""
    b = np.full((len(fens), 64), -1, np.int8); ph = np.empty(len(fens), np.float32)
    for i, f in enumerate(fens):
        sq, p = 56, 0
        for ch in f.split(" ", 1)[0]:
            if ch == "/": sq -= 16
            elif ch.isdigit(): sq += int(ch)
            else:
                k = CODE[ch]; b[i, sq] = k; p += PHASE[k % 6]; sq += 1
        ph[i] = min(p, 24) / 24
    return b, ph


def load(path, val=0.05):
    need_files(path)
    fens, y, res, tag, val_set, bad = [], [], [], [], [], 0
    with open_text(path) as f:
        for n, line in enumerate(f):
            t = line.split(None, 4); tok = dict(TOKEN.findall(t[4])) if len(t) > 4 else {}
            lab = parse_label(TOKEN.sub("", t[4])) if len(t) > 4 else None
            if lab is None or fen_fault(line, False): bad += bool(t); continue
            fens.append(" ".join(t[:4]) + " 0 1"); y.append(lab); tag.append(tok.get("game", f"#{n}")); val_set.append(tok.get("set") == "val")
            res.append(float(tok["result"]) if "result" in tok else lab if lab in (0, 0.5, 1) else np.nan)
    if bad: print(f"{path}: {bad} lines without a label or with a broken position", flush=True)
    if not fens: raise SystemExit(f"{path}: no labelled position")
    b, ph = boards(fens); u, game = np.unique(tag, return_inverse=True); v = np.array(val_set)
    if not v.any(): v = np.array([zlib.crc32(g.encode()) % 10000 < val * 10000 for g in u])[game]
    stm = np.array([1 if f.split(" ", 2)[1] == "w" else -1 for f in fens], np.float32)
    return Labelled(fens, b, ph, stm, np.array(y, np.float32), np.array(res), v, game)


def need_engine(engine):
    if not shutil.which(engine): raise SystemExit(f"engine not found: {engine}")


def evals(engine, d, threads=2):
    """the static evaluation (console command eval) of every position, White's view"""
    need_engine(engine)
    def run(ix):
        o = subprocess.run([engine], input="uci\n" + "".join(f"position fen {d.fens[i]}\neval\n" for i in ix) + "quit\n", capture_output=True, text=True).stdout
        v = [int(l[5:]) for l in o.splitlines() if l.startswith("eval ")]
        if len(v) != len(ix): raise SystemExit(f"{engine}: {len(v)} evaluations for {len(ix)} positions")
        return np.array(v, float)
    n = len(d.fens)
    with ThreadPoolExecutor(max(1, threads)) as t:
        return np.concatenate(list(t.map(run, np.array_split(np.arange(n), n // 20000 + 1)))) * d.stm


def cfg(engine):
    """the evaluation switches of an engine (console command evalcfg)"""
    need_engine(engine)
    o = subprocess.run([engine], input="uci\nevalcfg\nquit\n", capture_output=True, text=True).stdout
    m = re.search(r"^evalcfg (\d+)", o, re.M)
    if not m: raise SystemExit(f"{engine}: no answer to evalcfg")
    return int(m.group(1))
