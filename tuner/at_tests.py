#!/usr/bin/env python3
"""Tests of tuner/autotune.py and its parts, on Linux and Windows.

usage: python3 tuner/at_tests.py             readers, archives, refusals, side of the labels, plans, verdicts, sets, match.py --state, resolve.py --epd     (2 min)
       python3 tuner/at_tests.py --smoke     and one whole run on small data: both engines, a few games, the report                              (6 min)
       python3 tuner/at_tests.py --full      and the same run killed again and again: the result must be the same, no process may be left
       --only NAME,...   some of the tests;  --keep DIR   the work folder stays there
Needs what autotune.py needs.  The engine is dist/zeval (zeval.exe); it is built when it is missing or older than the source."""
import argparse, bz2, glob, gzip, io, json, lzma, math, os, random, shutil, subprocess, sys, tarfile, tempfile, time, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "tests"))
import chess, chess.pgn                                                       # noqa: E402
import at_build, at_ingest, at_inspect, autotune                              # noqa: E402

EXE = os.path.join(ROOT, "dist", autotune.EXE); bad = 0; W = ""
TXT = {1.0: "1-0", 0.5: "1/2-1/2", 0.0: "0-1"}


def check(ok, what, more=""):
    global bad
    print(("ok     " if ok else "FAILED ") + what + ("" if ok or not more else f"   {str(more)[:400]!a}"), flush=True); bad += not ok


def run(*cmd, **kw):
    r = subprocess.run([sys.executable, *map(str, cmd)], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONUTF8="1"), **kw)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def games(n, seed=1):
    """random legal games: [(moves, result)]"""
    rng = random.Random(seed); out = []
    for _ in range(n):
        b = chess.Board(); M = []
        for _ in range(rng.randint(40, 90)):
            L = list(b.legal_moves)
            if not L: break
            m = rng.choice(L); M.append(m); b.push(m)
        out.append((M, rng.choice((1.0, 0.5, 0.0))))
    return out


def positions(n, seed=1):
    """different legal positions, not over, at least 8 pieces: [(FEN of 4 fields, White's result)]"""
    out = {}; rng = random.Random(seed)
    for M, y in games(n, seed):
        b = chess.Board()
        for i, m in enumerate(M):
            b.push(m)
            if i > 6 and rng.random() < 0.3 and any(b.legal_moves) and len(b.piece_map()) >= 8: out.setdefault(" ".join(b.fen().split()[:4]), y)
        if len(out) >= n: break
    return list(out.items())[:n]


def put(path, data):
    path = os.path.join(W, path); os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f: f.write(data.encode() if isinstance(data, str) else data)
    return path


def ingest(name, *paths, workers=2):
    """at_ingest.py read -> {file name: record}, output folder"""
    o = os.path.join(W, "o_" + name); shutil.rmtree(o, ignore_errors=True); rc, out = run("tuner/at_ingest.py", "read", o, *paths, "--workers", workers)
    if rc: check(False, name, out); return {}, o
    with open(os.path.join(o, "sources.json"), encoding="utf-8") as f: return {s["name"]: s for s in json.load(f)}, o


def labels(o, s):
    with open(os.path.join(o, s["path"]), encoding="utf-8") as f: return {l.split(" [")[0]: float(l.split("[")[1].split("]")[0]) for l in f}


# ---------------------------------------------------------------------------------------------------------------- the tests
def t_formats():
    """every kind of line gives the right label, read as White's"""
    P = positions(120); rng = random.Random(2); stm = lambda f, y: y if f.split()[1] == "w" else 1 - y; num = lambda y: f"{y:.1f}"
    F = {"c9": ("result text", lambda f, y: f'{f} c9 "{TXT[y]}";'), "c9_6": ("result text", lambda f, y: f'{f} 0 12 c9 "{TXT[y]}";'), "bare": ("result text", lambda f, y: f"{f} 3 40 {TXT[y]}"),
         "quoted": ("result text", lambda f, y: f'{f} "{TXT[y]}"'), "bracket": ("[x]", lambda f, y: f"{f} 0 1 [{num(y)}]"), "bracket_score": ("[x]", lambda f, y: f"{f} 0 1 [{num(y)}] {rng.randint(-300, 300)}"),
         "pipe": ("| score | x", lambda f, y: f"{f} 0 1 | {rng.randint(-300, 300)} | {num(y)}"), "pipe_int": ("| score | x", lambda f, y: f"{f} 0 1 | {rng.randint(-300, 300)} | {y:g}"),
         "c1c2": ("c2", lambda f, y: f"{f} c1 {rng.random():.2f}; c2 {num(y)};"), "c2_int": ("c2", lambda f, y: f"{f} c2 {y:g};"), "pgn": ("pgn=", lambda f, y: f"{f} 30 56; c8b8 - pgn={num(stm(f, y))} len=160"),
         "result": ("result=", lambda f, y: f"{f} [0.387] game={rng.randint(1, 20)} result={num(y)} set=val"), "decimal": ("decimal", lambda f, y: f"{f} 0 1,{num(y)}"), "wdl": ("wdl=", lambda f, y: f"{f} ce 12; wdl={num(y)};")}
    paths = [put(f"fmt/{n}.txt", "\n".join(fn(f, y) for f, y in P) + "\n") for n, (_, fn) in F.items()]
    paths.append(put("fmt/plain.txt", "".join(f"fen {f} 0 1\nmove e2e4\nscore 12\nply {i}\nresult {round(2 * stm(f, y) - 1)}\ne\n" for i, (f, y) in enumerate(P)))); F["plain"] = ("plain", None)
    paths.append(put("fmt/utf16.txt", "\r\n".join(f"{f} [{num(y)}]" for f, y in P).encode("utf-16"))); F["utf16"] = ("[x]", None)
    paths.append(put("fmt/bom_crlf.txt", b"\xef\xbb\xbf" + "\r\n".join(f"{f} [{num(y)}]" for f, y in P).encode())); F["bom_crlf"] = ("[x]", None); S, o = ingest("formats", *paths); want = dict(P)
    for n, (kind, _) in F.items():
        s = S.get(n + ".txt", {}); g = labels(o, s) if "path" in s and "refused" not in s else {}; check(s.get("format") == kind and g == want, f"format {n}", s.get("refused") or (s.get("format"), len(g)))


def t_games():
    """PGN and games of tests/match.py: result, positions, games that are left out"""
    G = games(30, 3); txt = []
    for i, (M, y) in enumerate(G):
        b = chess.Board(); s = [f'[Event "x"]\n[Site "a [b]"]\n[Result "{TXT[y]}"]' + ('\n[Termination "time forfeit"]' if i == 5 else '\n[Variant "Atomic"]' if i == 6 else "") + "\n"]; mv = []
        for m in M: mv.append((f"{b.fullmove_number}. " if b.turn else "") + b.san(m) + (" {+0.35/12 1.2s}" if len(mv) % 3 == 0 else "")); b.push(m)
        txt.append(s[0] + "\n" + " ".join(mv) + f" {TXT[y] if i != 7 else '*'}\n")
    txt[7] = txt[7].replace(f'[Result "{TXT[G[7][1]]}"]', '[Result "*"]'); txt[8] = txt[8].replace("\n\n", "\n\n1. e5 ", 1)
    p = put("g/a.pgn", "\n".join(txt)); S, o = ingest("games", p); s = S["a.pgn"]; c = s.get("counts", {})
    check(s.get("format") == "PGN" and s["kept"] == 26 and all(c.get("drop " + k) == 1 for k in ("no result", "variant", "time loss or abandoned", "illegal move")), "PGN: 26 of 30 games, four reasons", s)
    with open(os.path.join(o, s["path"]), encoding="utf-8") as f: R = [json.loads(l) for l in f]
    k = [i for i in range(30) if i not in (5, 6, 7, 8)]; ok = True
    for r, i in zip(R, k):
        b = chess.Board(); [b.push(m) for m in G[i][0][:at_ingest.SKIP_PLIES]]; ok &= r["result_white"] == G[i][1] and r["plies"][0][0] == b.fen() and len(r["plies"]) == len(G[i][0]) - at_ingest.SKIP_PLIES
        ok &= r["plies"][0][3] == int(b.is_capture(G[i][0][at_ingest.SKIP_PLIES]))
    check(ok, "PGN: results, positions and captures"); L = [json.dumps(r) for r in R]; bad_ = dict(R[1], adj="fail")
    S, o = ingest("jsonl", put("g/b.jsonl", "\n".join(L + [json.dumps(bad_), '{"plies": [1'])))
    check(S["b.jsonl"].get("kept") == 26 and S["b.jsonl"]["counts"].get("drop engine failure") == 1 and S["b.jsonl"]["bad"] == 1, "match.py games: a failed game and a cut line are left out", S["b.jsonl"])
    S, o = ingest("again", put("g/c.jsonl", "\n".join(L + [json.dumps(dict(r, who="A_black")) for r in R[:4]])), put("g/d.jsonl", "\n".join(L[:9] + [json.dumps(dict(R[0], plies=R[0]["plies"][:25]))])))
    check(S["c.jsonl"].get("kept") == 26 and S["c.jsonl"]["counts"]["drop repeats another game"] == 4 and S["d.jsonl"].get("kept") == 1, "the same game twice, in one file or two, is used once", S)


def t_refuse():
    """what is not clear is refused with a reason, never guessed"""
    P = positions(120, 4); T = lambda fn: "\n".join(fn(f, y, i) for i, (f, y) in enumerate(P)) + "\n"
    C = {"only_eval.epd": (T(lambda f, y, i: f"{f} ce {i}; sf11=-0.{i};"), "without a game result"), "eval_zero.epd": (T(lambda f, y, i: f"{f} 0 1 ; sf11=0.0"), "without a game result"),
         "two.epd": (T(lambda f, y, i: f"{f} [{y}]" if i % 3 else f'{f} c9 "{TXT[y]}";'), "two formats"), "bin.binpack": (bytes(range(256)) * 300, "binary"), "README.md": ("# Data\n\nSome text about chess.\n" * 9, "no training data"),
         "empty.epd": ("", "empty"), "fens.epd": (T(lambda f, y, i: f"{f} 0 1"), "without a game result"), "broken.gz": (gzip.compress(T(lambda f, y, i: f"{f} [{y}]").encode() * 30)[:-900], "broken"),
         "half.epd": (T(lambda f, y, i: f"{f} [{y}]" if i % 4 else f"{f} [oops]"), "cannot be read"), "960.epd": (T(lambda f, y, i: f"{f.split()[0]} {f.split()[1]} HAha - [{y}]"), "castling rights")}
    S, o = ingest("refuse", *[put("bad/" + n, d) for n, (d, _) in C.items()])
    for n, (_, why) in C.items(): check(why in S[n].get("refused", ""), f"refused: {n}", S[n].get("refused", "used"))
    f, y = P[0]; b = [f"{f} [{y}]" for f, y in P] * 9; row = "8/8/8/8/8/8/8/K1k5 w - -"
    L = b + [f"{row} [0.5]", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQQBNR w - - [1.0]", "rnbqkbnr/pppp1ppp/8/8/8/8/PPPPPPPP/RNBKQBNR w KQkq - [1.0]", "4k3/8/8/8/8/8/PPPP1PPP/4RK2 w - - [1.0]"]
    S, o = ingest("drops", put("bad/d.epd", "\n".join(L))); c = S["d.epd"].get("counts", {})
    check(S["d.epd"].get("kept") == len(b) and sum(v for k, v in c.items() if k.startswith("drop")) == 4 and c.get("drop king can be taken") == 1, "broken positions are left out and counted", c)


def t_archives():
    P = positions(60, 5); t = "\n".join(f"{f} [{y}]" for f, y in P).encode(); n = len(P); u = lambda k: t + f"\n{P[k][0]} [0.5]".encode()
    def zp(files, how=zipfile.ZIP_DEFLATED):
        o = io.BytesIO()
        with zipfile.ZipFile(o, "w", how) as f: [f.writestr(k, v) for k, v in files.items()]
        return o.getvalue()
    def tr(files, mode):
        o = io.BytesIO()
        with tarfile.open(fileobj=o, mode=mode) as f:
            for k, v in files.items(): i = tarfile.TarInfo(k); i.size = len(v); f.addfile(i, io.BytesIO(v))
        return o.getvalue()
    A = {"a.zip": zp({"x/p.epd": u(1), "README": b"hello\n", "__MACOSX/x": b"\0"}), "stored.zip": zp({"p.epd": u(2)}, zipfile.ZIP_STORED), "t.tar.gz": tr({"d/p.epd": u(3)}, "w:gz"), "t.tar": tr({"p.epd": u(4)}, "w"), "p.epd.bz2": bz2.compress(u(5)),
         "p.epd.xz": lzma.compress(u(6)), "wrong_name.txt": gzip.compress(u(7)), "nested.zip": zp({"in.zip": zp({"p.tar.xz": tr({"p.epd": u(8)}, "w:xz")})}), "up.zip": zp({"../../evil.epd": u(9)}), "cut.zip": zp({"p.epd": u(10) * 40})[:-60]}
    try: import zstandard; A["p.epd.zst"] = zstandard.ZstdCompressor().compress(u(11))
    except ImportError: pass
    d = os.path.dirname([put("arc/" + k, v) for k, v in A.items()][0]); before = set(glob.glob(os.path.join(W, "**"), recursive=True)); S, o = ingest("archives", d)
    ok = {k: s for k, s in S.items() if "refused" not in s and s["kept"] == n + 1 and s["format"] == "[x]"}
    for a in A:
        k = [x for x in S if x.split("/")[0] == a]
        if a == "cut.zip": check(len(k) == 1 and "broken" in S[k[0]]["refused"], "archive cut.zip is refused", [S[x] for x in k])
        else: check(any(x in ok for x in k), f"archive {a}", [S[x] for x in k])
    check("a.zip/README" in S and "no training data" in S["a.zip/README"]["refused"] and not any("MACOSX" in x for x in S), "a file in an archive that is no data is listed")
    check(not [x for x in set(glob.glob(os.path.join(W, "**"), recursive=True)) - before if "evil" in x] and not glob.glob(os.path.join(o, "tmp*")), "nothing is written to a path from an archive")
    S, o = ingest("twice", put("tw/a.epd", t), put("tw/b.epd.gz", gzip.compress(t))); check("the same content" in S["b.epd.gz"].get("refused", ""), "the same data twice is used once", S)


def lines_of(name, n):
    with gzip.open(os.path.join(HERE, "data", name), "rt") as f: return [l for _, l in zip(range(n), f)]


def t_side():
    """the side of the labels is measured; what is not clear stops"""
    L = [l.split(None, 4) for l in lines_of("tables_test.epd.gz", 9000)]; X = [(" ".join(f[:4]), float(f[4].split("result=")[1].split()[0])) for f in L]; rng = random.Random(1); rng.shuffle(X); ys = [y for _, y in X]; rng.shuffle(ys)
    T = {"white": X, "stm": [(f, y if f.split()[1] == "w" else 1 - y) for f, y in X], "shuffled": [(f, y) for (f, _), y in zip(X, ys)], "other": [(f, 1 - y) for f, y in X], "few": [x for x in X if x[0].split()[1] == "b"][:60],
         "onlyw": [x for x in X if x[0].split()[1] == "w"]}
    S, o = ingest("side", *[put(f"side/{n}.epd", "\n".join(f"{f} [{y}]" for f, y in v)) for n, v in T.items()]); rc, out = run("tuner/at_inspect.py", "look", o, "--engine", EXE, "--workers", 2)
    if rc: return check(False, "at_inspect.py look", out)
    with open(os.path.join(o, "look.json"), encoding="utf-8") as f: K = json.load(f)
    r = {n[:-4]: at_inspect.read_side(s, K[s["id"]]["side"], "auto") for n, s in S.items()}
    check(r["white"][0] is False and not r["white"][2], "labels from White's view", r["white"]); check(r["stm"][0] is True and not r["stm"][2], "labels from the side to move are turned", r["stm"])
    check("nothing to do" in (r["shuffled"][2] or ""), "shuffled labels stop", r["shuffled"]); check("other side" in (r["other"][2] or ""), "labels of the wrong side stop", r["other"]); check("to measure" in (r["few"][2] or "") or "not clear" in (r["few"][2] or ""), "too few positions are not clear", r["few"])
    check(r["onlyw"][2] is None and r["onlyw"][0] is False, "White to move everywhere", r["onlyw"]); s = dict(S["stm.epd"], text_result=True); check("contradict" in (at_inspect.read_side(s, K[s["id"]]["side"], "auto")[2] or ""), "a result by name that is turned stops")
    check(all(K[S[f"{n}.epd"]["id"]]["quiet"] for n in ("white", "stm")), "a quiet set is seen as quiet", K[S["white.epd"]["id"]]["tactics"])
    # results of players to whom the move is worth 40 cp more than the tempo: as in positions where the side to move still has a threat
    import model
    model.set_switches(""); tb = model.load_tables(); E = [(f, model.int_eval(f, tb)) for f, _ in X]; p = lambda f, e: 1 / (1 + math.exp(-0.0065 * (e + 40) * (1 if f.split()[1] == "w" else -1))); E = [(f, p(f, e)) for f, e in E if e is not None]
    T = {"threats": [(f, float(rng.random() < q)) for f, q in E], "soft": [(f, round(q, 4)) for f, q in E]}; T["threats_stm"] = [(f, y if f.split()[1] == "w" else 1 - y) for f, y in T["threats"]]
    S, o = ingest("threats", *[put(f"side/{n}.epd", "\n".join(f"{f} [{y}]" for f, y in v)) for n, v in T.items()]); run("tuner/at_inspect.py", "look", o, "--engine", EXE, "--workers", 2)
    with open(os.path.join(o, "look.json"), encoding="utf-8") as f: L = json.load(f)
    K = {n[:-4]: L[s["id"]] for n, s in S.items()}
    check(all(not K[n]["quiet"] and abs(K[n]["tactics"]["gain"] - 40) < 4 * K[n]["tactics"]["gain_sd"] < 30 for n in ("threats", "threats_stm")), "a tempo far above the present one: not quiet", {n: K[n]["tactics"] for n in K})
    check(S["soft.epd"]["soft"] and K["soft"]["quiet"], "not for labels of an evaluation", K["soft"]["tactics"])
    P = [f"{f} [{y}]" for f, y in positions(2500, 9)]; S, o = ingest("noisy", put("side/noisy.epd", "\n".join(P))); run("tuner/at_inspect.py", "look", o, "--engine", EXE, "--workers", 2)
    with open(os.path.join(o, "look.json"), encoding="utf-8") as f: K = json.load(f)
    check(not K["s1"]["quiet"] and K["speed"]["8"] > K["speed"]["12"] > 0, "every position of random games is not quiet; the searches are timed", K)


def t_plan():
    """the decisions for sets of every size"""
    def src(i, n, g, **k): return dict({"id": i, "name": i, "path": i, "games_file": False, "soft": False, "format": "[x]", "kept": n, "lines": n, "games": g, "bad": 0, "stm_format": False, "text_result": False, "labels": 3, "counts": {}}, **k)
    side = {"n": 2000, "corr": 0.6, "z": 20.0, "n_white": 2000, "corr_white": 0.6}; look = lambda q=True: {"side": side, "quiet": q}; o = dict(pov="auto", allow_soft=False, search_hours=8, max_pos=1e7, depth=0, per_game=0, workers=10, test=0.1, stages="auto")
    def plan(S, L, **k): p = at_inspect.make_plan(S, L, dict(o, **k)); at_inspect.text(p, S); return p
    A = src("a", 2000000, 150000); B = src("b", 5000000, 400000, soft=True); G = src("g", 100000, 100000, games_file=True, format="PGN"); sp = {"8": 300.0, "12": 130.0}
    p = plan([A], {"a": look()}); check(p["tune"] and p["ks2"] and p["priors"][0] == 100 and p["val"] == 0.1 and not p["stop"], "two million results: everything")
    p = plan([B], {"b": look()}); check("evaluation" in p["stop"], "labels of an evaluation alone stop"); check(not plan([B], {"b": look()}, allow_soft=True)["stop"], "--allow-soft")
    p = plan([A, B], {"a": look(), "b": look()}); s = [e["n"] * e["keep_games"] * e["keep_pos"] for e in p["sources"]]; check(abs(s[1] / sum(s) - 0.4) < 1e-6 and s[0] == 2000000, "they are 40 % at most", s)
    p = plan([A], {"a": look()}, max_pos=5e5); e = p["sources"][0]; check(abs(e["n"] * e["keep_games"] * e["keep_pos"] - 5e5) < 1 and p["positions"] == 500000 and e["n"] * e["keep_pos"] / e["games"] >= 9.99, "the memory limits the set; games keep 10 positions", e)
    p = plan([G], {"g": look(False), "speed": sp}); e = p["sources"][0]; check((e["depth"], e["per_game"], e["keep_games"]) == (12, 10, 1.0), "games: depth 12, 10 positions", e)
    p = plan([G], {"g": look(False), "speed": sp}, search_hours=1.2); e = p["sources"][0]; check((e["depth"], e["per_game"], e["keep_games"]) == (8, 10, 1.0), "less time: depth 8", e)
    p = plan([G], {"g": look(False), "speed": sp}, search_hours=0.1); e = p["sources"][0]; check(e["per_game"] == 5 and e["keep_games"] < 0.3 and p["hours"]["search"] < 0.11, "little time: a part of the games", e)
    p = plan([A], {"a": look()}, phase_balance=0.25); check(p["positions"] == 500000 and not p["ks2"], "--phase-balance counts what is left"); p = plan([src("c", 9000, 900)], {"c": look()}); check(not p["tune"], "9000 positions are not tuned"); p = plan([src("c", 50000, 0)], {"c": look()}); check(p["tune"] and p["priors"][0] == 2000 and p["val"] == 0.2, "50000 positions: strong priors")


def t_sets():
    """no game and no position is in the training and in the test set; turned labels; the same again"""
    P = positions(3000, 6); rng = random.Random(3); L = [f"{f} [{y:.4f}] game={i // 7:016x}\n" for i, (f, y) in enumerate(P)]; M = [l.replace("game=", "game=f") for l in rng.sample(L, 900)]
    a, b = put("sets/a.pos", "".join(L)), put("sets/b.pos", "".join(M)); d = os.path.join(W, "sets"); row = dict(games_file=False, ids=True, keep_games=1.0, keep_pos=1.0)
    spec = {"out": d + "/sel", "seed": 1, "test": 0.1, "sources": [dict(row, id="a", path=a, flip=False), dict(row, id="b", path=b, flip=True, ids=False)]}; res = []
    for k in range(2):
        p = put("sets/s.json", json.dumps(spec)); rc, out = run("tuner/at_ingest.py", "split", p); check(rc == 0, "split", out)
        p = put("sets/c.json", json.dumps({"out": d + "/set", "sources": [{"id": x, "resolved": x == "b", "train": f"{d}/sel/{x}.train.epd", "test": f"{d}/sel/{x}.test.epd"} for x in "ab"]})); rc, out = run("tuner/at_ingest.py", "clean", p); check(rc == 0, "clean", out)
        res.append({x: open(f"{d}/set/{x}", encoding="utf-8").read().splitlines() for x in ("a.train.epd", "b.train.epd", "test.epd")})
    r = res[0]; fen = lambda L: {l.split(" [")[0] for l in L}; g = lambda L: {l.split("game=")[1] for l in L}
    check(r == res[1], "the same sets again"); check(not fen(r["a.train.epd"] + r["b.train.epd"]) & fen(r["test.epd"]), "no position in both"); check(not g(r["a.train.epd"]) & g([l for l in r["test.epd"] if "game=f" not in l]), "no game in both")
    check(0.06 < len([l for l in r["test.epd"] if "game=f" not in l]) / 3000 < 0.14, "a tenth is the test set"); Y = dict(P)
    check(all(abs(float(l.split("[")[1].split("]")[0]) - (Y[l.split(" [")[0]] if l.split()[1] == "w" else 1 - Y[l.split(" [")[0]])) < 1e-9 for l in r["b.train.epd"]), "the labels of Black are turned")


def pairs(p):
    try: return sum(autotune.read_json(p)["P"])
    except OSError: return 0                                                    # Windows: just being replaced


def t_state():
    """match.py --state: killed and started again = one run; another match is refused"""
    cmd = ["tests/match.py", EXE, EXE, "--nodes", "300", "--nosprt", "--games", "60", "--seed", "11", "--workers", "2"]; final = lambda o: [l for l in o.splitlines() if l.startswith("FINAL")]
    g = os.path.join(W, "single.jsonl"); one = [*cmd[:5], "--single", "--save-games", g, "--state", g + ".state", "--games", "12", "--seed", "3", "--workers", "2"]; rc, out = run(*one); m = sum(1 for _ in open(g)); rc2, out2 = run(*one)
    check(rc == rc2 == 0 and m == 12 == sum(1 for _ in open(g)) and "12 games already played" in out2 and final(out) == final(out2), "match.py --single --state: goes on", out2)
    a = os.path.join(W, "ma.json"); b = os.path.join(W, "mb.json"); rc, out = run(*cmd, "--state", a); want = final(out); n = 0
    while n < 30:
        n += 1; k = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if autotune.WIN else {"start_new_session": True}
        p = subprocess.Popen([sys.executable, *cmd, "--state", b], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **k); job = autotune.Job(int(p._handle)) if autotune.WIN else None; t = time.time()
        while p.poll() is None and not (n < 4 and os.path.exists(b) and time.time() - t > 1.0 and pairs(b) >= 4 * n): time.sleep(0.01)
        if p.poll() is None: autotune.kill_tree(p.pid, job); p.wait(); continue
        out = p.stdout.read().decode(); break
    check(rc == 0 and want and final(out) == want and n > 1, f"match.py --state: killed {n - 1} times, the same result", (want, out[-300:]))
    rc, out = run(*cmd[:-3], "12", "--workers", "2", "--state", b); check(rc != 0 and "another match" in out, "match.py --state: another match is refused", out)


def t_resolve():
    """resolve.py --epd keeps label and game, and goes on; autotune.py sees the searches in which the engine failed"""
    w = open(os.path.join(HERE, "resolve.py"), encoding="utf-8").read(); f = autotune.search_failures
    check(f("done: 9 lines\nWARNING: the engine failed twice on 7 lines: they are left out\n") == 7 and f("WARNING: the engine failed twice on 5 games: x\n..\nWARNING: the engine failed twice on 2 games: x\n") == 2 and f("done: 9 lines") == 0, "failed searches are counted")
    check('f"WARNING: the engine failed twice on {fail} {what}' in w, "resolve.py prints the line that autotune.py looks for")
    P = positions(60, 8); p = put("res/in.epd", "".join(f"{f} [{0.25 if i % 2 else 1.0}] game=g{i}\n" for i, (f, _) in enumerate(P))); o = os.path.join(W, "res", "out.epd")
    cmd = ["tuner/resolve.py", "--epd", p, "--engine", EXE, "--out", o, "--depth", "4", "--workers", "2"]; rc, out = run(*cmd); L = open(o, encoding="utf-8").read().splitlines() if rc == 0 else []
    check(rc == 0 and len(L) > 30 and all(float(l.split("[")[1].split("]")[0]) == (0.25 if int(l.split("game=g")[1]) % 2 else 1.0) for l in L), "resolve.py --epd: label and game stay", out[-300:]); m = len(L)
    rc, out = run(*cmd); check(rc == 0 and "60 lines already done" in out and len(open(o, encoding="utf-8").read().splitlines()) == m, "resolve.py --epd: goes on", out)
    b = [chess.Board(" ".join(l.split()[:6])) for l in L]; check(all(not x.is_check() and x.is_valid() for x in b), "resolve.py --epd: legal ends, none in check")


def t_verdict():
    """which results of the games lead to which verdict (the games are made up)"""
    H1, H0, NO = [0, 200, 1000, 500, 5], [5, 500, 1000, 200, 0], [2, 20, 50, 20, 2]; G, Z, B = [1, 20, 60, 30, 2], [2, 25, 60, 25, 2], [30, 60, 40, 5, 0]                # SPRT up, down, open; screen good, even, bad
    class R: pass
    def game(screens, sprts, stop="", profile="standard"):
        r = R(); r.a = R(); r.a.seed = 1; r.a.screen = 100; r.a.profile = profile; r.a.sprt_args = ["--tc", "1+0"]; r.say = lambda s: None; C = {n: {"state": ""} for n in screens}; D = {"cands": C, "verdict": "UNVERIFIED"}; seeds = []
        def play(r, n, folder, seed, args): seeds.append((n, folder, seed)); m = autotune.elo(list(sprts[n] if folder == "sprt" else screens[n])); return dict(m, paused=True) if stop == folder else m
        old, autotune.play, out = autotune.play, play, sys.stdout; sys.stdout = io.StringIO(); paused = False
        try: autotune.contest(r, D, list(screens))
        except autotune.Paused: paused = True
        finally: autotune.play = old; sys.stdout = out
        return D["verdict"], D.get("pick"), paused, seeds, D
    v = game({"a": Z, "b": G, "c": B}, {"a": NO, "b": H1}); check(v[:3] == ("ACCEPTED", "b", False) and "out" in v[4]["cands"]["c"]["state"] and v[4]["sprts"] == 1, "the best at fixed nodes passes", v[:4])
    check(len({s for n, f, s in v[3] if f == "screen1"}) == 1 and len({(f, s) for n, f, s in v[3]}) == len({s for n, f, s in v[3]}) == 3, "one seed for the first games of all, new ones for later games", v[3])
    v = game({"a": Z, "b": G}, {"a": H1, "b": H0}); check(v[:2] == ("ACCEPTED", "a") and v[4]["sprts"] == 2, "the second one passes", v[:3]); v = game({"a": Z, "b": G}, {"a": H0, "b": H0}); check(v[:2] == ("REJECTED", "b"), "both fail", v[:3])
    v = game({"a": Z, "b": G}, {"a": NO, "b": H0}); check(v[:2] == ("INCONCLUSIVE", "a"), "one fails, one stays open", v[:3]); v = game({"a": B, "b": B}, {}); check(v[0] == "REJECTED" and not [x for x in v[3] if x[1] == "sprt"], "all lose at fixed nodes: no SPRT", v[:3])
    v = game({"a": Z}, {"a": H1}, stop="sprt"); check(v[:3] == ("INCONCLUSIVE", "a", True), "stopped in the SPRT", v[:3]); v = game({"a": G}, {"a": H1}, stop="screen1"); check(v[2] and v[0] == "UNVERIFIED", "stopped at fixed nodes", v[:3])
    v = game({"a": G, "b": Z}, {}, profile="quick"); check(v[:3] == ("UNVERIFIED", "a", False), "--profile quick: no SPRT", v[:3])


def small_data():
    d = os.path.join(W, "smoke in \u015f"); os.makedirs(d, exist_ok=True); n = 24000                                    # a blank and a letter outside ASCII in the path
    if not os.path.exists(os.path.join(d, "set.zip")):
        with zipfile.ZipFile(os.path.join(d, "set.zip"), "w", zipfile.ZIP_DEFLATED) as z: z.writestr("a/quiet.epd", "".join(lines_of("tables_test.epd.gz", n))); z.writestr("a/README.txt", "positions\n")
    g = os.path.join(W, "own.jsonl")
    if not os.path.exists(os.path.join(d, "own.jsonl")): rc, out = run("tests/match.py", EXE, EXE, "--nodes", 300, "--nosprt", "--games", 60, "--seed", 5, "--workers", 2, "--save-games", g); check(rc == 0, "games for the data", out[-300:]); shutil.copy(g, os.path.join(d, "own.jsonl"))
    return d


SMALL = ["--depth", 4, "--per-game", 4, "--candidates", 2, "--screen", 20, "--sprt-args", "--nodes 300 --games 20 --elo0 0 --elo1 4 --min-pairs 5", "--every", 5, "--workers", 2]


def result(o):
    M = autotune.read_json(os.path.join(o, "out", "manifest.json")); p = open(os.path.join(o, "out", "eval.patch"), "rb").read(); p = b"\n".join(l for l in p.splitlines() if b"(tuned by" not in l)
    return M["verdict"], M["candidate"], {k: v["screen"] and v["screen"]["P"] for k, v in M["candidates"].items()}, {k: v for k, v in M["files"].items() if k.startswith("zeval")}, p


def t_smoke():
    d = small_data(); before = autotune.git("status", "--porcelain"); R = os.path.join(W, "runs"); t = time.time()
    rc, out = run("tuner/autotune.py", d, "--runs-dir", R, *SMALL); check(rc == 0, f"a whole run ({time.time() - t:.0f} s)", out[-1500:])
    if rc: return
    i = [x for x in os.listdir(R) if len(x) == 8][0]; o = os.path.join(R, i); M = autotune.read_json(os.path.join(o, "out", "manifest.json")); F = os.listdir(os.path.join(o, "out")); rep = open(os.path.join(o, "out", "report.md"), encoding="utf-8").read()
    check(M["verdict"] in ("ACCEPTED", "REJECTED", "INCONCLUSIVE") and M["candidate"] in M["candidates"], "verdict " + M["verdict"], M); check(len([x for x in F if x.startswith("zeval_")]) == 2 and {"eval.patch", "params.json", "SHA256SUMS.txt", "report.md"} <= set(F), "the files", F)
    check("not used  set.zip/a/README.txt" in rep and "own.jsonl: match.py games" in rep, "the report names every file"); check(before == autotune.git("status", "--porcelain"), "the checkout is as it was")
    if shutil.which("git"):
        c = os.path.join(W, "apply"); shutil.rmtree(c, ignore_errors=True); os.makedirs(os.path.join(c, "src")); shutil.copy(os.path.join(o, "base", "src", "eval.asm"), os.path.join(c, "src")); norm = lambda x: open(x, "rb").read().replace(b"\r\n", b"\n")
        p = subprocess.run(["git", "apply", "--whitespace=nowarn", os.path.join(o, "out", "eval.patch")], cwd=c, env=dict(os.environ, GIT_CEILING_DIRECTORIES=W), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        check(p.returncode == 0 and norm(os.path.join(c, "src", "eval.asm")) == norm(os.path.join(o, "cand", M["candidate"], "src", "eval.asm")), "eval.patch gives the evaluation of the candidate", p.stdout)
    x = result(o); t = time.time(); rc, out = run("tuner/autotune.py", d, "--runs-dir", R, *SMALL); check(rc == 0 and result(o) == x and "goes on" in out, f"the same command again ({time.time() - t:.0f} s): the same result", out[-500:])
    rc, out = run("tuner/autotune.py", "status", i, "--runs-dir", R); check(rc == 0 and M["verdict"] in out, "status", out); return x


def left(what):
    if autotune.WIN: return []
    out = []
    for q in glob.glob("/proc/[0-9]*/cmdline"):
        try: s = open(q, "rb").read()
        except OSError: continue
        if what.encode() in s and os.path.basename(s.split(b"\0")[0]).startswith((b"python", b"zeval")): out.append(s)
    return out


def t_kill(want):
    """the run is killed at any moment, also between two steps; it ends as the run that was not"""
    d = small_data(); R = os.path.join(W, "killed"); rng = random.Random(4); n = 0; wait = 6.0
    while True:
        n += 1; p = subprocess.Popen([sys.executable, *map(str, ["tuner/autotune.py", d, "--runs-dir", R, *SMALL])], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try: out, _ = p.communicate(timeout=rng.uniform(3, wait)); break
        except subprocess.TimeoutExpired: p.kill() if n % 2 or autotune.WIN else p.terminate(); p.communicate(); wait = min(wait * 1.3, 80)
    o = os.path.join(R, [x for x in os.listdir(R) if len(x) == 8][0]); check(p.returncode == 0, f"killed {n - 1} times, then done", out[-800:].decode("utf-8", "replace"))
    if p.returncode == 0: g = result(o); check(g == want, "the same result as without a kill", [a == b for a, b in zip(g, want)])
    time.sleep(1); check(not left(R), "no process is left", left(R)[:3])


def main():
    global W
    for s in (sys.stdout, sys.stderr): s.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("--smoke", action="store_true"); ap.add_argument("--full", action="store_true"); ap.add_argument("--only", default=""); ap.add_argument("--keep", default="")
    a = ap.parse_args(); W = os.path.abspath(a.keep) if a.keep else tempfile.mkdtemp(prefix="zeval_at_"); os.makedirs(W, exist_ok=True); t0 = time.time()
    if not os.path.exists(EXE) or os.path.getmtime(EXE) < max(os.path.getmtime(p) for p in glob.glob(os.path.join(ROOT, "src", "*"))): print("building the engine", flush=True); at_build.build(ROOT, os.path.join(ROOT, "dist"))
    T = [("formats", t_formats), ("games", t_games), ("refuse", t_refuse), ("archives", t_archives), ("side", t_side), ("plan", t_plan), ("verdict", t_verdict), ("sets", t_sets), ("state", t_state), ("resolve", t_resolve)]; only = set(filter(None, a.only.split(",")))
    for n, f in T:
        if not only or n in only: f()
    if a.smoke or a.full:
        x = t_smoke()
        if a.full and x: t_kill(x)
    if not a.keep: shutil.rmtree(W, ignore_errors=True)
    print(f"at_tests: {'all passed' if not bad else f'{bad} FAILED'}  [{time.time() - t0:.0f} s]"); return 1 if bad else 0


if __name__ == "__main__": sys.exit(main())
