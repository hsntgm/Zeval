#!/usr/bin/env python3
"""NUMA placement (NUMA, src/p9_numa.asm): option NumaPolicy, console command numainfo, thread binding and hash placement.

  1. The engine on this machine: NumaPolicy and numainfo answer; with Threads 1 or NumaPolicy none every thread keeps the affinity of the
     process; on a one-node machine nothing is bound with any setting (not checked for a Windows engine with more than 64 logical
     processors: a node of two processor groups is bound).
  2. Linux, made-up topology (needs nasm and ld, at least 2 processors): a test build (-DNUMAROOT) sees this machine's processors as two
     nodes.  The affinity of every thread is read from /proc: split over the two sets, restored by Threads 1 and NumaPolicy none, kept
     through Hash / Threads / ucinewgame changes; a restricted process stays inside its affinity; lists with holes, ranges beyond the limit
     and junk in sysfs files are accepted.  Node memory is not made up: the placement calls of a node that is not there are refused and the engine goes on; the
     unit tables of the others are placed in whole 2 MB blocks (mappings and layout checked).
  3. Windows, made-up machine (zeval_numamock.exe + numamock.dll, tools/build_numamock.sh; Windows or Wine): topologies with processor
     groups, restricted affinity, both affinity APIs, the table in one slice per node (large pages too), the static tables of the helper
     units moved to their nodes (also after they have searched), every failure fallback.  Every faked call is checked for stack alignment
     and arguments and returns with the volatile registers destroyed.  With the pair built for tests/t_smp_equiv.py: every helper with
     moved tables searches as the main thread.

usage: python3 tests/t_numa.py [engine] [--mock DIR] [--only linux|mock|real]
       DIR = testbuild/ (a missing pair is built into a temporary folder when nasm, clang, lld-link and llvm-dlltool are there)
exit code 0 = passed (a part that cannot run here says SKIP), 1 = failed, 2 = engine could not be run
"""
import argparse, atexit, os, re, shutil, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _eng import default_engine, expect, finish, resolve, start

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIN = os.name == "nt"
PARTS = "p1_data.asm eval.asm p2_core.asm p2b_bb_data.inc p2b_bb.asm p3_cmd.asm p4_search.asm p5_main.asm p6_win.asm p7_units.asm p8_tb.asm p9_numa.asm".split()
LINE = re.compile(r"info string NUMA: policy (\w+), nodes (\d+), threads (not bound|bound:((?: node\d+=\d+)+)), "
                  r"(hash spread over (\d+) nodes|hash not placed)(?:, helper tables on their node: (\d+))?(, memory policy of the process left alone)?")

ap = argparse.ArgumentParser()
ap.add_argument("engine", nargs="?")
ap.add_argument("--mock")
ap.add_argument("--only", choices=("real", "linux", "mock"))
args = ap.parse_args()
EXE = args.engine or os.environ.get("ENGINE") or default_engine()

bad = 0
def check(ok, msg):
    global bad
    print(("PASS " if ok else "FAIL ") + msg, flush=True); bad += (not ok)

def numa(line):
    """-> {policy, nodes, bound: {node: threads} or None, hash: nodes or 0, mempolicy} or None"""
    m = LINE.fullmatch(line.strip())
    if not m: return None
    return dict(policy=m[1], nodes=int(m[2]), bound=None if m[3] == "not bound" else {int(a): int(b) for a, b in re.findall(r"node(\d+)=(\d+)", m[4])},
                hash=int(m[6] or 0), tables=int(m[7] or 0), mempolicy=bool(m[8]))

class Engine:
    def __init__(self, cmd, env=None, preexec=None):
        self.err = tempfile.TemporaryFile()
        kw = dict(stderr=self.err)
        if env is not None: kw["env"] = env
        if preexec: kw["preexec_fn"] = preexec
        self.p = start(cmd, **kw)
        self.send("uci"); self.upto("uciok")
    def send(self, s): self.p.stdin.write(s + "\n"); self.p.stdin.flush()
    def upto(self, want, timeout=240):
        out = []; expect(self.p, want, timeout, out); return out
    def cmd(self, c):
        """the NUMA lines a command prints"""
        self.send(c); self.send("isready")
        out = self.upto("readyok")
        for l in out:
            if "NUMA" in l and not l.startswith("option") and numa(l) is None: check(False, "NUMA line of the wrong form: %r" % l)
        return [numa(l) for l in out if numa(l)]
    def info(self):
        r = self.cmd("numainfo")
        if len(r) != 1: check(False, "numainfo gave %d lines" % len(r)); return dict(policy="", nodes=-1, bound=None, hash=-1, tables=-1, mempolicy=False)
        return r[0]
    def go(self, depth=7):
        self.send("position startpos moves e2e4 e7e5"); self.send("go depth %d" % depth)
        out = self.upto("bestmove")
        return out[-1].startswith("bestmove ") and not out[-1].startswith("bestmove 0000")
    def quit(self):
        self.send("quit"); rc = finish(self.p, 60)
        self.err.seek(0); e = self.err.read().decode(errors="replace")
        return rc, e
    def affinity(self):
        """Linux: the affinity sets of the threads, the main thread first"""
        out = {}
        for t in os.listdir("/proc/%d/task" % self.p.pid):
            s = open("/proc/%d/task/%s/status" % (self.p.pid, t)).read()
            out[int(t)] = cpulist(re.search(r"Cpus_allowed_list:\s*(\S+)", s)[1])
        return [out.pop(self.p.pid)] + [out[k] for k in sorted(out)]

def cpulist(s):
    r = set()
    for part in s.split(","):
        if part: a, _, b = part.partition("-"); r.update(range(int(a), int(b or a) + 1))
    return frozenset(r)

# ---------------------------------------------------------------- 1. the engine on this machine
def real():
    cmd = resolve(EXE)
    linux = os.path.isdir("/proc/self") and not EXE.lower().endswith(".exe")
    e = Engine(cmd)
    e.send("uci")
    opts = [l for l in e.upto("uciok") if "name NumaPolicy" in l]
    check(opts == ["option name NumaPolicy type combo default auto var auto var system var none"], "1. the option is announced")
    own = e.affinity()[0] if linux else None
    d = e.info(); n = d["nodes"]
    check(d["policy"] == "auto" and n >= 0 and d["bound"] is None and d["hash"] == 0, "1. at start: auto, nothing bound, %d node(s)" % n)
    said = []
    for c in ("setoption name NumaPolicy value system", "setoption name Threads value 4", "setoption name Hash value 64",
              "setoption name numapolicy value NONE", "setoption name NumaPolicy value nonsense", "setoption name NumaPolicy",
              "setoption name NumaPolicy value auto", "setoption name Threads value 1"):
        said += e.cmd(c)
    wide = not linux and (os.cpu_count() or 0) > 64    # processor groups: a single node may be bound
    one = n < 2 and not wide
    if not one: print("     (%d nodes, %s logical processors: the one-node checks do not apply)" % (n, os.cpu_count()))
    else: check(not said, "1. one node: no NUMA line after setoption (%d)" % len(said))
    e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4")
    ok = e.go()
    d = e.info()
    check(ok and d["policy"] == "system" and (not one or (d["bound"] is None and d["hash"] == 0)), "1. system, 4 threads: search and state %s" % d)
    if linux and one: check(set(e.affinity()) == {own}, "1. one node: every thread keeps the affinity of the process")
    for c, label in (("setoption name Threads value 1", "Threads 1"), ("setoption name NumaPolicy value none", "policy none")):
        e.cmd(c); ok = e.go(); d = e.info()
        check(ok and d["bound"] is None and d["hash"] == 0, "1. %s: nothing bound" % label)
        if linux: check(e.affinity()[0] == own, "1. %s: the main thread has the affinity of the process" % label)
    rc, _ = e.quit()
    check(rc == 0, "1. quit (exit code %s)" % rc)

# ---------------------------------------------------------------- 2. Linux, two made-up nodes
def build_linux(tree, out):
    with tempfile.TemporaryDirectory() as t:
        src = os.path.join(t, "z.asm")
        with open(src, "wb") as f:
            for p in PARTS: f.write(open(os.path.join(ROOT, "src", p), "rb").read())
        J = [subprocess.Popen(["nasm", "-f", "elf64", "-DUNIT=%d" % k, "-DNUNITS=8", '-DNUMAROOT="%s/"' % tree, src, "-o", os.path.join(t, "%d.o" % k)]) for k in range(8)]
        if any([p.wait() for p in J]): return False
        return subprocess.call(["ld", "-z", "noexecstack"] + [os.path.join(t, "%d.o" % k) for k in range(8)] + ["-o", out]) == 0

def mktree(tree, online, nodes):
    shutil.rmtree(tree, ignore_errors=True); os.makedirs(tree)
    open(os.path.join(tree, "online"), "w").write(online)
    for k, v in nodes.items():
        os.makedirs(os.path.join(tree, "node%d" % k)); open(os.path.join(tree, "node%d" % k, "cpulist"), "w").write(v)

def fmt(s): return ",".join(str(c) for c in sorted(s)) + "\n"

BLOCK = 2 << 20

def placement(e, exe, n):
    """a memory policy must not split a 2 MB block (no large page could back it): the unit tables of a test build begin in blocks of
    their own, at offsets that differ mod 4 KB, and with n threads bound every mapping boundary in .bss is a 2 MB boundary"""
    if not shutil.which("nm"): print("SKIP 2. unit placement: no nm"); return
    sym = {}
    for l in subprocess.check_output(["nm", exe], text=True).splitlines():
        f = l.split()
        if len(f) == 3: sym[f[2]] = int(f[0], 16)
    tlb = [sym["tlb_%d" % k] for k in range(8)]
    ok = len({t % 4096 for t in tlb}) == 8 and all(t % BLOCK < 0x20000 for t in tlb[1:]) and len({t // BLOCK for t in tlb}) == 8
    check(ok, "2. unit tables: 2 MB blocks of their own, no two the same mod 4 KB (%s)" % " ".join("%x" % (t % BLOCK) for t in tlb))
    lo, hi = sym["__bss_start"], sym["_end"]
    ranges = [tuple(int(x, 16) for x in l.split()[0].split("-")) for l in open("/proc/%d/maps" % e.p.pid)]
    cut = sorted({a for r in ranges for a in r if lo < a < hi - 4096 and a % BLOCK})
    check(not cut, "2. %d threads bound: no mapping boundary inside a 2 MB block of .bss%s" % (n, "".join(" 0x%x" % a for a in cut[:8])))
    try: pol = [l.split()[:2] for l in open("/proc/%d/numa_maps" % e.p.pid)]
    except OSError: print("SKIP 2. unit policies: no numa_maps"); return
    mine = [a for a, p in pol if tlb[1] // BLOCK * BLOCK <= int(a, 16) < hi and p.startswith("prefer")]
    check(mine, "2. a policy is set on unit tables (%d mappings)" % len(mine))

def linux():
    if WIN or not os.path.isdir("/proc/self"): print("SKIP 2. Linux topology: not Linux"); return
    if not (shutil.which("nasm") and shutil.which("ld")): print("SKIP 2. Linux topology: no nasm / ld"); return
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus) < 2: print("SKIP 2. Linux topology: one processor"); return
    tmp = tempfile.mkdtemp(); atexit.register(shutil.rmtree, tmp, True)
    tree = os.path.join(tmp, "sys"); exe = os.path.join(tmp, "zeval_numa")
    h = len(cpus) // 2; A = frozenset(cpus[:h]); B = frozenset(cpus[h:]); ALL = A | B
    mktree(tree, "0-1\n", {0: fmt(A), 1: fmt(B)})
    if not build_linux(tree, exe): check(False, "2. test build failed"); return

    def state(e, n, label, nodes=2):
        """n threads must be bound by the fill rule: every thread on one of the two sets, the counts as announced"""
        d = e.info(); aff = e.affinity()
        ok = d["bound"] is not None and d["nodes"] == nodes and sum(d["bound"].values()) == n
        sets = {0: A, 1: B}
        ok = ok and len(aff) >= n and all(a in (A, B) for a in aff[:n])
        ok = ok and all(sum(a == sets[k] for a in aff[:n]) == v for k, v in d["bound"].items())
        check(ok, "2. %s: %d threads bound %s" % (label, n, d["bound"]))

    e = Engine([exe])
    check(e.info()["nodes"] == 2 and e.affinity() == [ALL], "2. two nodes are seen, nothing bound")
    e.cmd("setoption name NumaPolicy value system")
    e.cmd("setoption name Threads value 4"); ok = e.go()
    check(ok, "2. search with 4 bound threads"); state(e, 4, "system")
    first = e.affinity()[0]
    node1 = next(k for k, v in {0: A, 1: B}.items() if v == first)
    check(e.info()["bound"].get(node1, 0) >= 1, "2. the main thread is bound")
    for c in ("setoption name Hash value 64", "ucinewgame", "setoption name Clear Hash", "setoption name Hash value 1", "setoption name Hash value 16"):
        e.cmd(c)
    ok = e.go(); check(ok, "2. search after Hash / Clear Hash / ucinewgame"); state(e, 4, "after Hash changes")
    e.cmd("setoption name Threads value 8"); e.go(); state(e, 8, "4 -> 8")
    placement(e, exe, 8)
    e.cmd("setoption name Threads value 2"); e.go(); state(e, 2, "8 -> 2")
    e.cmd("setoption name Threads value 1")
    check(e.info()["bound"] is None and e.affinity()[0] == ALL, "2. Threads 1: the main thread has all processors again")
    e.go()
    e.cmd("setoption name Threads value 8"); e.go(); state(e, 8, "1 -> 8, the waiting helpers included")
    e.cmd("setoption name NumaPolicy value none"); e.go()
    check(e.affinity() == [ALL] * len(e.affinity()) and e.info()["bound"] is None, "2. policy none: every thread has all processors after a search")
    e.cmd("setoption name NumaPolicy value system"); e.go(); state(e, 8, "none -> system")
    for i in range(25):                                     # many changes, no search between some of them
        e.cmd("setoption name Threads value %d" % (1 + (i * 5) % 8))
        if i % 3 == 0: e.cmd("setoption name NumaPolicy value %s" % ("none" if i % 2 else "system"))
        if i % 4 == 0 and not e.go(5): check(False, "2. search during the changes")
    e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 6"); e.go(); state(e, 6, "after 25 changes")
    e.send("go infinite"); time.sleep(0.5); e.send("isready"); e.upto("readyok"); e.send("stop"); e.upto("bestmove")
    e.send("go ponder movetime 100"); time.sleep(0.3); e.send("ponderhit"); e.upto("bestmove")
    state(e, 6, "after go infinite / ponder")
    rc, _ = e.quit(); check(rc == 0, "2. quit while bound (exit code %s)" % rc)

    # auto: nothing with half of a node or fewer, bound above it
    half = max(len(A), len(B)) // 2
    e = Engine([exe])
    if half >= 2:
        e.cmd("setoption name Threads value %d" % half); e.go()
        check(e.info()["bound"] is None and set(e.affinity()) == {ALL}, "2. auto, %d threads (half a node): not bound" % half)
    n = 2 * max(1, half) + 1 if len(A) == len(B) else half + 2
    if n <= 8:
        e.cmd("setoption name Threads value %d" % n); e.go(); state(e, n, "auto, %d threads" % n)
    e.quit()

    # a restricted process keeps to its processors: one node left -> nothing is bound
    e = Engine([exe], preexec=lambda: os.sched_setaffinity(0, A))
    e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); e.go()
    d = e.info()
    check(d["nodes"] == 1 and d["bound"] is None and set(e.affinity()) == {A}, "2. affinity of one node: nodes 1, not bound")
    e.quit()
    two = frozenset([min(A), min(B)])
    e = Engine([exe], preexec=lambda: os.sched_setaffinity(0, two))
    e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); e.go()
    aff = e.affinity()
    check(e.info()["bound"] == {0: 2, 1: 2} and all(a in (frozenset([min(A)]), frozenset([min(B)])) for a in aff), "2. affinity of two processors: one per node, never outside")
    e.cmd("setoption name Threads value 1"); check(e.affinity()[0] == two, "2. restored to the two processors"); e.quit()

    # sysfs files of unusual form
    top = max(cpus)
    for label, online, nodes, want in (
            ("holes in the node numbers, a node without processors", "0,2,5\n", {0: fmt(A), 2: "\n", 5: fmt(B)}, 2),
            ("a listed node without a cpulist file", "0-3\n", {0: fmt(A), 3: fmt(B)}, 2),
            ("junk and a range beyond 8192 processors", "0-1\n", {0: "x," + ",".join(str(c) for c in A) + ",,-\n", 1: fmt(B).strip() + ",9000-999999999999\n"}, 2),
            ("processors that are not there", "0-2\n", {0: fmt(A), 1: fmt(B), 2: "%d-%d\n" % (top + 1, top + 8)}, 2),
            ("one node only", "0\n", {0: fmt(ALL)}, 1),
            ("no online file content", "", {0: fmt(ALL)}, 0),
            ("node numbers up to 1023 and beyond", "0,1023,4000\n", {0: fmt(A), 1023: fmt(B), 4000: fmt(B)}, 2),
            ("70 nodes (the table holds 64)", "0-69\n", dict([(k, fmt([cpus[k % len(cpus)]])) for k in range(70)]), 64)):
        mktree(tree, online, nodes)
        e = Engine([exe])
        e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 8"); ok = e.go()
        d = e.info()
        check(ok and d["nodes"] == want and (d["bound"] is None) == (want < 2), "2. %s: nodes %d, %s" % (label, d["nodes"], "bound" if d["bound"] else "not bound"))
        rc, _ = e.quit()
        if rc: check(False, "2. %s: exit code %s" % (label, rc))
    os.remove(os.path.join(tree, "online"))
    e = Engine([exe]); e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4")
    check(e.go() and e.info()["nodes"] == 0, "2. no sysfs tree at all: nodes 0, the search runs"); e.quit()

# ---------------------------------------------------------------- 3. Windows, a made-up machine
WINE = None if WIN else shutil.which("wine64") or shutil.which("wine") or next((p for p in ("/usr/lib/wine/wine64",) if os.path.isfile(p)), None)
MB = 1 << 20

class Mock(Engine):
    def __init__(self, exe, topo, **z):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ZN")}
        if not WIN: env.setdefault("WINEDEBUG", "-all")
        env["ZNT"] = topo
        env.update({"ZN" + k: v for k, v in z.items()})
        self.seen = 0
        super().__init__(([WINE] if WINE else []) + [exe], env=env)
    def events(self):
        """the calls since the last events(): [(name, [numbers])]"""
        self.send("isready"); self.upto("readyok")
        self.err.flush(); self.err.seek(self.seen); d = self.err.read(); d = d[:d.rfind(b"\n") + 1]; self.seen += len(d)
        out = []
        for l in d.decode(errors="replace").splitlines():
            if not l.startswith("NM "): continue
            f = l.split()
            if f[1] == "bad": out.append(("bad", " ".join(f[2:])))
            else: out.append((f[1], [int(x, 16) for x in f[2:]]))
        return out

class Track:
    """follows the calls of one engine: which affinity each thread has, which blocks of the node allocations live.  An allocation on a
    node belongs to the hash table while the bytes of the last address reservation are not covered yet; else it is the block of the static
    tables of a helper unit (never freed)"""
    def __init__(self, e):
        self.e = e; self.aff = {}; self.blocks = {}; self.bad = []; self.all = []; self.tables = []; self.want = 0
    def take(self):
        ev = self.e.events(); self.all += ev
        for n, a in ev:
            if n == "bad": self.bad.append(a)
            elif n in ("cpusets", "group"): self.aff[a[0]] = (a[1], a[2])
            elif n == "cpusets-clear": self.aff[a[0]] = None
            elif n == "reserve": self.want = a[0] - 2 * MB if a[1] else 0
            elif n == "xalloc" and a[4]:
                if self.want > 0: self.blocks[a[0]] = (a[1], a[2], a[3]); self.want -= a[1]
                else: self.tables.append((a[1], a[2], a[3]))                    # (bytes, type, node), in the order of the units
            elif n == "free" and a[3] and a[2] == 0x8000: self.blocks.pop(a[0], None)
        return ev
    def bound(self): return sorted(v for v in self.aff.values() if v)
    def slices(self, mb, nodes, large=False):
        """the table: one block per node, adjacent, the sizes add up to mb"""
        b = sorted(self.blocks.items())
        ok = [n for _, (_, _, n) in b] == nodes and sum(s for _, (s, _, _) in b) == mb * MB
        ok = ok and all(b[i][0] + b[i][1][0] == b[i + 1][0] for i in range(len(b) - 1))
        return ok and all(bool(t & 0x20000000) == large for _, (_, t, _) in b)

def mock_pair():
    d = args.mock or os.path.join(ROOT, "testbuild")
    exe = os.path.join(d, "zeval_numamock.exe")
    if not os.path.isfile(exe):
        if args.mock or WIN or not all(shutil.which(t) for t in ("sh", "nasm", "clang", "lld-link", "llvm-dlltool")): return None
        d = tempfile.mkdtemp(); atexit.register(shutil.rmtree, d, True)
        if subprocess.call(["sh", os.path.join(ROOT, "tools", "build_numamock.sh"), d], stdout=subprocess.DEVNULL): return None
        exe = os.path.join(d, "zeval_numamock.exe")
    return exe

def mock():
    if not (WIN or WINE): print("SKIP 3. Windows machine: no Wine"); return
    exe = mock_pair()
    if not exe: print("SKIP 3. Windows machine: no zeval_numamock.exe and no tools to build it"); return

    def run(label, topo, steps, **z):
        e = Mock(exe, topo, **z); t = Track(e)
        try:
            steps(e, t)
            ok = e.go(); check(ok, "3. %s: search" % label)
        finally:
            rc, _ = e.quit()
        t.bad += [a for n, a in t.all if n == "bad"]
        check(rc == 0 and not t.bad, "3. %s: exit code %s, wrong calls %s" % (label, rc, sorted(set(t.bad))[:4]))

    def two(e, t):
        t.take()
        d = e.info(); t.take()
        check(d["nodes"] == 2 and d["bound"] is None and not t.bound(), "3. two nodes: seen, nothing bound")
        e.cmd("setoption name Threads value 4"); t.take()
        check(t.bound() == [(0, 0x0F)] and t.slices(32, [0, 1]), "3. two nodes, Threads 4: main bound, table of 32 MB in two slices")
        e.go(); t.take()
        check(t.bound() == [(0, 0x0F)] * 2 + [(0, 0xF0)] * 2, "3. every helper binds itself: 2 + 2")
        d = e.info()
        check(d["bound"] == {0: 2, 1: 2} and d["hash"] == 2, "3. state line %s" % d)
        for mb in (64, 16, 4):
            e.cmd("setoption name Hash value %d" % mb); e.go(); t.take()
            check(t.slices(mb, [0, 1]), "3. Hash %d: two new slices, the old ones freed" % mb)
        e.cmd("setoption name Hash value 2"); t.take()
        check(not t.blocks and e.info()["hash"] == 0, "3. Hash 2 (less than 2 MB per node): an ordinary table")
        e.cmd("setoption name Hash value 8"); e.cmd("ucinewgame"); e.cmd("setoption name Clear Hash"); e.go(); t.take()
        check(t.slices(8, [0, 1]), "3. Hash 8: sliced again, cleared")
        e.cmd("setoption name Threads value 1"); t.take()
        check(not t.blocks and e.info()["bound"] is None, "3. Threads 1: slices freed, ordinary table")
        e.go(); t.take()
        e.cmd("setoption name Threads value 4"); e.go(); t.take()
        check(len(t.bound()) == 4 and t.slices(8, [0, 1]), "3. Threads 4 again: bound again")
        e.cmd("setoption name NumaPolicy value none"); e.go(); t.take()
        check(not t.bound() and not t.blocks, "3. policy none: every thread cleared after its next search, no slices")
        for i in range(20):
            e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value %d" % (1 + i % 5))
            if i % 4 == 0: e.cmd("setoption name Hash value %d" % (4 << (i % 3)))
            if i % 6 == 0: e.go(4)
        e.cmd("setoption name Threads value 64"); e.go(); t.take()
        d = e.info()
        check(d["bound"] == {0: 32, 1: 32} and len(t.bound()) == 64, "3. after 20 changes, 64 threads: 32 + 32")
        check(all(n != "groupaff" for n, _ in t.all), "3. one processor group: the groups of the process are not asked for")
    run("two nodes", "00001111", two)

    def placed(t, nodes, large=False):
        """helper tables: unit k's block (k = 1 ..) comes from nodes[k - 1], all blocks of one size, of large or normal pages"""
        return ([n for _, _, n in t.tables] == nodes and len({s for s, _, _ in t.tables}) <= 1
                and all(bool(ty & 0x20000000) == large for _, ty, _ in t.tables))

    def tables(e, t):
        e.cmd("setoption name Threads value 4"); e.go(); t.take()
        check(placed(t, [1, 0, 1]) and e.info()["tables"] == 3, "3. helper tables: one block for each of units 1-3 on the node of the unit: %s" % t.tables)
        e.cmd("setoption name Threads value 1"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
        e.cmd("setoption name NumaPolicy value none"); e.go(); e.cmd("setoption name NumaPolicy value auto"); e.go(); t.take()
        check(placed(t, [1, 0, 1]), "3. helper tables: a unit is moved once")
        e.cmd("setoption name Threads value 64"); e.go(); t.take()
        check(placed(t, [1, 0] * 31 + [1]) and e.info()["tables"] == 63, "3. helper tables: 64 threads, the new units only: %d blocks" % len(t.tables))
        e.cmd("ucinewgame"); e.go(6); t.take()
    run("helper tables", "00001111", tables)

    def used(e, t):
        e.cmd("setoption name Threads value 4"); e.go(9); t.take()
        check(not t.tables and e.info()["tables"] == 0, "3. helper tables, unbound: not moved")
        e.cmd("setoption name NumaPolicy value system"); t.take()
        check(placed(t, [1, 0, 1]), "3. helper tables: bound after the units have searched: moved then")
        e.go(9); e.go(9); e.cmd("ucinewgame"); e.go(9)          # LPTEST: the old blocks are inaccessible now
        e.cmd("setoption name NumaPolicy value none"); e.cmd("setoption name Threads value 8"); e.go(9); t.take()
        check(len(t.tables) == 3, "3. helper tables, unbound again: nothing more is moved")
        e.cmd("setoption name NumaPolicy value system"); e.go(9); t.take()
        check(placed(t, [1, 0] * 3 + [1]), "3. helper tables: units 4-7, used unbound, moved when bound again")
    run("helper tables of used units", "0000000011111111", used)

    def one_group_node(e, t):
        e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
        check(placed(t, [0, 0, 0]), "3. helper tables, one node in two processor groups: on that node: %s" % t.tables)
    run("helper tables, one node in two groups", "0000;0000", one_group_node)

    def failed(e, t):
        e.cmd("setoption name Threads value 4"); e.go(); t.take()
        check(not t.tables and e.info()["tables"] == 0 and e.info()["bound"] == {0: 2, 1: 2}, "3. helper tables: no block to be had, they stay")
    run("helper table allocation fails", "00001111", failed, F="r", K="1+")

    def quiet(label, steps_cmds, topo, **z):
        def f(e, t):
            for c in steps_cmds: e.cmd(c)
            e.go(); t.take()
            check(not t.bound() and not t.blocks and not any(n in ("xalloc", "reserve", "group", "cpusets") for n, _ in t.all), "3. %s: no NUMA call" % label)
        run(label, topo, f, **z)
    quiet("Threads 1", ["setoption name Hash value 64"], "00001111")
    quiet("policy none", ["setoption name NumaPolicy value none", "setoption name Threads value 4"], "00001111")
    quiet("one node", ["setoption name NumaPolicy value system", "setoption name Threads value 4"], "00000000")
    quiet("auto, 4 threads on two nodes of 8", ["setoption name Threads value 4"], "0000000011111111")
    quiet("restricted to one node", ["setoption name NumaPolicy value system", "setoption name Threads value 4"], "00001111", P="3")
    quiet("a required function is missing", ["setoption name NumaPolicy value system", "setoption name Threads value 4"], "00001111", F="x")
    quiet("GetProcessAffinityMask fails", ["setoption name NumaPolicy value system", "setoption name Threads value 4"], "00001111", F="a")
    quiet("GetThreadGroupAffinity fails", ["setoption name NumaPolicy value system", "setoption name Threads value 4"], "00001111", F="g")

    def auto5(e, t):
        e.cmd("setoption name Threads value 5"); e.go(); t.take()
        check(len(t.bound()) == 5 and e.info()["bound"] == {0: 3, 1: 2}, "3. auto, 5 threads on two nodes of 8: bound 3 + 2")
    run("auto, above half a node", "0000000011111111", auto5)

    def groups(e, t):
        e.cmd("setoption name Threads value 6"); e.go(); t.take()
        check(sorted(set(t.bound())) == [(0, 0xF), (1, 0xF)] and len(t.bound()) == 6, "3. two processor groups: each node in its group")
        check(e.info()["bound"] == {0: 3, 1: 3} and t.slices(32, [0, 1]), "3. two processor groups: state and slices")
    run("two processor groups", "0000;1111", groups)

    def span(e, t):
        e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 8"); e.go(); t.take()
        d = e.info()
        check(d["nodes"] == 2 and d["bound"] == {0: 6, 1: 2} and sorted(set(t.bound())) == [(0, 0xFF), (1, 0x0F), (1, 0xF0)],
              "3. a node in two groups: counted once, threads in both (%s)" % d["bound"])
        check(t.slices(32, [0, 1]), "3. a node in two groups: one slice for it")
    run("a node in two groups", "00000000;00001111", span)

    def one_node_groups(e, t):
        e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
        d = e.info()
        check(d["nodes"] == 1 and sorted(t.bound()) == [(0, 0xF)] * 2 + [(1, 0xF)] * 2 and not t.blocks and d["hash"] == 0, "3. one node in two groups: threads in both, table as usual")
    run("one node in two groups", "0000;0000", one_node_groups)

    def current(e, t):
        e.cmd("setoption name Threads value 4"); t.take()
        check(t.bound() == [(1, 0xF0)], "3. the main thread stays on the node it runs on (group 1, node 3): %s" % t.bound())
        e.go(); t.take()
        check(e.info()["bound"] == {0: 1, 2: 1, 3: 1, 7: 1}, "3. sparse node numbers: %s" % e.info()["bound"])
        check(t.slices(32, [0, 2, 3, 7]), "3. four slices in node order")
    run("current processor and sparse nodes", "00002222;77773333", current, C="1,6")

    def restricted(e, t):
        e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
        check(sorted(t.bound()) == [(0, 0x03)] * 2 + [(0, 0x30)] * 2, "3. restricted process: only allowed processors")
    run("restricted to two nodes", "00001111;22223333", restricted, P="33")

    # which groups the process is in (GetProcessGroupAffinity): one only = limited to it, though its mask is the whole group
    def one_group(group):
        def f(e, t):
            e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
            d = e.info(); nodes = [2 * group, 2 * group + 1]
            check(d["nodes"] == 2 and d["bound"] == {n: 2 for n in nodes} and sorted(set(t.bound())) == [(group, 0x0F), (group, 0xF0)]
                  and t.slices(32, nodes), "3. a process in group %d only: its two nodes (%s, %s)" % (group, d["bound"], sorted(set(t.bound()))))
        return f
    run("one group, whole mask", "00001111;22223333", one_group(0), F="o")
    run("one group, whole mask, group 1", "00001111;22223333", one_group(1), F="o", C="1,0")
    run("one group, whole mask, before Windows 11", "00001111;22223333", one_group(0), F="co")
    run("one group, partial mask", "00001111;22223333", restricted, F="o", P="33")
    quiet("one group of one node, whole mask", ["setoption name NumaPolicy value system", "setoption name Threads value 4"], "0000;1111", F="o")

    def every_group(why):
        def f(e, t):
            e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
            d = e.info()
            check(d["nodes"] == 4 and len(set(t.bound())) == 4, "3. %s: not limited, all four nodes (%s)" % (why, d["bound"]))
        return f
    run("two groups, whole mask", "00001111;22223333", every_group("in two groups"))
    run("GetProcessGroupAffinity fails", "00001111;22223333", every_group("GetProcessGroupAffinity fails"), F="e")
    run("GetProcessGroupAffinity missing", "00001111;22223333", every_group("no GetProcessGroupAffinity"), F="p")

    def multigroup(e, t):
        e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
        check(e.info()["nodes"] == 4 and len(set(t.bound())) == 4, "3. a process in several groups: all four nodes")
    run("multi-group process", "00001111;22223333", multigroup, F="m")

    def oldapi(e, t):
        e.cmd("setoption name Threads value 4"); e.go(); t.take()
        check(sorted(set(t.bound())) == [(0, 0x0F), (0, 0xF0)] and all(n != "cpusets" for n, _ in t.all), "3. before Windows 11: group affinity")
        e.cmd("setoption name Threads value 1"); t.take()
        e.cmd("setoption name NumaPolicy value none"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
        check(set(t.bound()) == {(0, 0xFF)} and len(t.aff) == 4, "3. before Windows 11: every thread back to the affinity at start: %s" % t.aff)
    run("group affinity (no CPU sets)", "00001111", oldapi, F="c")

    def refused(e, t):
        e.cmd("setoption name Threads value 4"); e.go(); e.cmd("setoption name Threads value 1"); e.cmd("setoption name Threads value 4"); t.take()
    run("affinity calls fail", "00001111", refused, F="s")
    run("affinity calls fail, old API", "00001111", refused, F="cs")

    # the main thread (unit 0): the node its tables lie on (K32QueryWorkingSetEx), else that of the current processor; the first
    # entry of the list whatever the sizes of the nodes
    def main_on(where, bound, why, asked=True):
        def f(e, t):
            e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 4"); t.take()
            check(t.bound() == [where], "3. %s: main thread on %s (%s)" % (why, where, t.bound()))
            e.go(); t.take(); d = e.info()
            check(d["bound"] == bound, "3. %s: threads per node %s" % (why, d["bound"]))
            check(any(n == "wsquery" for n, _ in t.all) == asked, "3. %s: tables %s for" % (why, "asked" if asked else "not asked"))
        return f
    four, quarter = "00001111;22223333", {0: 1, 1: 1, 2: 1, 3: 1}
    run("tables on another node than the thread", four, main_on((1, 0xF0), quarter, "tables on node 3, thread on node 0"), W="3")
    run("tables on the node of the thread", four, main_on((0, 0x0F), quarter, "tables and thread on node 0"), W="0")
    run("large pages: the node of the tables", "00001111", main_on((0, 0xF0), {0: 2, 1: 2}, "large pages on node 1"), W="1", F="L")
    run("no K32QueryWorkingSetEx", four, main_on((0, 0x0F), quarter, "no K32QueryWorkingSetEx", False), W="3", F="w")
    run("K32QueryWorkingSetEx fails", four, main_on((0, 0x0F), quarter, "K32QueryWorkingSetEx fails"), W="3", F="q")
    run("page of the tables not valid", four, main_on((0, 0x0F), quarter, "page not valid"), W="3", F="v")
    run("node of the tables unknown", four, main_on((0, 0x0F), quarter, "a node with no processor"), W="9")
    run("node of the tables not allowed", four, main_on((0, 0x03), {0: 2, 1: 2}, "tables on a node outside the affinity"), W="3", F="o", P="33")
    run("unequal nodes", "000011111111", main_on((0, 0x0F), {0: 1, 1: 3}, "4 + 8 processors, tables on node 0"), W="0")
    run("unequal nodes, thread on the larger", "000011111111", main_on((0, 0x0F), {0: 1, 1: 3}, "4 + 8, tables on node 0, thread on node 1"), W="0", C="0,4")
    run("unequal parts of a node", "00000000;00001111", main_on((1, 0x0F), {0: 3, 1: 1}, "node 0 in two groups (8 + 4), thread in group 1"), W="0", C="1,0")

    def moved_later(e, t):
        # helpers that searched unbound: with the large page right too they are moved when the threads are bound (on a machine with
        # several nodes, unbound helpers never go to large pages)
        e.cmd("setoption name NumaPolicy value none"); e.cmd("setoption name Threads value 4"); e.go(9); t.take()
        check(not t.tables and e.info()["tables"] == 0, "3. large page right, unbound: helper tables not moved")
        e.cmd("setoption name NumaPolicy value system"); e.go(9); t.take()
        check([(n, bool(ty & 0x20000000)) for _, ty, n in t.tables] == [(1, True), (0, True), (1, True)],
              "3. large page right: helpers used unbound are moved to their nodes when bound: %s" % t.tables)
    run("large pages, helpers used unbound first", "00001111", moved_later, F="L")

    def big(e, t):
        e.cmd("setoption name NumaPolicy value system"); e.cmd("setoption name Threads value 64"); e.go(); t.take()
        d = e.info()
        check(len(t.bound()) == 64 and len(set(t.bound())) == 64 and sum(d["bound"].values()) == 64, "3. 72 (node, group) pairs, 64 kept: 64 threads, one each")
        e.cmd("setoption name Hash value 256"); t.take()
        check(len(t.blocks) == 36 and sum(s for s, _, _ in t.blocks.values()) == 256 * MB, "3. 36 slices, one for each node with a thread")
    g = "0123456789abcdefghijklmnopqrstuvwxyz"
    run("72 pairs", g + ";" + g, big)

    def fallback(expect_slices, expect_types):
        def f(e, t):
            e.cmd("setoption name Threads value 4"); e.go(); t.take()
            d = e.info()
            types = [a[2] for n, a in t.all if n == "xalloc"]
            check((d["hash"] == 2) == expect_slices and (t.slices(32, [0, 1]) if expect_slices else not t.blocks) and d["bound"] == {0: 2, 1: 2},
                  "3. allocation failure: hash %s, %d calls" % ("in slices" if expect_slices else "ordinary", len(types)))
        return f
    run("first node allocation fails", "00001111", fallback(True, None), K="1")
    run("second node allocation fails once", "00001111", fallback(True, None), K="2")
    run("every node allocation fails", "00001111", fallback(False, None), K="1+")
    run("only the first slice can be had", "00001111", fallback(False, None), K="2+")
    run("no address space", "00001111", fallback(False, None), F="r")

    def large(want_large):
        def f(e, t):
            e.cmd("setoption name Threads value 4"); e.go(); t.take()
            check(placed(t, [1, 0, 1], want_large), "3. large pages %s: helper tables %s" % ("yes" if want_large else "refused: normal pages of the node", t.tables))
            check(t.slices(32, [0, 1], want_large), "3. large pages %s: slices %s" % ("yes" if want_large else "refused", [hex(v[1]) for v in t.blocks.values()]))
            e.send("lpinfo"); e.send("isready")
            lp = [l for l in e.upto("readyok") if "large pages" in l]
            check(len(lp) == 1 and ("Hash 32 MB %s" % ("yes" if want_large else "no (error 1450)")) in lp[0], "3. lpinfo: %s" % lp)
            for mb in (64, 2, 4, 128):
                e.cmd("setoption name Hash value %d" % mb); e.go(); t.take()
            check(t.slices(128, [0, 1], want_large), "3. large pages: Hash changes")
            e.cmd("setoption name Threads value 1"); e.cmd("setoption name Threads value 4"); e.go(); t.take()
            check(t.slices(128, [0, 1], want_large), "3. large pages: Threads changes")
        return f
    run("large pages", "00001111", large(True), F="L")
    run("large pages refused on a node", "00001111", large(False), F="Ll")

    def retried(e, t):
        e.cmd("setoption name Threads value 4"); e.go(); t.take()
        e.send("lpinfo"); e.send("isready")
        lp = [l for l in e.upto("readyok") if "large pages" in l]
        check(t.slices(32, [0, 1], True) and len(lp) == 1 and "Hash 32 MB yes," in lp[0], "3. large pages after a retry, no error left: %s" % lp)
    run("first large slice fails once", "00001111", retried, F="L", K="1")
    run("second large slice fails once", "00001111", retried, F="L", K="2")
    equivalence()

def equivalence():
    """a second build of the pair, with SMPTEST and NOTT (testbuild/zeval_numasmp.exe, tools/build_testbuilds.sh; or built here): with the
    helper tables on the blocks of their nodes (LPTEST: the old places are inaccessible) every helper searches exactly as the main thread
    (tests/t_smp_equiv.py)"""
    d = args.mock or os.path.join(ROOT, "testbuild")
    exe = os.path.join(d, "zeval_numasmp.exe")
    if not os.path.isfile(exe):
        if args.mock or WIN or not all(shutil.which(t) for t in ("sh", "nasm", "clang", "lld-link", "llvm-dlltool")):
            print("SKIP 3. helper equivalence: no zeval_numasmp.exe and no tools to build it"); return
        d = tempfile.mkdtemp(); atexit.register(shutil.rmtree, d, True)
        env = dict(os.environ, NAME="zeval_numasmp", NUNITS="4", NASMFLAGS="-DSMPTEST -DNOTT -DSMP_ASPSTEP=0")
        if subprocess.call(["sh", os.path.join(ROOT, "tools", "build_numamock.sh"), d], stdout=subprocess.DEVNULL, env=env):
            check(False, "3. helper equivalence: build failed"); return
        exe = os.path.join(d, "zeval_numasmp.exe")
    m = Mock(exe, "00001111")
    m.cmd("setoption name Threads value 4"); moved = m.info()["tables"]; m.quit()
    env = dict(os.environ, ZNT="00001111", WINEDEBUG="-all")
    cmd = exe if WIN else "%s %s" % (WINE, exe)
    e = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "t_smp_equiv.py"), "--exe", cmd, "--positions", "20", "--threads", "4"],
                       capture_output=True, text=True, env=env, timeout=1800)
    check(moved == 3 and e.returncode == 0 and "ALL PASSED" in e.stdout,
          "3. every helper with its tables on its node searches as the main thread%s" % ("" if e.returncode == 0 else ": " + e.stdout[-600:]))

if args.only in (None, "real"): real()
if args.only in (None, "linux"): linux()
if args.only in (None, "mock"): mock()
print("FAILED: %d check(s)" % bad if bad else "OK")
sys.exit(1 if bad else 0)
