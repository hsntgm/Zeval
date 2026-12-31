#!/usr/bin/env python3
"""Every documented build flag still builds, runs and does something.

Part 1  the test and diagnostic builds of docs/README.md section 3: each one is built for Linux (one unit) and searches --n positions at
        --depth; exit code 0, one best move per position, an answer to its console command, and for the builds that only count or check
        the node total of the default build (three of them: of LMPSKIP 0).  A %ifdef name of the source that no document mentions is a failure.
Part 2  the switches of docs/README.md (sections 1.2, 2.2 and 2.3): the documented default is the one of the source, and the build with
        another value of the switch passes the same run; the Windows build assembles without large pages (the two switches
        together take externs away that other parts use).  The search constants of section 1.3 have a %ifndef guard: without it the
        source overwrites a value given with -D, and the build silently has the default.
Part 3  candidates/FLAGS.txt: each candidate assembles for Windows (unit 0 of two units, unit 1 when unit 0 is the same) and differs from
        the default build.  EV_CFG, the configuration number of the evaluation, is left out of the comparison: a candidate that changes
        nothing else is the default engine.
Part 4  the options T0 .. T104 of a -DTUNE build: for each one a release build with -DNAME=x searches the same tree as the -DTUNE build with
        Tn = x (x: another value), so a tuned value means the same in both; a time constant only has to change the release build.
A message of the assembler, a warning included, is a failure in every part.

usage:  python3 tests/t_flags.py [--part 1|2|3|4] [--n 6] [--depth 7] [--jobs N]        (about 14 minutes on two cores)
        python3 tests/t_flags.py --selftest      (a flag that does not build, a wrong default, a candidate without effect and a constant that
                                                  ignores its option must be caught)
Needs nasm, ld (Linux).  Exit code 0 pass, 1 failure, 2 harness error."""
import argparse, concurrent.futures, json, os, re, shutil, subprocess, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t_ppverify as V

ROOT = V.ROOT
NEEDS = {   # flags that a build needs next to its own
    "TTFEAGER": "-DSTAGED=0 -DTTFIRST=1 -DEV_SCMG=0", "UNITBREAK": "-DUNITTEST", "UNITPVBREAK": "-DUNITTEST", "CHKXVERIFY": "-DCHKX=1",
    "PCVERIFY": "-DPROBCUT=1", "INCHKHINT": "-DCHKX=0", "PHVERIFY": "-DPAWN_HIST=1",
    "QCVERIFY": "-DORD_CHK=8000", "CTVERIFY": "-DCAPT_HIST=1",
    "NUMAROOT": '-DNUMAROOT="/sys/devices/system/node/"',       # takes a value: the folder of the default
}
WINBUILDS = ["-DTT_HUGE=0", "-DBSS_HUGE=0", "-DTT_HUGE=0 -DBSS_HUGE=0", "-DTT_HUGE=0 -DBSS_HUGE=0 -DNUMA=0"]
COMMAND = {"SEETEST": "see e2e4 0"}        # console commands that take arguments; the others are read from the table
NO_LMPSKIP = {"ORDSTAT", "PPVERIFY", "LMPSKIPVERIFY"}        # builds without the pass of LMPSKIP: the tree of -DLMPSKIP=0
OTHER_TREE = {"TTFEAGER", "NOTT", "TTFUZZ", "STGFUZZ", "CHKXVERIFY", "PCVERIFY", "PHVERIFY", "QCVERIFY", "CTVERIFY"}
VALUES = {  # switches with more than two values; the others are turned over (0 <-> 1)
    "CHKX": (0, 1), "SIMDPICK": (0, 1, 2, 3, 4), "SEE_PQ": (0, 1), "SING": (0, 1), "CORR_X": (0, 1, 2), "CORR_CC": (0, 1, 2), "HWPOPCNT": (0, 1), "CHK_EXT": (1, 2),
    "NEG_EXT": (1, 2), "ORD_CHK": (8000,), "CAPHIST": (0, 1), "LMR_IMPR": (0, 2), "LMR_MINM": (3,), "CHP_LD": (4,), "SEE_CL": (93,), "QS_SEEM": (0,), "SMP_ASPSTEP": (0,), "EV_OSCALE": (900,),
}
SKIP = {"WIN", "NUNITS", "DEV8SEARCH"}     # the target, the unit count of the build scripts, and A0_DEV8 of part 3
TIME_SLOTS = {*range(12, 17), *range(80, 85), 91, 103, 104}   # they act with a clock only
INTERNAL = {"OBMM_BOARD"}                  # set by the source itself

def read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()

def section(doc, first, last):
    i = doc.index("\n" + first); return doc[i:doc.index("\n" + last, i)]

def rows(text):
    """(name, second column, whole line) of every table row that starts with a flag name (evaluation switches: in the second column)"""
    for l in text.splitlines():
        m = re.match(r"\| (?:(?:E\d+|\u2013|-)? *\| )?`(\w+)`[^|]*\|(.*)", l)
        if m: yield m[1], m[2], l

class Bench:
    def __init__(self, n, depth, jobs):
        self.dir = tempfile.mkdtemp(); self.jobs = jobs; self.depth = depth
        self.src = os.path.join(self.dir, "x.asm")
        self.text = "".join(open(os.path.join(ROOT, "src", f), encoding="utf-8", errors="surrogateescape").read() for f in V.SRC)
        self.put(self.src, self.text)
        fens = json.load(open(os.path.join(ROOT, "tests", "golden_depth8.json")))["fens"]
        self.fens = fens[::max(1, len(fens) // n)][:n]
        self.k = 0
    def put(self, path, text):
        open(path, "w", encoding="utf-8", errors="surrogateescape").write(text)
    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)
    def tmp(self):
        self.k += 1; return os.path.join(self.dir, "t%d" % self.k)
    def nasm(self, flags, out, fmt="elf64", src=None, units=1, unit=0):
        p = subprocess.run(["nasm", "-f", fmt, "-DUNIT=%d" % unit, "-DNUNITS=%d" % units] + flags + [src or self.src, "-o", out], capture_output=True, text=True)
        msg = (p.stderr + p.stdout).strip().replace(self.dir, "").splitlines()
        return "nasm: " + msg[0][:150] if msg else "nasm: exit code %d" % p.returncode if p.returncode else ""
    def run(self, flags, command=None, fens=None):
        """(error text or "", node total) of a build and a short search"""
        o = self.tmp()
        try:
            e = self.nasm(flags, o + ".o")
            if e: return e, 0
            p = subprocess.run(["ld", o + ".o", "-o", o], capture_output=True, text=True)
            if p.returncode: return "ld: " + p.stderr[:150], 0
            return self.search(o, command, fens)
        finally:
            for x in (o, o + ".o"):
                if os.path.exists(x): os.remove(x)
    def search(self, exe, command, fens=None, options=()):
        # one search at a time: an engine that finds the next command in its input during a search may stop it
        p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, errors="replace", bufsize=1)
        timer = threading.Timer(300, p.kill); timer.start()
        nodes = best = 0
        try:
            p.stdin.write("uci\nsetoption name Hash value 16\n" + "".join(f"setoption name {k} value {v}\n" for k, v in options))
            for f in fens or self.fens:
                p.stdin.write(f"ucinewgame\nposition fen {f}\ngo depth {self.depth}\n"); last = 0
                for l in p.stdout:
                    m = re.search(r"^info .*\bnodes (\d+)", l)
                    if m: last = int(m[1])
                    elif l.startswith("bestmove"): best += 1; nodes += last; break
            p.stdin.write("position startpos\n" + (command + "\n" if command else "") + "quit\n"); p.stdin.close()
            answer = p.stdout.read().strip()
        except BrokenPipeError:
            answer = ""
        rc = p.wait(); timer.cancel()
        if rc: return "exit code %d%s" % (rc, " (killed after 300 s)" if rc == -9 else ""), nodes
        if best != len(fens or self.fens): return "%d best moves for %d positions" % (best, len(fens or self.fens)), nodes
        if command and not answer: return "no answer to '%s'" % command, nodes
        return "", nodes
    def all(self, jobs):
        """runs [(label, function)]; every function returns an error text; prints the failures and returns their number"""
        bad = 0
        with concurrent.futures.ThreadPoolExecutor(self.jobs) as ex:
            for (label, _), e in zip(jobs, ex.map(lambda j: j[1](), jobs)):
                if e: bad += 1; print(f"  FAIL  {label}: {e}", flush=True)
        return bad

def part1(b, doc, text):
    sec = section(doc, "## 3. ", "### 3.1")
    known = [(n, rest) for n, rest, _ in rows(sec) if n not in SKIP]
    if len(known) < 30: raise SystemExit("t_flags.py: section 3 of docs/README.md was not understood")
    base, base0 = b.run([])[1], b.run(["-DLMPSKIP=0"])[1]
    if not base or not base0: raise SystemExit("t_flags.py: the default build does not run")
    stat = {n for n, _, _ in rows(section(doc, "**Statistics", "**Verification"))}
    def job(n, rest):
        m = re.match(r" `([a-z0-9]+)` \|", rest)
        cmd = COMMAND.get(n) or (m[1] if m and n in stat else None)
        e, nodes = b.run(["-D" + n] + NEEDS.get(n, "").split(), cmd)
        want = base0 if n in NO_LMPSKIP else base
        return e or ("%d nodes instead of %d" % (nodes, want) if n not in OTHER_TREE and nodes != want else "")
    bad = b.all([(n, lambda n=n, r=r: job(n, r)) for n, r in known])
    made = set(re.findall(r"^\s*%(?:x?define|assign)\s+(\w+)", text, re.M))
    for n in sorted(set(re.findall(r"^\s*%(?:el)?ifn?def\s+(\w+)", text, re.M)) - made - INTERNAL):
        if n != "TU_" and not re.search(r"\b%s\b" % n, doc): bad += 1; print(f"  FAIL  {n}: in the source, not in docs/README.md")
    print(f"part 1: {len(known)} test and diagnostic builds, failures {bad}")
    return bad

def part2(b, doc, text):
    sw = {}
    for sec in (section(doc, "### 1.2", "### 1.3"), section(doc, "### 2.2", "### 2.4")):
        for n, rest, line in rows(sec):
            cells = [c.strip() for c in line.strip("| ").split("|")]
            i = next(k for k, c in enumerate(cells) if c.startswith("`" + n + "`"))
            if not re.fullmatch(r"`\w+`(?: / `\w+`)*", cells[i]): continue      # a row about one value of a switch
            m = next(filter(None, (re.match(r"(?:`\w+` \()?([\u2212-]?\d+)\b(?! \(on with)", c) for c in cells[i + 1:i + 3])), None)
            if n not in SKIP: sw.setdefault(n, int(m[1].replace("\u2212", "-")) if m else None)
    if len(sw) < 90: raise SystemExit("t_flags.py: the switch tables of docs/README.md were not understood (%d switches)" % len(sw))
    p = os.path.join(b.dir, "probe.asm")
    b.put(p, text + "".join("\n%%ifdef %s\n%%assign PROBE_V %s\n%%warning PROBE %d PROBE_V\n%%endif\n" % (n, n, k) for k, n in enumerate(sw)))
    q = subprocess.run(["nasm", "-f", "elf64", "-DUNIT=0", "-DNUNITS=1", p, "-o", p + ".o"], capture_output=True, text=True)
    src = {list(sw)[int(m[1])]: int(m[2]) for m in re.finditer(r"PROBE (\d+) (-?\d+)", q.stderr)}
    if len(src) < 90: raise SystemExit("t_flags.py: the defaults of the source were not read (%d)" % len(src))
    bad = 0
    for n, v in sw.items():
        if n not in src: bad += 1; print(f"  FAIL  {n}: documented, not in the source")
        elif v is not None and v != src[n]: bad += 1; print(f"  FAIL  {n}: default {v} in docs/README.md, {src[n]} in the source")
    guard = set(re.findall(r"^\s*%ifndef\s+(\w+)", text, re.M)); consts = set()
    for l in section(doc, "### 1.3", "**Fixed limits").splitlines():
        if re.match(r"\| `[A-Z]", l): consts |= set(re.findall(r"`([A-Z]\w+)`", l.split("|")[1]))
    if len(consts) < 60: raise SystemExit("t_flags.py: the constants of docs/README.md were not understood (%d)" % len(consts))
    for n in sorted(consts - guard): bad += 1; print(f"  FAIL  {n}: the source has no %ifndef guard, -D{n} is ignored")
    jobs = [(f"{n}={x}", lambda n=n, x=x: b.run([f"-D{n}={x}"] + NEEDS.get(n, "").split())[0])
            for n in sw if n in src for x in VALUES.get(n, (0 if src[n] else 1,))]
    def win(fl):
        o = b.tmp()
        try: return b.nasm(["-DWIN"] + fl.split(), o, "win64", b.src, 2, 0)
        finally:
            if os.path.exists(o): os.remove(o)
    jobs += [("Windows " + f, lambda f=f: win(f)) for f in WINBUILDS]
    bad += b.all(jobs)
    print(f"part 2: {len(sw)} switches, {len(jobs)} builds with another value, {len(consts)} constants, failures {bad}")
    return bad

def part3(b, flags, text):
    cand = re.findall(r"^([A-Z]\w*): +(\S.*)$", flags, re.M)
    if len(cand) < 50: raise SystemExit("t_flags.py: candidates/FLAGS.txt was not understood")
    p = os.path.join(b.dir, "cfg.asm")
    t, k = re.subn(r"(?m)^%assign EV_CFG .*$", "%assign EV_CFG 0", text)
    if k != 1: raise SystemExit("t_flags.py: the line of EV_CFG was not found")
    b.put(p, t)
    def obj(fl, unit=0):
        o = b.tmp()
        try:
            e = b.nasm(["-DWIN"] + fl, o, "win64", p, 2, unit)
            if e: return e, b""
            d = open(o, "rb").read()
            return "", d[:4] + d[8:]              # bytes 4 .. 7 of the object: the time stamp
        finally:
            if os.path.exists(o): os.remove(o)
    e, base = obj([])
    if e: raise SystemExit("t_flags.py: the default build does not assemble: " + e)
    base1 = None
    def job(fl):
        nonlocal base1
        e, o = obj(fl.split())
        if e or o != base: return e
        # the main thread's unit is the same: a candidate may change only the helper threads (CH_SHARED)
        if base1 is None: base1 = obj([], 1)[1]
        e, o = obj(fl.split(), 1)
        return e or ("the same engine as the default build" if o == base1 else "")
    bad = b.all([(n, lambda f=f: job(f)) for n, f in cand])
    print(f"part 3: {len(cand)} candidates, failures {bad}")
    return bad

def part4(b, text):
    i = text.index("\ntune_def:"); names = []
    for l in text[i:text.index("times TUNEN-105", i)].splitlines():
        m = re.match(r"(?:tune_def:)?\s*dd\s+([^;]*)", l)
        if m: names += [x.strip() for x in m[1].split(",")]
    if len(names) != 105: raise SystemExit("t_flags.py: tune_def was not understood (%d entries)" % len(names))
    fam = {}                            # six starts of every ending family: the scale rules act only there
    for l in read("tests", "endgames.epd").splitlines():
        m = re.match(r"([^#]+?)\s*#\s*(\S+)", l)
        if m and m[1]: fam.setdefault(m[2], []).append(m[1])
    fens = b.fens + [f for v in fam.values() for f in v[::max(1, len(v) // 6)][:6]]
    exe = b.tmp(); e = b.nasm(["-DTUNE"], exe + ".o") or subprocess.run(["ld", exe + ".o", "-o", exe], capture_output=True, text=True).stderr
    if e: raise SystemExit("t_flags.py: the -DTUNE build failed: " + e[:150])
    out = subprocess.run([exe], input="uci\nquit\n", capture_output=True, text=True, timeout=30).stdout
    slots = {int(a): int(v) for a, v in re.findall(r"^option name T(\d+) type spin default (-?\d+)", out, re.M)}
    if len(slots) < 60: raise SystemExit("t_flags.py: the -DTUNE build declares %d options" % len(slots))
    base = b.search(exe, None, fens)[1]; moved = []
    def job(t, v):
        n = names[t]
        if not re.match(r"[A-Z]", n): return "the default is a literal of tune_def, -D cannot set it"
        x = v + max(1, round(abs(v) * 0.3)) if not 40 <= t <= 57 else v + 12 if v <= 52 else v - 12
        o = b.tmp(); e = b.nasm([f"-D{n}={x}"], o)
        if e: return e
        d = open(o, "rb").read(); os.remove(o)
        if d == base_obj: return "-D%s has no effect" % n
        if t in TIME_SLOTS: return ""
        e, tree = b.search(exe, None, fens, [(f"T{t}", x)])
        if e: return "option: " + e
        if tree != base: moved.append(t)
        e, rel = b.run([f"-D{n}={x}"], None, fens)
        return e or ("%s = %d: %d nodes with -D, %d with the option (default %d)" % (n, x, rel, tree, base) if rel != tree else "")
    o = b.tmp(); b.nasm([], o); base_obj = open(o, "rb").read(); os.remove(o)
    bad = b.all([(f"T{t}", lambda t=t, v=v: job(t, v)) for t, v in sorted(slots.items())])
    print(f"part 4: {len(slots)} tuning options ({len(moved)} change the tree of {len(fens)} positions), failures {bad}")
    return bad

def selftest(b, doc, flags):
    print("selftest: every part must report the failure put into it")
    t1 = b.text + "\n%ifdef HSTAT\n%error broken\n%endif\n"; b.put(b.src, t1)
    r1 = part1(b, doc, t1) == 1
    b.put(b.src, b.text)
    d2 = doc.replace("| `RFP_EXT` | 1 |", "| `RFP_EXT` | 0 |"); assert d2 != doc
    VALUES.clear(); VALUES.update({n: () for n, _, _ in rows(doc)})        # the table only, no builds
    r2 = part2(b, d2, b.text) == 1
    r3 = part3(b, re.sub(r"(?m)^X1_NOENDG: .*$", "X1_NOENDG: -DEV_SHELTER=1", flags), b.text) == 1
    b.put(b.src, b.text.replace("KMUL r9d, 88, KS2_EGS", "imul r9d, r9d, KS2_EGS"))
    r4 = part4(b, b.text) == 1
    ok = r1 and r2 and r3 and r4
    print(f"caught: build {r1}, default {r2}, candidate {r3}, option {r4}\nSELFTEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", type=int, choices=(1, 2, 3, 4)); ap.add_argument("--n", type=int, default=6); ap.add_argument("--depth", type=int, default=7)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    doc, flags = read("docs", "README.md"), read("candidates", "FLAGS.txt")
    b = Bench(a.n, a.depth, a.jobs)
    try:
        if a.selftest: sys.exit(selftest(b, doc, flags))
        bad = 0
        if a.part in (None, 1): bad += part1(b, doc, b.text)
        if a.part in (None, 2): bad += part2(b, doc, b.text)
        if a.part in (None, 3): bad += part3(b, flags, b.text)
        if a.part in (None, 4): bad += part4(b, b.text)
    finally:
        b.close()
    print("PASS" if not bad else "FAIL")
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
