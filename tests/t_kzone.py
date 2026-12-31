#!/usr/bin/env python3
"""King-zone piece values (EV_KZONE): is the sum domove keeps in mgsc / egsc right after every move?

Linux only (nasm, ld, tests/build1.sh).  Builds in a temp dir:
  kz     -DEV_KZONE=1                                     pvmt  -DEV_KZONE=1 -DPAIRVERIFY -DUNITTEST with 3 units
  pv     -DEV_KZONE=1 -DPAIRVERIFY                        np    -DEV_KZONE=1 -DEV_PAIRS=0
  1. coverage   the roots reach every capture class, castling of both sides and wings, en passant and promotions of both colours, and the
                king walk (each king on each square, other pieces on the board) every change of zone and wing one king move can make
  2. model      tuner/check_eval.py: 0 mismatches against the definition in tuner/model.py (kz and np)
  3. symmetry   tests/t_mirror.py: 0 asymmetric positions
  4. perft      with verify, kz and np, roots and king walk: every node == recompute_all, the counts are those of a build without the table
  5. checker    pv searches every root to --depth (pair_verify after every make and unmake: exit code 22 on a difference) and prints what kz
                prints; every unit of pvmt searches a part of the roots
  6. self-test  nine faults put into a copy of domove, kz_rezone and init_kzone must each be caught by the model or the checker (not with
                --no-selftest)

usage:  python3 tests/t_kzone.py [--depth 8] [--no-selftest]
Exit code 0 = passed, 1 = a check failed, 2 = not run (a build failed, or nasm / ld / python-chess is missing)."""
import argparse, os, re, shutil, subprocess, sys, tempfile
if not (shutil.which("nasm") and shutil.which("ld")):
    print("SKIP t_kzone: nasm / ld not found"); sys.exit(2)
try:
    import chess
except ImportError as e:
    print(f"ERROR t_kzone: {e} (needs python-chess)"); sys.exit(2)
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
SOURCES = ["p1_data.asm", "eval.asm", "p2_core.asm", "p2b_bb_data.inc", "p2b_bb.asm", "p3_cmd.asm", "p4_search.asm", "p5_main.asm",
           "p6_win.asm", "p7_units.asm", "p8_tb.asm", "p9_numa.asm"]
ROOTS = ["rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
         "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
         "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R b KQkq - 0 1",
         "r3k2r/8/8/3pP3/3Pp3/8/8/R3K2R w KQkq d6 0 1", "r3k2r/8/8/8/3Pp3/8/8/R3K2R b KQkq d3 0 1",
         "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", "n1n5/PPPk4/8/8/8/8/4Kppp/5N1N b - - 0 1", "n1n5/PPPk4/8/8/8/8/4Kppp/5N1N w - - 0 1",
         "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
         "8/8/3k4/2r5/4K3/2R5/3P4/8 w - - 0 1", "8/pp3k2/2p5/3p4/3P1K2/2P5/PP6/8 b - - 0 1", "2kr3r/ppp2ppp/8/8/8/8/PPP2PPP/2KR3R w - - 0 1",
         "8/8/8/1k1b4/8/4N1K1/8/8 w - - 0 1", "4k3/8/8/8/8/8/1p6/R3K3 b Q - 0 1", "4k2r/6P1/8/8/8/8/8/4K3 w k - 0 1",
         "8/2q1r2k/r1q1r1q1/1P1N1B2/8/q7/1Q4P1/R5K1 w - - 0 1", "r5k1/1q4p1/Q7/8/1p1n1b2/R1Q1R1Q1/2Q1R2K/8 b - - 0 1"]
# name, file, old text, new text (the old text occurs once)
FAULTS = [("the castled rook is left out", "p2_core.asm", "    cmp eax, 2\n    je .kzr\n", "    cmp eax, 99\n    je .kzr\n"),
          ("en passant takes the wrong square", "p2_core.asm", "    xor ecx, 16\n.kzcp:", "    nop\n.kzcp:"),
          ("a captured piece stays", "p2_core.asm", "    test ecx, ecx\n    jz .kznc\n", "    jmp .kznc\n"),
          ("no pass over the board when a king changes its zone", "p2_core.asm", "    call kz_rezone\n", "    nop\n"),
          ("the black king's pass has the wrong sign", "p2_core.asm", "    xor r9d, r12d                   ; Black: the sign changes\n    sub r9d, r12d\n", "    nop\n"),
          ("a promoted piece counts as a pawn", "p2_core.asm", "    movzx ecx, byte [board+rbp]\n    shl ecx, 7\n", "    mov ecx, edi\n    shl ecx, 7\n"),
          ("the black king's old square is not used", "p2_core.asm", "    cmp esi, 14\n    cmove ecx, ebx\n", "    cmp esi, 14\n"),
          ("file c shares the zones of file d", "eval.asm", "    lea ecx, [rcx+8]                ; file c: 8\n", "    lea ecx, [rcx+4]\n"),
          ("the mirrored wing is not mirrored", "eval.asm", "    sub eax, 12\n    xor ecx, 7\n", "    sub eax, 12\n    nop\n")]

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + msg, flush=True)


def zone(sq, white):
    f, r = sq & 7, sq >> 3
    if not white: r = 7 - r
    m = f > 3
    if m: f = 7 - f
    return (0 if f < 2 else 8 if f == 2 else 4) + (r if r < 2 else 2 if r < 4 else 3), m


def walk_roots():
    """each king on each square, the other king and three more pieces away from it"""
    out = []
    for white in (True, False):
        for q in range(64):
            b = chess.Board(None)
            b.set_piece_at(q, chess.Piece(chess.KING, white))
            far = [s for s in range(64) if chess.square_distance(s, q) > 3]
            b.set_piece_at(far[(q * 7) % len(far)], chess.Piece(chess.KING, not white))
            for t, c, k in ((chess.PAWN, True, 11), (chess.PAWN, False, 23), (chess.KNIGHT, white, 37)):
                free = [s for s in range(8, 56) if b.piece_at(s) is None and chess.square_distance(s, q) > 2]
                b.set_piece_at(free[(q * 5 + k) % len(free)], chess.Piece(t, c))
            b.turn = white
            if not b.is_valid(): b.turn = not white
            if b.is_valid(): out.append(b.fen())
    return out


def coverage(roots, walk):
    """-> the move classes that no line of two plies from the roots has, and the zone changes that no line from the king walk has"""
    seen = set(); zones = set()

    def go(b, d):
        for m in list(b.legal_moves):
            c = "w" if b.turn else "b"; t = b.piece_type_at(m.from_square)
            if b.is_castling(m): seen.add("castle-" + c + ("K" if chess.square_file(m.to_square) == 6 else "Q"))
            elif b.is_en_passant(m): seen.add("ep-" + c)
            elif m.promotion: seen.add(("promox-" if b.is_capture(m) else "promo-") + c)
            elif b.is_capture(m): seen.add(c + chess.piece_symbol(t) + "x" + chess.piece_symbol(b.piece_type_at(m.to_square)))
            if t == chess.KING: zones.add((c, zone(m.from_square, b.turn), zone(m.to_square, b.turn)))
            if d > 1:
                b.push(m); go(b, d - 1); b.pop()

    for f in walk: go(chess.Board(f), 2)
    seen.clear()
    for f in roots: go(chess.Board(f), 2)
    want = {f"{k}-{c}" for k in ("ep", "promo", "promox") for c in "wb"} | {f"castle-{c}{s}" for c in "wb" for s in "KQ"} \
        | {f"{c}{a}x{v}" for c in "wb" for a in "pnbrqk" for v in "pnbrq"}
    every = {("wb"[not c], zone(q, c), zone(p, c)) for q in range(64) for p in chess.SquareSet(chess.BB_KING_ATTACKS[q]) for c in (True, False)}
    return sorted(want - seen), len(want), sorted(every - zones), len(every)


def build(tmp, name, flags, root=ROOT):
    out = os.path.join(tmp, name)
    r = subprocess.run(["sh", os.path.join(HERE, "build1.sh"), out] + flags, capture_output=True, text=True, env=dict(os.environ, R=root))
    if r.returncode or not os.path.isfile(out):
        print(f"ERROR: build {name}: {r.stdout[-500:]}{r.stderr[-1500:]}", file=sys.stderr); sys.exit(2)
    return out


def buildn(tmp, name, flags, n):
    asm = os.path.join(tmp, "all.asm"); objs = []
    with open(asm, "wb") as o:
        for p in SOURCES:
            with open(os.path.join(ROOT, "src", p), "rb") as f: o.write(f.read())
    for k in range(n):
        objs.append(os.path.join(tmp, f"{name}{k}.o"))
        r = subprocess.run(["nasm", "-f", "elf64", f"-DUNIT={k}", f"-DNUNITS={n}"] + flags + [asm, "-o", objs[-1]], capture_output=True, text=True)
        if r.returncode: print("ERROR: nasm: " + r.stderr[-1500:], file=sys.stderr); sys.exit(2)
    out = os.path.join(tmp, name)
    r = subprocess.run(["ld"] + objs + ["-o", out], capture_output=True, text=True)
    if r.returncode: print("ERROR: ld: " + r.stderr[-1500:], file=sys.stderr); sys.exit(2)
    return out


def run(eng, cmds):
    try:
        r = subprocess.run([eng], input="uci\n" + cmds + "quit\n", capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return "timeout", []
    return r.returncode, [re.sub(r" (time|nps|hashfull) \d+", "", l) for l in r.stdout.splitlines()]


def searches(roots, depth):
    return "".join(f"ucinewgame\nposition fen {f}\ngo depth {depth}\n" for f in roots)


def tree(lines):
    return [l for l in lines if l.startswith(("info depth", "bestmove"))]


def model_ok(eng, asm):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tuner", "check_eval.py"), "--engine", eng, "--asm", asm, "--n", "1000"], capture_output=True, text=True)
    line = [l for l in r.stdout.splitlines() if "mismatches" in l]
    return r.returncode == 0 and "EV_KZONE=1" in r.stdout, (line[-1].split("(")[0].strip() if line else r.stderr[-300:])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--depth", type=int, default=8); ap.add_argument("--no-selftest", action="store_true")
    a = ap.parse_args(); depth = a.depth; selftest = not a.no_selftest
    tmp = tempfile.mkdtemp(prefix="t_kzone_")
    try:
        walk = walk_roots()
        miss, n, zmiss, nz = coverage(ROOTS, walk)
        bad_roots = [f for f in ROOTS + walk if not chess.Board(f).is_valid()]
        check(not bad_roots, f"roots: {len(ROOTS) + len(walk)} legal positions" + (f"; not legal: {bad_roots[:3]}" if bad_roots else ""))
        check(not miss, f"coverage: {n - len(miss)} of {n} move classes" + (f"; missing: {' '.join(miss)}" if miss else ""))
        check(not zmiss, f"coverage: {nz - len(zmiss)} of {nz} zone changes of a king, {len(walk)} positions" + (f"; missing: {zmiss[:5]}" if zmiss else ""))
        on = ["-DEV_KZONE=1"]
        kz, pv, np_ = build(tmp, "kz", on), build(tmp, "pv", on + ["-DPAIRVERIFY"]), build(tmp, "np", on + ["-DEV_PAIRS=0"])
        off = build(tmp, "off", ["-DEV_KZONE=0"])
        pvmt = buildn(tmp, "pvmt", on + ["-DPAIRVERIFY", "-DUNITTEST"], 3)
        asm = os.path.join(ROOT, "src", "eval.asm")
        for n, e in (("EV_PAIRS 1", kz), ("EV_PAIRS 0", np_)):
            ok, t = model_ok(e, asm); check(ok, f"model, {n}: {t}")
        r = subprocess.run([sys.executable, os.path.join(HERE, "t_mirror.py"), "--engine", kz], capture_output=True, text=True)
        check(r.returncode == 0, "symmetry: " + (r.stdout.splitlines() or [r.stderr[-300:]])[-1])
        cmd = "verify\n" + "".join(f"position fen {f}\nperft 3\n" for f in ROOTS + walk)
        nodes = lambda x: [l for l in x[1] if l.startswith("Nodes searched")]
        b = run(off, cmd)
        for n, e in (("EV_PAIRS 1", kz), ("EV_PAIRS 0", np_)):
            a = run(e, cmd)
            check(a[0] == b[0] == 0 and nodes(a) == nodes(b) and len(nodes(a)) == len(ROOTS) + len(walk),
                  f"perft 3 with verify, {n}: {len(nodes(a))} positions, exit code {a[0]}, the counts of the build without the table")
        a, b = run(kz, searches(ROOTS, depth)), run(pv, searches(ROOTS, depth))
        check(a[0] == b[0] == 0 and tree(a[1]) == tree(b[1]) and sum(l.startswith("bestmove") for l in b[1]) == len(ROOTS),
              f"checker: {len(ROOTS)} roots to depth {depth}, exit code {b[0]}, the tree of the plain build")
        rc = [run(pvmt, f"setoption name Unit value {k}\n" + searches(ROOTS[:8], depth - 1))[0] for k in range(3)]
        check(rc == [0, 0, 0], f"checker in every unit: exit codes {rc}")
        if selftest:
            for i, (name, f, old, new) in enumerate(FAULTS):
                root = os.path.join(tmp, f"src{i}")
                shutil.copytree(os.path.join(ROOT, "src"), os.path.join(root, "src"))
                p = os.path.join(root, "src", f)
                with open(p, encoding="utf-8", errors="surrogateescape") as h: s = h.read()
                if s.count(old) != 1: check(False, f"self-test ({name}): the text to change occurs {s.count(old)} times"); continue
                with open(p, "w", encoding="utf-8", errors="surrogateescape") as h: h.write(s.replace(old, new))
                e = build(tmp, f"bad{i}", on + ["-DPAIRVERIFY"], root)
                rc = run(e, searches(ROOTS, depth - 1))[0]
                m = rc == 0 and not model_ok(e, asm)[0]
                check(rc == 22 or m, f"self-test ({name}): " + ("exit code 22" if rc == 22 else "the model differs" if m else f"not caught, exit code {rc}"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("t_kzone: " + ("PASS" if not bad else f"{bad} FAILED"))
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
