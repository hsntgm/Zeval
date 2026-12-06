#!/usr/bin/env python3
"""Syzygy tablebase support (build -DSYZYGY=1, src/p8_tb.asm): checks against the files on disk.

Part 1 (the table files):
  options   "uci" lists SyzygyPath, SyzygyProbeDepth, Syzygy50MoveRule, SyzygyProbeLimit once each; the values are clamped
            (ProbeDepth 1 .. 100, ProbeLimit 0 .. 5, 50MoveRule true / false; a value that is not a number or true / false
            leaves the option unchanged) and shown by the console command "tbinfo"
  scan      SyzygyPath = the table directory: every .rtbw file is found (names and sizes as on disk), the .rtbz files of the classes
            with a WDL file are counted, the most men are right, "info string Syzygy: <n> tables (<z> with DTZ), up to <m> men"
  paths     empty value, "<empty>", a missing directory: no table; several directories with empty entries; the first directory that
            holds a valid file wins; directory names with blanks and non-ASCII letters
  invalid   a file whose size is not 16 mod 64, a file shorter than 80 bytes and a file with a wrong magic number are reported
            ("info string Syzygy: invalid file <path>") and skipped (the next directory is tried); a DTZ file without its WDL file
            is not counted
  remap     setting the option 100 times does not leak mappings (Linux: /proc/<pid>/maps)
  index     (Linux, engine with symbols) tb_idx and tb_ms in the engine's memory (/proc/<pid>/mem) map every class and its colour
            swap to the right table
The test directories are made of hard links (copies where links are not possible) under a temporary directory.

usage: python3 tests/t_syzygy.py --tb DIR [--engine ./zeval] [--keep]
  --tb DIR   directory with the Syzygy files of 3 .. 5 men (.rtbw; .rtbz optional), e.g. 145 WDL files
Exit code 0 = all passed, 1 = a check failed, 2 = engine error / not a SYZYGY build."""
import argparse, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _eng import ENGINE, resolve

SEP = ";" if os.name == "nt" else ":"
MAGIC_W = bytes([0x71, 0xE8, 0x23, 0x5D])
MAGIC_Z = bytes([0xD7, 0x66, 0x0C, 0xA5])
FAILS = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


def run(engine, cmds, timeout=300):
    """run the engine with these console lines (then quit); returns its output lines"""
    p = subprocess.run(engine, input=("\n".join(cmds + ["quit"]) + "\n").encode("utf-8"), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=timeout)
    return p.stdout.decode("utf-8", "replace").splitlines()


def tbinfo(lines):
    """the last tbinfo block of the output: (head numbers, {name: (wdl bytes, dtz bytes)})"""
    head, tabs = None, {}
    for ln in lines:
        if ln.startswith("tbinfo "):
            head, tabs = [int(x) for x in ln.split()[1:]], {}
        elif ln.startswith("tb ") and head is not None:
            _, n, w, z = ln.split()
            tabs[n] = (int(w), int(z))
    return head, tabs


def setpath(value):
    return f"setoption name SyzygyPath value {value}" if value is not None else "setoption name SyzygyPath"


def place(src, dst):
    """hard link src to dst (a copy where links are not possible)"""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def disk_tables(d):
    w = {f[:-5]: os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".rtbw")}
    z = {f[:-5]: os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".rtbz")}
    return w, z


def men(name):
    return len(name.replace("v", ""))


def code(side):
    """side code of the engine: P + 4N + 16B + 64R + 256Q (the king left out)"""
    return sum(side.count(c) << s for c, s in (("P", 0), ("N", 2), ("B", 4), ("R", 6), ("Q", 8)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tb", required=True)
    ap.add_argument("--engine", default="")
    ap.add_argument("--keep", action="store_true", help="keep the temporary directories")
    a = ap.parse_args()
    eng = resolve(a.engine) if a.engine else ENGINE
    tbdir = os.path.abspath(a.tb)
    W, Z = disk_tables(tbdir)
    if not W:
        sys.exit(f"no .rtbw files in {tbdir}")

    # ---- options
    out = run(eng, ["uci"])
    if not any("SyzygyPath" in ln for ln in out):
        print("ERROR: the engine has no SyzygyPath option (build it with NASMFLAGS=-DSYZYGY=1)", file=sys.stderr)
        sys.exit(2)
    for o in ("SyzygyPath", "SyzygyProbeDepth", "Syzygy50MoveRule", "SyzygyProbeLimit"):
        check(sum(ln.startswith(f"option name {o} ") for ln in out) == 1, f"options: {o} listed once")
    head, _ = tbinfo(run(eng, ["tbinfo"]))
    check(head == [0, 0, 0, 1, 1, 5], f"options: defaults (tbinfo {head})")
    seq = [("SyzygyProbeDepth", "0", 3, 1), ("SyzygyProbeDepth", "37", 3, 37), ("SyzygyProbeDepth", "500", 3, 100),
           ("SyzygyProbeDepth", "x", 3, 100), ("Syzygy50MoveRule", "false", 4, 0), ("Syzygy50MoveRule", "TRUE", 4, 1),
           ("Syzygy50MoveRule", "nope", 4, 1), ("SyzygyProbeLimit", "0", 5, 0), ("SyzygyProbeLimit", "9", 5, 5),
           ("SyzygyProbeLimit", "4", 5, 4)]
    cmds = []
    for name, val, _, _ in seq:
        cmds += [f"setoption name {name} value {val}", "tbinfo"]
    heads = [[int(x) for x in ln.split()[1:]] for ln in run(eng, cmds) if ln.startswith("tbinfo ")]
    for (name, val, i, want), h in zip(seq, heads):
        check(h[i] == want, f"options: {name} = {val} -> {want} (got {h[i]})")

    # ---- scan of the table directory
    out = run(eng, [setpath(tbdir), "tbinfo"])
    head, tabs = tbinfo(out)
    zn = sum(1 for n in Z if n in W)
    check(set(tabs) == set(W), f"scan: the {len(W)} WDL files found (engine: {len(tabs)})")
    check(all(tabs[n][0] == W[n] for n in tabs if n in W), "scan: WDL sizes as on disk")
    check(all(tabs[n][1] == Z.get(n, 0) for n in tabs), "scan: DTZ sizes as on disk")
    check(head[:3] == [len(W), zn, max(men(n) for n in W)], f"scan: tbinfo {head[:3]}")
    msg = f"info string Syzygy: {len(W)} tables ({zn} with DTZ), up to {max(men(n) for n in W)} men"
    check(msg in out, "scan: summary line")

    tmp = tempfile.mkdtemp(prefix="t_syzygy_")
    try:
        # ---- path forms
        for val, what in ((None, "no value"), ("", "empty value"), ("<empty>", "<empty>")):
            out = run(eng, [setpath(tbdir), setpath(val), "tbinfo"])
            h, t = tbinfo(out)
            check(h[:3] == [0, 0, 0] and not t, f"paths: {what} = no tables")
        out = run(eng, [setpath(os.path.join(tmp, "missing")), "tbinfo"])
        check(tbinfo(out)[0][:3] == [0, 0, 0], "paths: a missing directory = no tables")
        check("info string Syzygy: 0 tables (0 with DTZ), up to 0 men" in out, "paths: summary of a missing directory")
        out = run(eng, [setpath(SEP + SEP + tbdir + SEP), "tbinfo"])
        check(tbinfo(out)[0][0] == len(W), "paths: empty entries are skipped")

        names = sorted(W)
        one, two = names[0], names[1]
        d1 = os.path.join(tmp, "first")                       # a valid file of another class under the name of `one`
        place(os.path.join(tbdir, two + ".rtbw"), os.path.join(d1, one + ".rtbw"))
        h, t = tbinfo(run(eng, [setpath(d1 + SEP + tbdir), "tbinfo"]))
        check(t.get(one, (0, 0))[0] == W[two] and h[0] == len(W), "paths: the first directory with a valid file wins")

        for dn in ("dir with blanks", "dìzin ÇALIŞIR"):
            d = os.path.join(tmp, dn)
            for n in names[:5]:
                place(os.path.join(tbdir, n + ".rtbw"), os.path.join(d, n + ".rtbw"))
            h, t = tbinfo(run(eng, [setpath(d), "tbinfo"]))
            check(set(t) == set(names[:5]), f"paths: directory name {dn!r}")

        # ---- invalid files
        d2 = os.path.join(tmp, "bad")
        os.makedirs(d2)
        data = open(os.path.join(tbdir, one + ".rtbw"), "rb").read()
        open(os.path.join(d2, one + ".rtbw"), "wb").write(data[:-1])          # size not 16 mod 64
        data2 = bytearray(open(os.path.join(tbdir, two + ".rtbw"), "rb").read())
        data2[0] ^= 0xFF
        open(os.path.join(d2, two + ".rtbw"), "wb").write(bytes(data2))       # wrong magic number
        three = names[2]
        open(os.path.join(d2, three + ".rtbw"), "wb").write(MAGIC_W + bytes(12))  # 16 bytes: too short
        out = run(eng, [setpath(d2 + SEP + tbdir), "tbinfo"])
        h, t = tbinfo(out)
        for n, why in ((one, "size not 16 mod 64"), (two, "wrong magic number"), (three, "too short")):
            p = os.path.join(d2, n + ".rtbw")
            check(f"info string Syzygy: invalid file {p}" in out, f"invalid: {why} reported")
            check(t.get(n, (0, 0))[0] == W[n], f"invalid: {why} skipped, the next directory used")
        check(h[0] == len(W), "invalid: all tables still found")

        d3 = os.path.join(tmp, "dtz")                          # DTZ files: only counted with their WDL file
        place(os.path.join(tbdir, one + ".rtbw"), os.path.join(d3, one + ".rtbw"))
        open(os.path.join(d3, one + ".rtbz"), "wb").write(MAGIC_Z + bytes(76))
        open(os.path.join(d3, two + ".rtbz"), "wb").write(MAGIC_Z + bytes(76))
        open(os.path.join(d3, three + ".rtbw"), "wb").write(MAGIC_Z + bytes(76))   # DTZ magic in a WDL file
        out = run(eng, [setpath(d3), "tbinfo"])
        h, t = tbinfo(out)
        check(t.get(one) == (W[one], 80) and h[:2] == [1, 1], "invalid: a DTZ file is counted with its WDL file only")
        check(f"info string Syzygy: invalid file {os.path.join(d3, three + '.rtbw')}" in out, "invalid: DTZ magic in a WDL file")

        # ---- remapping (Linux): no mapping is left behind
        if sys.platform.startswith("linux"):
            p = subprocess.Popen(eng, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

            def sync():
                p.stdin.write("isready\n"); p.stdin.flush()
                while p.stdout.readline().strip() != "readyok": pass

            def nmaps():
                return sum(1 for _ in open(f"/proc/{p.pid}/maps"))
            p.stdin.write("uci\n" + setpath(tbdir) + "\n"); sync()
            m0 = nmaps()
            for _ in range(100):
                p.stdin.write(setpath(tbdir) + "\n")
            sync()
            m1 = nmaps()
            p.stdin.write(setpath("") + "\n"); sync()
            m2 = nmaps()
            check(m1 == m0, f"remap: 100 settings keep the mappings ({m0} -> {m1})")
            check(m0 - m2 == len(W) + zn, f"remap: an empty path unmaps every file ({m0} -> {m2})")

            # ---- tb_idx / tb_ms in memory
            try:
                syms = subprocess.run(["nm", eng[0]], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
                adr = {m.group(2): int(m.group(1), 16) for m in re.finditer(r"^([0-9a-f]+) \w (tb_\w+)$", syms, re.M)}
                p.stdin.write(setpath(tbdir) + "\n"); sync()
                with open(f"/proc/{p.pid}/mem", "rb") as mem:
                    mem.seek(adr["tb_ms"]); ms = mem.read(1024)
                    mem.seek(adr["tb_idx"]); idx = mem.read(56 * 56 * 2)
                    mem.seek(adr["tb_ent"]); ent = mem.read(64 * 160)
                order = [c for c in range(1024) if sum((c >> s) & 3 for s in (0, 2, 4, 6, 8)) <= 3]
                check(all(ms[c] == (order.index(c) if c in order else 255) for c in range(1024)), "index: tb_ms")
                ok, nent = True, 0
                for i in range(160):
                    nm = ent[64 * i + 32: 64 * i + 48].split(b"\0")[0].decode()
                    if not nm: continue
                    nent += 1
                    s1, s2 = nm.split("v")
                    c1, c2 = code(s1[1:]), code(s2[1:])
                    v1 = int.from_bytes(idx[2 * (ms[c1] * 56 + ms[c2]): 2 * (ms[c1] * 56 + ms[c2]) + 2], "little")
                    v2 = int.from_bytes(idx[2 * (ms[c2] * 56 + ms[c1]): 2 * (ms[c2] * 56 + ms[c1]) + 2], "little")
                    ok &= v1 == i + 1 and v2 == (i + 1 if c1 == c2 else (i + 1) | 0x8000)
                    ok &= int.from_bytes(ent[64 * i + 48: 64 * i + 50], "little") == c1 and ent[64 * i + 52] == men(nm)
                used = sum(1 for k in range(56 * 56) if idx[2 * k] | idx[2 * k + 1])
                check(ok and nent == len(W), f"index: tb_idx of the {nent} classes and their colour swaps")
                check(used == sum(1 if n.split("v")[0] == n.split("v")[1] else 2 for n in W), f"index: no other tb_idx entry ({used})")
            except (KeyError, OSError) as e:
                print(f"SKIP index: {e}")
            p.stdin.write("quit\n"); p.stdin.flush(); p.wait(timeout=60)
    finally:
        if not a.keep:
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print("kept", tmp)
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
