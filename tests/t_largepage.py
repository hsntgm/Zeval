#!/usr/bin/env python3
"""Large pages of the Windows build (TT_HUGE, BSS_HUGE; lp_* in src/p6_win.asm): the transposition table and the static tables.

The static tables of a thread unit are moved to a large page block at run time: the distance is added to every address in the relocation
table that points into the .bss of the unit.

  1. The objects of units 0, 1 and 63 (needs nasm; any system): no address relative to rip points into .bss, no address made from a .bss
     label lies outside the .bss of its unit, none made from a .data or .text label outside its section, LP_BSSA / LP_BSSZ enclose all of .bss.
  2. Every branch, with zeval_lpmock.exe + lpmock.dll (tools/build_lpmock.sh; Windows or Wine; the scenarios are listed in tests/lpmock.asm).
     Each scenario changes Hash and Threads and must give: the right calls with the right arguments on an aligned stack, the privilege put
     back and the token closed every time, every block freed that is not used, no write access to .text without the right, the table and the
     number of moved units that belong to the scenario, the error code, and the same search.  The old tables are zero when they are given up
     and inaccessible afterwards.  When everything succeeds: the golden reference before and after the changes.
  3. The engine itself: the golden reference; without the right nothing is on large pages, with it Hash and static tables are (Windows:
     QueryWorkingSetEx counts the large pages).

usage: python3 tests/t_largepage.py [zeval.exe] [--mock DIR] [--n N] [--require-large]
       DIR = testbuild/ (a missing pair is built into a temporary folder when nasm, lld-link and llvm-dlltool are there), N = 12 positions
       --require-large: fail unless this account holds the right and everything is on large pages
exit code 0 = passed (a part that cannot run here says SKIP), 1 = failed, 2 = engine could not be run
"""
import argparse, atexit, json, os, re, shutil, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _eng import expect, finish, start

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIN = os.name == "nt"
MB = 1 << 20
LINE = re.compile(r'info string large pages: right "Lock pages in memory" (yes|no)(?: \(error (\d+)\))?, Hash (\d+) MB (yes|no)(?: \(error (\d+)\))?, static tables of units: (\d+)(?: \(error (\d+)\))?')

ap = argparse.ArgumentParser()
ap.add_argument("engine", nargs="?")
ap.add_argument("--mock")
ap.add_argument("--n", type=int, default=12)
ap.add_argument("--require-large", action="store_true")
args = ap.parse_args()

bad = 0
def check(ok, msg):
    global bad
    print(("PASS " if ok else "FAIL ") + msg, flush=True); bad += (not ok)

# ---------------------------------------------------------------- 1. the objects
PARTS = "p1_data.asm eval.asm p2_core.asm p2b_bb_data.inc p2b_bb.asm p3_cmd.asm p4_search.asm p5_main.asm p6_win.asm p7_units.asm p8_tb.asm p9_numa.asm".split()
def coff(path):
    """-> (bytes, sections [(name, size, data, relocs, count)], symbols [(name, value, section)])"""
    d = open(path, "rb").read(); nsec, _, symp, nsym, opt = struct.unpack_from("<HIIIH", d, 2); S = []; Y = []; st = symp + 18 * nsym
    for i in range(nsec):
        o = 20 + opt + 40 * i; size, data, rel, _, n, _, ch = struct.unpack_from("<IIIIHHI", d, o + 16)
        if ch & 0x01000000: n = struct.unpack_from("<I", d, rel)[0] - 1; rel += 10
        S.append((d[o:o + 8].rstrip(b"\0").decode(), size, data, rel, n))
    i = 0
    while i < nsym:
        o = symp + 18 * i; r = d[o:o + 8]
        name = d[st + struct.unpack_from("<I", r, 4)[0]:].split(b"\0", 1)[0] if r[:4] == b"\0" * 4 else r.rstrip(b"\0")
        v, sec, _, _, aux = struct.unpack_from("<IhHBB", d, o + 8); Y += [(name.decode(), v, sec)] + [None] * aux; i += 1 + aux
    return d, S, Y
def objects():
    if not shutil.which("nasm"): print("SKIP 1. objects: no nasm"); return
    with tempfile.TemporaryDirectory() as t:
        src = os.path.join(t, "z.asm")
        with open(src, "wb") as f:
            for p in PARTS: f.write(open(os.path.join(ROOT, "src", p), "rb").read())
        J = {k: subprocess.Popen(["nasm", "-f", "win64", "-DWIN", "-DUNIT=%d" % k, "-DNUNITS=64", src, "-o", os.path.join(t, "%d.obj" % k)]) for k in (0, 1, 63)}
        if any([p.wait() for p in J.values()]): check(False, "1. objects: nasm failed"); return
        O = {k: coff(os.path.join(t, "%d.obj" % k)) for k in J}
    d0, S0, Y0 = O[0]; glob = {y[0]: (S0[y[2] - 1][0], S0[y[2] - 1][1], y[1]) for y in Y0 if y and y[2] > 0}
    err = []; n = 0
    for k, (d, S, Y) in O.items():
        z = next(s[1] for s in S if s[0] == ".bss"); at = {y[0]: y[1] for y in Y if y}
        if (at.get("bssa_%d" % k), at.get("bssz_%d" % k)) != (0, z): err.append("unit %d: LP_BSSA / LP_BSSZ are not the first and the last label of .bss (%s, %s of %d)" % (k, at.get("bssa_%d" % k), at.get("bssz_%d" % k), z))
    for k, (d, S, Y) in O.items():
        for sec, _, data, rel, cnt in S:
            for i in range(cnt):
                va, sy, ty = struct.unpack_from("<IIH", d, rel + 10 * i); name, v, s = Y[sy]
                if s > 0: home, size, v = S[s - 1][0], S[s - 1][1], v
                elif name in glob: home, size, v = glob[name]
                else: continue                                              # an import, or a symbol of another unit's code
                w = 8 if ty == 1 else 4; t = v + int.from_bytes(d[data + va:data + va + w], "little", signed=True)
                if home == ".bss":
                    n += 1
                    if ty not in (1, 2): err.append("unit %d %s+%#x: %s, relocation type %d" % (k, sec, va, name, ty))
                if ty in (1, 2) and not (0 <= t < size or (t == size and (home != ".bss" or sec == ".data"))):
                    err.append("unit %d %s+%#x: %s %+d lies outside %s" % (k, sec, va, name, t - v, home))
    for e in err[:10]: print("     " + e)
    check(n > 3000 and not err, "1. objects: %d addresses in the static tables of units 0, 1, 63, %d violations" % (n, len(err)))

# ---------------------------------------------------------------- the engine
WINE = None if WIN else shutil.which("wine64") or shutil.which("wine") or next((p for p in ("/usr/lib/wine/wine64",) if os.path.isfile(p)), None)
G = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))
IDX = range(0, len(G["fens"]), max(1, len(G["fens"]) // max(1, args.n)))

def norm(l):
    m = re.match(r"info depth (\d+) .*?score (cp|mate) (-?\d+).*? nodes (\d+).*? pv (.*)", l)
    return re.sub(r"\s+", " ", ("d%s %s %s n%s %s" % m.groups() if m else l).strip())

class Engine:
    def __init__(self, exe, scenario=None):
        env = dict(os.environ)
        if not WIN: env.setdefault("WINEDEBUG", "-all")
        if scenario: env["ZLP"] = scenario
        else: env.pop("ZLP", None)
        self.err = tempfile.TemporaryFile()
        self.p = start(([WINE] if WINE else []) + [exe], env=env, stderr=self.err)
    def send(self, s): self.p.stdin.write(s + "\n"); self.p.stdin.flush()
    def upto(self, want, timeout=240):
        out = []; expect(self.p, want, timeout, out); return out
    def lines(self, cmd):
        """the lines about large pages that cmd prints: (right, error, MB, table, error, units, error)"""
        self.send(cmd); self.send("isready")
        return [(m[1] == "yes", int(m[2] or 0), int(m[3]), m[4] == "yes", int(m[5] or 0), int(m[6]), int(m[7] or 0))
                for m in map(LINE.fullmatch, (l.strip() for l in self.upto("readyok") if "large pages" in l))]
    def golden(self):
        """number of positions whose lines differ from the recorded reference"""
        d = 0
        for i in IDX:
            self.send("ucinewgame"); self.send("position fen " + G["fens"][i]); self.send("go depth %d" % G["depth"])
            got = [norm(l) for l in self.upto("bestmove") if re.match(r"info depth \d+ .* pv |bestmove", l)]
            d += got != [norm(x) for x in G["records"][i]]
        return d
    def nodes(self):
        self.send("ucinewgame"); self.send("position startpos moves e2e4 e7e5"); self.send("go depth 9")
        out = self.upto("bestmove"); l = [x for x in out if x.startswith("info depth 9 ")][-1]
        return int(re.search(r" nodes (\d+)", l)[1]), out[-1].split()[1]
    def close(self):
        """(exit code, events of the mock)"""
        self.send("quit"); rc = finish(self.p, 60)
        self.err.seek(0)
        ev = [(x.split()[1], int(x.split()[2], 16)) for x in self.err.read().decode(errors="replace").splitlines() if x.startswith("LP ")]
        self.err.close()
        return rc, ev

# ---------------------------------------------------------------- 2. every branch, with the mock
NORIGHT = dict(z=50, l=1, p=1, q=1, t=1, a=87, n=1300)                 # error code of the scenarios without the right (1: Windows gave none)
TABLES = dict(g=((0, 0, 0), 487), f=((0, 0, 0), 1450), s=((0, 0, 0), 1450), y=((1, 2, 2), 1450), v=((0, 0, 0), 5), m=((0, 0, 0), 193),
              r=((0, 0, 0), 193), u=((1, 1, 1), 0))                         # units moved with 1, 4 and 64 threads, and the error; the rest: 1, 4, 64
def hash_state(s, mb):
    """(on large pages, error) of a table of mb MB in scenario s (the right is there)"""
    if mb * MB % {"g": 1 << 30, "4": 4 * MB}.get(s, 2 * MB): return False, 0
    return (False, 1450) if s == "f" or s in "hx" and mb > 64 else (True, 0)

def scenario(exe, s, ref, full):
    e = Engine(exe, s); P = []; right = s not in NORIGHT; units, terr = TABLES.get(s, ((1, 4, 64), 0)); mb = 32
    def state(step, got, k):
        h = hash_state(s, mb) if right else (False, 0)
        want = (right, NORIGHT.get(s, 0), mb) + h + ((units[k], terr if k or s != "y" else 0) if right else (0, 0))
        if got != [want]: P.append("%s: %s, expected %s" % (step, got, want))
    def silent(step, got, k):
        if right: state(step, got, k)
        elif got: P.append("%s: a line without the right: %s" % (step, got))
    silent("uci", e.lines("uci"), 0); state("lpinfo at the start", e.lines("lpinfo"), 0)
    d = e.golden() if full else 0
    tables = [32]
    for v in (2, 1, 64, 256, 5, 1, 16, 64):
        n = 1 << (v.bit_length() - 1)
        if n != mb:
            tables.append(n)
            if s == "x" and n > 64: tables.append(mb)                       # nothing above 64 MB: the old size comes back
            else: mb = n
        silent("Hash %d" % v, e.lines("setoption name Hash value %d" % v), 0)
    if e.nodes() != ref: P.append("another search")
    e.lines("ucinewgame")
    for k, th in ((1, 4), (2, 64), (2, 3)):
        silent("Threads %d" % th, e.lines("setoption name Threads value %d" % th), k)
        e.send("position startpos"); e.send("go depth 8"); e.upto("bestmove"); e.lines("ucinewgame")
    e.lines("setoption name Threads value 1")
    if e.nodes() != ref: P.append("another search after the changes of Threads")
    if full: d += e.golden(); P += ["%d positions differ from the golden reference" % d] if d else []
    state("lpinfo at the end", e.lines("lpinfo"), 2)
    rc, ev = e.close()
    if rc: P.append("exit code %s" % rc)
    n = lambda name: sum(a == name for a, _ in ev)
    if n("BAD"): P.append("wrong calls: %s" % [v for a, v in ev if a == "BAD"])
    want = [m * MB for m in tables if right and hash_state(s, m)[0]]; have = [v for a, v in ev if a == "LARGE"]
    if have != want: P.append("large tables (MB) %s, expected %s" % ([v // MB for v in have], [v // MB for v in want]))
    undone = n("TABLES") if s in "vmr" else 0                               # blocks that are given back at once
    if n("FREELARGE") != len(want) - (right and hash_state(s, mb)[0]) + undone: P.append("%d blocks freed of %d" % (n("FREELARGE"), len(want) + n("TABLES")))
    if n("TABLES") - undone != units[2] * right: P.append("%d blocks for static tables, expected %d" % (n("TABLES") - undone, units[2]))
    if s != "t" and n("OPEN") != n("CLOSE"): P.append("token opened %d times, closed %d times" % (n("OPEN"), n("CLOSE")))
    if s not in "an" and n("ENABLE") != n("RESTORE"): P.append("privilege enabled %d times, put back %d times" % (n("ENABLE"), n("RESTORE")))
    if n("RX") != (n("RWX") if s != "v" else 0): P.append(".text made writable %d times, put back %d times" % (n("RWX"), n("RX")))
    if (n("RWX") > 0) != (right and s not in "gfsmr"): P.append(".text made writable %d times" % n("RWX"))
    check(not P, "2. %s: right %s, %d tables on large pages, units moved %s%s%s" % (s, "yes" if right else "no ", len(want), units if right else (0, 0, 0),
          ", golden reference twice" if full else "", "".join("\n       " + x for x in P)))

def mock_dir():
    d = args.mock or os.path.join(ROOT, "testbuild")
    if os.path.isfile(os.path.join(d, "zeval_lpmock.exe")): return d
    if args.mock: check(False, "2. no zeval_lpmock.exe in %s" % d); return None
    if WIN or not all(shutil.which(t) for t in ("nasm", "lld-link", "llvm-dlltool")): return None
    d = tempfile.mkdtemp(prefix="zeval_lp."); atexit.register(shutil.rmtree, d, True)
    r = subprocess.run(["sh", os.path.join(ROOT, "tools", "build_lpmock.sh"), d], capture_output=True, text=True)
    if r.returncode: check(False, "2. build of the test pair failed: " + r.stderr[-800:]); return None
    return d

# ---------------------------------------------------------------- 3. the engine itself
def holds_right():
    """True when the token of this process (which the engine inherits) holds SeLockMemoryPrivilege, enabled or not"""
    if not WIN: return False
    import ctypes
    from ctypes import wintypes as w
    k32 = ctypes.WinDLL("kernel32", use_last_error=True); adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32.GetCurrentProcess.restype = w.HANDLE; k32.CloseHandle.argtypes = [w.HANDLE]
    adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    adv.LookupPrivilegeValueW.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p]
    adv.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
    tok = w.HANDLE(); luid = (w.DWORD * 2)(); n = w.DWORD()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x8, ctypes.byref(tok)): return False
    try:
        if not adv.LookupPrivilegeValueW(None, "SeLockMemoryPrivilege", luid): return False
        adv.GetTokenInformation(tok, 3, None, 0, ctypes.byref(n))                  # TokenPrivileges: count, then (LUID, attributes)
        buf = (w.DWORD * (n.value // 4 + 1))()
        if not adv.GetTokenInformation(tok, 3, buf, n.value, ctypes.byref(n)): return False
        return any(buf[1 + 3 * i] == luid[0] and buf[2 + 3 * i] == luid[1] for i in range(buf[0]))
    finally:
        k32.CloseHandle(tok)

def large_bytes(pid):
    """Windows: bytes of process pid that lie on large pages (its private memory, looked at in steps of 2 MB)"""
    import ctypes
    from ctypes import wintypes as w
    class MBI(ctypes.Structure):
        _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p), ("AllocationProtect", w.DWORD),
                    ("PartitionId", w.WORD), ("RegionSize", ctypes.c_size_t), ("State", w.DWORD), ("Protect", w.DWORD), ("Type", w.DWORD)]
    class WS(ctypes.Structure):
        _fields_ = [("VirtualAddress", ctypes.c_void_p), ("VirtualAttributes", ctypes.c_size_t)]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True); psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k32.OpenProcess.restype = w.HANDLE; k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]; k32.CloseHandle.argtypes = [w.HANDLE]
    k32.VirtualQueryEx.restype = ctypes.c_size_t
    k32.VirtualQueryEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
    psapi.QueryWorkingSetEx.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
    h = k32.OpenProcess(0x0400 | 0x0010, False, pid)                               # QUERY_INFORMATION | VM_READ
    if not h: return -1
    try:
        total = addr = 0; m = MBI()
        while k32.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(m), ctypes.sizeof(m)):
            base = m.BaseAddress or 0; n = m.RegionSize // (2 * MB)
            if m.State == 0x1000 and m.Type == 0x20000 and n and base % (2 * MB) == 0:  # MEM_COMMIT, MEM_PRIVATE
                ws = (WS * n)()
                for i in range(n): ws[i].VirtualAddress = base + i * 2 * MB
                if psapi.QueryWorkingSetEx(h, ws, ctypes.sizeof(ws)): total += 2 * MB * sum(x.VirtualAttributes & 0x800001 == 0x800001 for x in ws)  # valid, large
            addr = base + m.RegionSize
        return total
    finally:
        k32.CloseHandle(h)

def itself(exe):
    held = holds_right(); e = Engine(exe); name = os.path.basename(exe)
    print("     %s; this account %s the right \"Lock pages in memory\"" % (exe, "holds" if held else "does not hold"))
    if args.require_large and not held: check(False, "3. --require-large: the right is not in the token (README: Large Pages)")
    e.lines("uci"); d = e.golden()
    for th, mb in ((1, 32), (1, 256), (4, 64)):
        e.lines("setoption name Threads value %d" % th); e.lines("setoption name Hash value %d" % mb); got = e.lines("lpinfo"); g = got[0] if len(got) == 1 else None
        if not held: check(g == (False, g and g[1], mb, False, 0, 0, 0) and g[1] > 0, "3. %s, Hash %d, Threads %d: nothing on large pages, error %s" % (name, mb, th, g and g[1])); size = 0
        else:
            full = g and g[0] and g[3] and g[5] >= 1
            check(g is not None and g[0] and (full or not args.require_large and (g[3] or g[4]) and (g[5] or g[6])), "3. %s, Hash %d, Threads %d: %s" % (name, mb, th, g)); size = None
            if g and not full: print("     (the right is there, but not everything is on large pages: error 1450 = no contiguous memory, restart Windows and run again)")
        if WIN and g:
            b = large_bytes(e.p.pid); least = (mb if g[3] else 0) + 2 * g[5]
            check(b == 0 if size == 0 else b >= least * MB and (b > 0) == (least > 0), "3. Windows reports %d MB on large pages" % (b // MB))
    e.lines("setoption name Threads value 1"); e.lines("setoption name Hash value 32"); d += e.golden(); rc, _ = e.close()
    check(d == 0 and rc == 0, "3. %s: %d positions before and after the changes, %d differ from the reference, exit code %s" % (name, len(IDX), d, rc))

def main():
    objects()
    if not (WIN or WINE): print("SKIP 2. and 3.: need Windows or Wine"); return
    mock = mock_dir()
    if mock:
        exe = os.path.join(mock, "zeval_lpmock.exe"); e = Engine(exe, "z"); e.lines("uci"); e.lines("setoption name Hash value 64"); ref = e.nodes(); e.close()
        for s in "oezg4lpqtanfhxsyivmru": scenario(exe, s, ref, s in "oi")
    else: print("SKIP 2.: no zeval_lpmock.exe + lpmock.dll (Linux: sh tools/build_lpmock.sh)")
    exe = next((os.path.abspath(p) for p in ([args.engine] if args.engine else ["zeval.exe", os.path.join(ROOT, "zeval.exe"), os.path.join(ROOT, "dist", "zeval.exe")]) if os.path.isfile(p)), None)
    if exe: itself(exe)
    elif args.engine: sys.stderr.write("ERROR: engine not found: %s\n" % args.engine); sys.exit(2)
    else: print("SKIP 3.: no zeval.exe (build it first)")
main()
print("ALL PASSED" if not bad else "%d FAILED" % bad); sys.exit(1 if bad else 0)
