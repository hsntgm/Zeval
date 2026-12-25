#!/usr/bin/env python3
"""From training data to a measured candidate: reads the data, decides the steps, tunes, builds and plays.

usage: python3 tuner/autotune.py [DATA ...]                without DATA: everything in tuner/data/in/
       python3 tuner/autotune.py status [ID]
       python3 tuner/autotune.py promote ID                Linux: patch that makes an accepted candidate the default
DATA: files, folders, archives (gz bz2 xz zst zip tar 7z) with labelled positions, PGN, or games of tests/match.py; mixed as you like.

The same command goes on where it stopped (Ctrl+C, --max-hours, a crash, a restart).  Another command or a changed source is a new run.  Everything
happens in tuner/data/runs/ID/: a copy of the source, the data, the logs, and in out/ the engines for Linux and Windows, eval.patch and report.md.
The checkout is never changed.

Steps: read, measure, plan; split off a test set of whole games; search what is not quiet; extract; tune with a sweep of priors; candidates between the
present tables and the tune; build and check; test set; games at fixed nodes; SPRT with a clock.  A lower loss is no gain in Elo: only the SPRT accepts.
Verdicts: ACCEPTED (SPRT passed), REJECTED, INCONCLUSIVE (SPRT not finished), UNVERIFIED (no SPRT)."""
import argparse, ast, ctypes, glob, hashlib, json, math, os, platform, re, shutil, signal, subprocess, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "tests"))
import at_build, sprt                                                       # noqa: E402

WIN = os.name == "nt"
EXE = "zeval.exe" if WIN else "zeval"                                       # the engine this system runs
COPY = ("src", "build", "tools", "tests", "tuner", "candidates", "docs")    # a tree that builds and passes its checks
RAM_BASE, RAM_PER_M, MAX_POS = 1.5, 0.65, 10e6                              # GB: extract.py per million positions
NODES, SCREEN1, SCREEN2 = 15000, 2000, 4000
SPRT_ARGS = ["--tc", "10+0.1", "--elo0", "0", "--elo1", "4", "--games", "20000"]
MAX_SPRT, MAX_PRIOR = 2, 30000
LLR = math.log(0.95 / 0.05)                                                 # alpha = beta = 0.05


class Fail(Exception):
    """a reason and what to do about it"""


class Paused(Exception):
    """the time is up or Ctrl+C: the run can go on later"""


# ---------------------------------------------------------------------------------------------------------------- processes
def proc_start(pid):
    """the start time of a running process (tells it from a later one with the same number); None: it does not run"""
    if WIN:
        from ctypes import wintypes as w
        k = ctypes.WinDLL("kernel32"); k.OpenProcess.restype = w.HANDLE; h = k.OpenProcess(0x1000, False, pid)
        if not h: return None
        t = [ctypes.c_ulonglong() for _ in range(4)]; c = w.DWORD(); h = w.HANDLE(h)
        ok = k.GetProcessTimes(h, *map(ctypes.byref, t)) and k.GetExitCodeProcess(h, ctypes.byref(c)); k.CloseHandle(h)
        return t[0].value if ok and c.value == 259 else None                # 259: still active
    try:
        with open(f"/proc/{pid}/stat") as f: s = f.read().rpartition(")")[2].split()
        return None if s[0] in "ZX" else int(s[19])
    except (OSError, IndexError): return None


class Job:
    """Windows: a job object that ends all processes of a step together, also when this process is killed"""
    def __init__(self, handle):
        from ctypes import wintypes as w
        self.k = k = ctypes.WinDLL("kernel32"); k.CreateJobObjectW.restype = w.HANDLE; self.h = w.HANDLE(k.CreateJobObjectW(None, None))
        info = (ctypes.c_byte * 144)(); ctypes.c_uint32.from_buffer(info, 16).value = 0x2000                    # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(self.h, 9, ctypes.byref(info), 144); self.ok = bool(k.AssignProcessToJobObject(self.h, w.HANDLE(handle)))

    def kill(self): self.k.TerminateJobObject(self.h, 1)

    def close(self): self.k.CloseHandle(self.h)


def kill_tree(pid, job=None):
    if job and job.ok: job.kill()
    elif WIN: subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try: os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass


def free_memory():
    """GB of memory that a program can get now"""
    if WIN:
        class M(ctypes.Structure): _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in "abcdefg"]
        m = M(); m.n = ctypes.sizeof(M); ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(m)); return m.b / 2 ** 30
    try:
        with open("/proc/meminfo") as f: return int(re.search(r"MemAvailable:\s+(\d+)", f.read()).group(1)) / 2 ** 20
    except (OSError, AttributeError): return 4.0


# ---------------------------------------------------------------------------------------------------------------- files
def move(a, b):
    for i in range(40):                                                     # Windows: a virus scanner can hold a new file for a moment
        try: os.replace(a, b); return
        except PermissionError:
            if i == 39: raise
            time.sleep(0.25)


def write_json(path, x):
    with open(path + ".tmp", "w", encoding="utf-8") as f: json.dump(x, f, indent=1)
    move(path + ".tmp", path)


def read_json(path):
    with open(path, encoding="utf-8") as f: return json.load(f)


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b: return h.hexdigest()
            h.update(b)


def digest(x): return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()


def tree_files():
    """what a run depends on: the source, the build and the scripts that it calls"""
    out = [os.path.join("tests", x) for x in ("match.py", "sprt.py", "_eng.py", "t_eval.py", "t_mirror.py")] + [os.path.join("tools", "check_binaries.py")]
    for d, pat in (("src", "*"), ("build", "*"), ("tuner", "*.py")): out += [os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, d, pat)) if os.path.isfile(p)]
    return sorted(x for x in out if os.path.basename(x) not in ("autotune.py", "at_tests.py", "at_promote.py"))


def tree_hash():
    return digest([[x.replace(os.sep, "/"), hashlib.sha256(open(os.path.join(ROOT, x), "rb").read().replace(b"\r\n", b"\n")).hexdigest()] for x in tree_files()])


def git(*a):
    try: r = subprocess.run(["git", "-C", ROOT, *a], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace")
    except OSError: return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def hms(s): return f"{s:.0f} s" if s < 120 else f"{s / 60:.0f} min" if s < 7200 else f"{s / 3600:.1f} h"


# ---------------------------------------------------------------------------------------------------------------- one run
class Run:
    def __init__(self, folder, args):
        self.dir = folder; self.a = args; self.t0 = time.time(); self.end = self.t0 + args.max_hours * 3600 if args.max_hours else None
        for d in ("logs", "out", "cand"): os.makedirs(self.path(d), exist_ok=True)
        self.lock(); p = self.path("state.json"); self.state = read_json(p) if os.path.exists(p) else {"steps": {}, "started": {},}

    def path(self, *a): return os.path.join(self.dir, *a)

    def save(self): write_json(self.path("state.json"), self.state)

    def say(self, s): print(f"[{time.strftime('%H:%M')}] {s}", flush=True)

    # one process per run; a step that an earlier, killed process left behind is ended first
    def lock(self):
        p = self.path("run.lock")
        try: L = read_json(p)
        except (OSError, ValueError): L = {}
        if L and L["pid"] != os.getpid() and proc_start(L["pid"]) == L["start"]: raise Fail(f"this run is already going on (process {L['pid']})")
        if L.get("child") and proc_start(L["child"]) == L["child_start"]: kill_tree(L["child"])
        elif L.get("child") and not WIN: self.kill_group(L["child"])
        self.held = {"pid": os.getpid(), "start": proc_start(os.getpid())}; write_json(p, self.held)

    def kill_group(self, pg):
        """the first process of a step is gone, its engines may still run: only those with a path of this run are ended"""
        for d in glob.glob("/proc/[0-9]*"):
            try:
                with open(d + "/stat") as f: s = f.read().rpartition(")")[2].split()
                if int(s[2]) == pg and self.dir.encode() in open(d + "/cmdline", "rb").read(): os.kill(int(os.path.basename(d)), signal.SIGKILL)
            except (OSError, IndexError, ValueError): pass

    def unlock(self):
        try: os.remove(self.path("run.lock"))
        except OSError: pass

    def call(self, log, script, *args, tree="base", cwd=None):
        """run a script of a tree of this run; its output goes to logs/LOG.txt.  Returns what it printed"""
        cmd = [sys.executable, self.path(*tree.split("/"), *script.split("/")), *map(str, args)]
        env = {k: v for k, v in os.environ.items() if k not in ("ENGINE", "NASMFLAGS", "NUNITS", "TUNE_STALE_OK", "PYTHONPATH")}
        env.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1"); name = self.path("logs", log + ".txt")
        if self.end and time.time() > self.end: raise Paused("the time of --max-hours is up")
        with open(name, "ab") as f:
            f.write(("\n$ " + subprocess.list2cmdline(cmd[1:]) + "\n").encode()); f.flush(); at = f.tell()
            p = subprocess.Popen(cmd, cwd=cwd or self.path(*tree.split("/")), env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                 **({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WIN else {"start_new_session": True}))
        job = Job(int(p._handle)) if WIN else None; shown = time.time(); last = ""
        try:
            write_json(self.path("run.lock"), {**self.held, "child": p.pid, "child_start": proc_start(p.pid)})
            while True:
                try: p.wait(0.5); break
                except subprocess.TimeoutExpired: pass
                if self.end and time.time() > self.end: raise Paused("the time of --max-hours is up")
                if time.time() - shown > self.a.every:
                    shown = time.time(); l = self.tail(name, at)
                    if l and l != last: last = l; print("        " + l[:150], flush=True)
        except BaseException:
            kill_tree(p.pid, job); p.wait(); raise
        finally:
            if job: job.close()
            write_json(self.path("run.lock"), self.held)
        with open(name, "rb") as f: f.seek(at); out = f.read().decode("utf-8", "replace")
        if p.returncode:
            L = [x for x in out.splitlines() if x.strip()]; raise Fail(f"{os.path.basename(script)}: {L[-1] if L else 'no output'}\n        log: {name}")
        return out

    @staticmethod
    def tail(name, at):
        with open(name, "rb") as f:
            f.seek(0, 2); n = f.tell(); f.seek(max(at, n - 4000)); L = [x for x in f.read().decode("utf-8", "replace").splitlines() if x.strip()]
        return L[-1].strip() if L else ""

    def sig(self, p):
        s = os.stat(p); return [s.st_size, s.st_mtime_ns]

    def step(self, name, title, needs, outs, fn, folder=None):
        """do fn() once: again only when what it needs or one of its files changed.  needs: values, and names of earlier steps.  folder: emptied before
        a start with other needs; a step that was interrupted finds its files there"""
        dep = {n: self.state["steps"][n]["done"] for n in needs if isinstance(n, str) and n in self.state["steps"]}
        key = digest([name, [n for n in needs if not (isinstance(n, str) and n in dep)], dep]); S = self.state["steps"].get(name); outs = [self.path(o) for o in outs]
        if S and S["key"] == key and all(os.path.exists(o) and self.sig(o) == S["outs"].get(os.path.relpath(o, self.dir)) for o in outs): return S["info"]
        if folder and self.state["started"].get(name) != key: remove(self.path(folder))
        if folder: os.makedirs(self.path(folder), exist_ok=True)
        self.state["started"][name] = key; self.save(); self.say(title); t = time.time(); info = fn()
        for o in outs:
            if not os.path.exists(o): raise Fail(f"{title}: {o} was not written")
        self.state["steps"][name] = {"key": key, "info": info, "seconds": round(time.time() - t, 1), "outs": {os.path.relpath(o, self.dir): self.sig(o) for o in outs}, "done": f"{key[:16]}-{time.time():.0f}"}
        self.save(); return info


def remove(p):
    if os.path.isdir(p): shutil.rmtree(p, ignore_errors=True)
    elif os.path.exists(p): os.remove(p)


# ---------------------------------------------------------------------------------------------------------------- the steps
def preflight():
    lack = []
    if sys.version_info < (3, 8): lack.append("Python 3.8 or newer")
    pk = []
    for m in ("numpy", "scipy", "chess"):
        try: __import__(m)
        except ImportError: pk.append(m)
    if pk: lack.append(f"Python packages: {sys.executable} -m pip install {' '.join(pk)}")
    if at_build.missing(): lack.append(f"build tools ({', '.join(at_build.missing())}): {at_build.INSTALL}")
    if not WIN and platform.machine() not in ("x86_64", "AMD64"): lack.append("an x86-64 machine")
    if lack: raise Fail("missing:\n   " + "\n   ".join(lack))


def copy_tree(src, dst, light):
    """light: without the opening books and the documents, for a candidate"""
    tmp = dst + ".tmp"; remove(tmp); remove(dst); os.makedirs(tmp)
    ign = lambda d, names: [n for n in names if n in ("__pycache__", "data", "dist", "books", "docs")[:5 if light else 3] and (n != "data" or os.path.basename(d) == "tuner") or n.startswith("openings_") or n.endswith(".exe")]
    for d in COPY:
        if os.path.isdir(os.path.join(src, d)) and not (light and d == "docs"): shutil.copytree(os.path.join(src, d), os.path.join(tmp, d), ignore=ign)
    move(tmp, dst)


def check_engine(r, log, tree):
    """both files are built; the evaluation is that of the model, symmetric, and the same after moves; the layout of the files is right"""
    e = r.path(*tree.split("/"), "dist", EXE); d = r.path(*tree.split("/"), "dist")
    r.call(log, "tuner/check_eval.py", "--engine", e, "--endgame", 1000, tree=tree); r.call(log, "tests/t_eval.py", "--engine", e, tree=tree)
    r.call(log, "tests/t_mirror.py", "--engine", e, "--workers", min(r.a.workers, 16), tree=tree)
    r.call(log, "tools/check_binaries.py", "--elf", os.path.join(d, "zeval"), "--exe", os.path.join(d, "zeval.exe"), tree=tree)


def make_base(r):
    copy_tree(ROOT, r.path("base"), False); r.call("base", "tuner/at_build.py", r.path("base"), r.path("base", "dist")); check_engine(r, "base", "base")
    return {"commit": git("rev-parse", "--short", "HEAD"), "branch": git("rev-parse", "--abbrev-ref", "HEAD"), "changed": [x[2:].strip() for x in git("status", "--porcelain", "--untracked-files=no").splitlines()]}


def selfplay(r, games):
    """games of the present engine without draws by the score: at a short clock, or with fixed nodes (then every opening once, random openings)"""
    out = []; e = r.path("base", "dist", EXE); k = 0; how = ["--nodes", r.a.selfplay_nodes, "--single", "--book", "random"] if r.a.selfplay_nodes else ["--nosprt", "--tc", r.a.selfplay_tc]
    while games > 0:
        n = min(games + games % 2, 1000); seed = 90001 + 1000 * r.a.seed + k; f = r.path("selfplay", f"g{seed}.jsonl"); out.append(f); k += 1; games -= n
        r.call("selfplay", "tests/match.py", e, e, *how, "--games", n, "--seed", seed, "--save-games", f, "--state", f + ".state", "--no-draw-adj", "--workers", r.a.workers)
    with open(r.path("selfplay", "selfplay.jsonl"), "wb") as o:
        for f in out:
            with open(f, "rb") as i: shutil.copyfileobj(i, o)


def prepare(r, P):
    """training and test positions out of the plan -> the arguments of extract.py"""
    e = r.path("base", "dist", EXE); S = P["sources"]
    def split():
        write_json(r.path("sel", "spec.json"), {"out": r.path("sel"), "seed": r.a.seed, "test": P["test"], "sources": [
            {"id": s["id"], "path": r.path("data", s["path"]), **{k: s[k] for k in ("games_file", "ids", "flip", "keep_games", "keep_pos")}} for s in S]})
        return last_json(r.call("prepare", "tuner/at_ingest.py", "split", r.path("sel", "spec.json")))
    ext = lambda s: ".jsonl" if s["games_file"] else ".epd"
    n = r.step("split", "splitting off the test set", ["plan"], [f"sel/{s['id']}.{p}{ext(s)}" for s in S for p in ("train", "test")], split, "sel")
    spec = {"out": r.path("set"), "sources": []}; names = []
    for s in S:
        row = {"id": s["id"], "resolved": s["search"]}
        for i, p in enumerate(("train", "test")):
            src = r.path("sel", f"{s['id']}.{p}{ext(s)}"); row[p] = src
            if not s["search"]: continue
            d = f"search_{s['id']}_{p}"; row[p] = r.path(d, "out.epd"); names.append(d)
            def search(src=src, out=row[p], m=n[s["id"]][i]):
                if not m: open(out, "w").close(); return 0
                t = r.call(d, "tuner/resolve.py", *(["--epd"] if not s["games_file"] else ["--per-game", s["per_game"]]), src, "--engine", e, "--out", out, "--depth", s["depth"], "--workers", r.a.workers)
                k = search_failures(t)
                if k > max(2, 0.01 * m): raise Fail(f"the engine crashed or hung in {k} of {m} searches of {s['name']}, see logs/{d}.txt")
                return k
            k = r.step(d, f"searching {s['name']} ({p}, {n[s['id']][i]} {'games' if s['games_file'] else 'positions'}, depth {s['depth']})", ["split", s["depth"], s["per_game"]], [d + "/out.epd"], search, d)
            if k: r.notes.append(f"{s['name']} ({p}): the engine crashed or hung twice in {k} searches, they are left out (logs/{d}.txt)")
        spec["sources"].append(row)
    def clean():
        write_json(r.path("set", "spec.json"), spec); return last_json(r.call("prepare", "tuner/at_ingest.py", "clean", r.path("set", "spec.json")))
    return r.step("clean", "putting the sets together", ["split"] + names, ["set/test.epd"] + [f"set/{s['id']}.train.epd" for s in S], clean, "set")


def search_failures(out):
    """resolve.py goes on after an engine that failed twice on a line; how many lines it left out"""
    m = re.findall(r"(?m)^WARNING: the engine failed twice on (\d+) ", out); return int(m[-1]) if m else 0


def last_json(out):
    return json.loads(re.findall(r"(?m)^result: (.*)$", out)[-1])


def extract(r, P):
    def fn():
        w = max(1, min(r.a.workers, 60, int(free_memory() / 0.3)))
        out = r.call("extract", "tuner/extract.py", r.path("feat", "train.npz"), *[r.path("set", f"{s['id']}.train.epd") for s in P["sources"] if os.path.getsize(r.path("set", f"{s['id']}.train.epd"))], "--cache-dir", r.path("feat", "cache"),
                     "--filter-in-check", "--workers", w, *(["--ks2-inputs"] if P["ks2"] else []), *(["--phase-balance", r.a.phase_balance, "--seed", r.a.seed] if r.a.phase_balance else []))
        st = ast.literal_eval(re.findall(r"(?m)^stats: (.*)$", out)[-1])
        if st.get("bad") or st.get("bad_fen"): raise Fail(f"extract.py could not read {st.get('bad', 0) + st.get('bad_fen', 0)} lines that this program wrote: that is an error of the program, see logs/extract.txt")
        remove(r.path("feat", "cache")); m = re.search(r"-> (\d+) after merging (\d+) .*games/groups (\d+)", out); return {"n": int(m.group(1)), "dup": int(m.group(2)), "games": int(m.group(3))}
    return r.step("extract", "computing the features", ["clean", P["ks2"], r.a.phase_balance], ["feat/train.npz"], fn, "feat")


def health(r, P):
    """a tune of the bishop pair and the tempo alone: labels that make no sense show here"""
    def fn():
        f = r.path("health", "health.json"); out = r.call("tune", "tuner/tune.py", r.path("feat", "train.npz"), "--free", "bp,tempo", "--optimizer", "newton", "--val", P["val"], "--out", f)
        c = float(re.search(r"correlation\(.*?\) = ([-+][\d.]+)", out).group(1)); T = read_json(f)["tables"]
        return {"corr": c, "tempo": T["tempo"], "tempo_now": int(re.search(r"tempo -?\d+ \(was (-?\d+)\)", out).group(1)), "bp": [T["bp_mg"], T["bp_eg"]]}
    h = r.step("health", "checking the labels with a small tune", ["extract", P["val"]], ["health/health.json"], fn, "health")
    if h["corr"] < 0.15: raise Fail(f"the results have little to do with the evaluation (correlation {h['corr']:+.2f}): this data cannot be used")
    if h["tempo"] - h["tempo_now"] > 15: r.notes.append(f"the small tune gives a tempo of {h['tempo']} (now {h['tempo_now']}): the side to move may still have threats in these positions, they may not be quiet")
    if h["bp"][1] < 0: raise Fail(f"the data gives the bishop pair a negative value ({h['bp'][0]}/{h['bp'][1]}): this data cannot be used")
    return h


def tune(r, P, free):
    """the sweep of priors, longer as long as the largest prior is the best"""
    def fn():
        d = r.path("tune"); pr = P["priors"]; got = {}; i = 0
        while pr:
            i += 1; f = os.path.join(d, f"t{i}.json")
            r.call("tune", "tuner/tune.py", r.path("feat", "train.npz"), "--optimizer", "newton", "--norm-scale", "asm", "--prior-sweep", ",".join(f"{x:g}" for x in pr), "--val", P["val"], "--free", free, "--out", f)
            for x in pr:
                q = os.path.join(d, f"t{i}_prior{x:g}.json") if len(pr) > 1 else f; got[x] = [os.path.basename(q), read_json(q)["loss"]["tuned_val"]]
            best = min(got, key=lambda x: (got[x][1], -x)); pr = [x for x in (3 * best, 10 * best) if x <= MAX_PRIOR] if best == max(got) else []
        t = {"best": best, "files": {f"{x:g}": v[0] for x, v in got.items()}, "val": {f"{x:g}": v[1] for x, v in got.items()}}
        write_json(os.path.join(d, "sweep.json"), t); return t
    t = r.step("tune", f"tuning{' (tempo kept)' if free != 'all' else ''}", ["extract", P["val"], P["priors"], free], ["tune/sweep.json"], fn, "tune")
    def lad():
        r.call("tune", "tuner/at_mix.py", "ladder", r.path("feat", "train.npz"), r.path("ladder"), *[r.path("tune", f) for f in t["files"].values()], "--val", P["val"], "--max", r.a.candidates)
        return read_json(r.path("ladder", "ladder.json"))
    return t, r.step("ladder", "making the candidates", ["tune", r.a.candidates], ["ladder/ladder.json"], lad, "ladder")


def constants(r, P):
    """candidates that change constants instead of tables -> {name: (file, prefix, what)}"""
    out = {}
    if P["ks2"]:
        def fn(): r.call("ks2", "tuner/fit_ks2.py", r.path("feat", "train.npz"), "--val", P["val"], "--out", r.path("ks2", "ks2.json"))
        r.step("ks2", "fitting the king safety constants", ["extract", P["val"]], ["ks2/ks2.json"], fn, "ks2"); out["ks2"] = (r.path("ks2", "ks2.json"), "KS2_", "king safety constants")
    if r.a.syzygy or "scale" in r.a.stages.split(","):
        def fn():
            r.call("scale", "tuner/fit_scale.py", "--engine", r.path("base", "dist", EXE), "--data", *[r.path("set", f"{s['id']}.train.epd") for s in P["sources"]], *(["--tb", os.path.abspath(r.a.syzygy)] if r.a.syzygy else []),
                   "--workers", r.a.workers, "--out", r.path("scale", "scale.json"))
        r.step("scale", "fitting the endgame scale constants", ["clean", r.a.syzygy], ["scale/scale.json"], fn, "scale"); out["scale"] = (r.path("scale", "scale.json"), "SC_", "endgame scale constants")
    return out


def candidate(r, name, needs, params=None, const=None):
    """a tree of its own: the change, both engines, the checks"""
    t = "cand/" + name
    def fn():
        copy_tree(r.path("base"), r.path(t), True)
        if params: r.call("build_" + name, "tuner/apply_params.py", params, tree=t)
        else: r.call("build_" + name, "tuner/at_mix.py", "define", const[0], const[1], tree=t)
        r.call("build_" + name, "tuner/at_build.py", r.path(t), r.path(t, "dist")); check_engine(r, "build_" + name, t)
        return {"sha256": {x: file_hash(r.path(t, "dist", x)) for x in ("zeval", "zeval.exe")}, "same": same_source(r.path("base"), r.path(t))}
    return r.step("cand_" + name, f"building and checking candidate {name}", needs + ["base"], [t + "/dist/zeval", t + "/dist/zeval.exe"], fn, t)


def same_source(a, b):
    f = lambda t: re.sub(r"(?m)^; \(tuned by.*\n", "", open(os.path.join(t, "src", "eval.asm"), encoding="utf-8").read())
    return f(a) == f(b)


def play(r, name, folder, seed, args):
    """a match of a candidate against the base; goes on from its state file.  -> counts and Elo"""
    st = r.path(folder, name + ".json"); os.makedirs(r.path(folder), exist_ok=True); t = time.time(); key = f"{folder} {name}"
    try: r.call(folder + "_" + name, "tests/match.py", r.path("cand", name, "dist", EXE), r.path("base", "dist", EXE), *args, "--seed", seed, "--workers", r.a.workers, "--state", st)
    except (Paused, KeyboardInterrupt):
        if os.path.exists(st): return dict(elo(read_json(st)["P"]), paused=True)
        raise
    finally: G = r.state.setdefault("games", {}); G[key] = G.get(key, 0.0) + time.time() - t; r.save()
    s = read_json(st)
    m = elo(s["P"])
    if s["F"] > max(2, 0.01 * m["games"]): raise Fail(f"{name}: {s['F']} of {m['games']} games ended with a crash or a timeout of an engine, see logs/{folder}_{name}.txt (too many workers for this machine?)")
    if s["F"]: r.notes.append(f"{name}: {s['F']} of {m['games']} games ended with a crash or a timeout of an engine (logs/{folder}_{name}.txt)")
    return m


def elo(P):
    e, err = sprt.elo_and_error(P, sprt.PENTA_X); return {"P": P, "games": 2 * sum(P), "elo": e, "err": err, "llr": sprt.pentanomial_llr(P, 0, 4)}


def both(a, b): return elo([x + y for x, y in zip(a["P"], b["P"])]) if b else a


# ---------------------------------------------------------------------------------------------------------------- the whole way
def flow(r, D):
    """D: what is found out, for the report"""
    a = r.a; e = r.path("base", "dist", EXE)
    D["base"] = r.step("base", "copying the source, building and checking the present engine", [D["tree"]], ["base/dist/zeval", "base/dist/zeval.exe"], lambda: make_base(r))
    files = list(a.data)
    if a.add_selfplay:
        r.step("selfplay", f"playing {a.add_selfplay} games for the data", ["base", a.add_selfplay, a.selfplay_tc, a.selfplay_nodes], ["selfplay/selfplay.jsonl"], lambda: selfplay(r, a.add_selfplay), "selfplay"); files.append(r.path("selfplay", "selfplay.jsonl"))
    def read(): r.call("read", "tuner/at_ingest.py", "read", r.path("data"), *map(os.path.abspath, files), "--workers", min(a.workers, 60), "--max-games", a.max_games)
    r.step("read", "reading the data", [D["data"], a.max_games] + ["selfplay"] * bool(a.add_selfplay), ["data/sources.json"], read, "data")
    src = read_json(r.path("data", "sources.json"))
    if all("refused" in s for s in src): raise Fail("no usable data:\n   " + "\n   ".join(f"{s['name']}: {s['refused']}" for s in src))
    r.step("look", "measuring the labels and the positions", ["read", "base"], ["data/look.json"], lambda: r.call("look", "tuner/at_inspect.py", "look", r.path("data"), "--engine", e, "--workers", min(a.workers, 60)) and None)
    def plan():
        write_json(r.path("data", "options.json"), {"pov": a.label_pov, "allow_soft": a.allow_soft, "search_hours": a.search_hours, "max_pos": min(MAX_POS, max(2e5, (free_memory() - RAM_BASE) / RAM_PER_M * 1e6)),
                                                    "depth": a.depth, "per_game": a.per_game, "workers": a.workers, "test": 0.1, "stages": a.stages, "phase_balance": a.phase_balance})
        r.call("look", "tuner/at_inspect.py", "plan", r.path("data"), r.path("data", "options.json"))
    r.step("plan", "planning", ["look", a.label_pov, a.allow_soft, a.search_hours, a.depth, a.per_game, a.stages, a.phase_balance], ["data/plan.json"], plan)
    P = D["plan"] = read_json(r.path("data", "plan.json")); print("\n" + P["text"] + "\n", flush=True)
    if P["stop"]: raise Fail(P["stop"])
    if a.plan_only: return
    need = 2 + P["positions"] * 1.2e-6
    if "extract" not in r.state["steps"] and shutil.disk_usage(r.dir).free / 2 ** 30 < need: raise Fail(f"about {need:.0f} GB of free disk space are needed: use --runs-dir on another disk")
    D["sets"] = prepare(r, P)
    if not sum(x["train"] for x in D["sets"].values()) or not sum(x["test"] for x in D["sets"].values()): raise Fail("nothing is left for the training or the test set: too little data")
    D["features"] = extract(r, P); h = D["health"] = health(r, P); free = "all"
    if h["tempo"] <= 0 or any(s["soft"] for s in P["sources"]):
        free = "pst,bp,full"; D["notes"].append(f"the tempo stays as it is: labels of an evaluation do not know who is to move (alone, this data gives a tempo of {h['tempo']})")
    if not P["tune"]: D["verdict"] = "NO CANDIDATE"; D["why"] = "too few positions for a tune"; return
    D["tune"], lad = tune(r, P, free) if a.stages == "auto" or "tune" in a.stages.split(",") else (None, []); D["ladder"] = lad; C = D["cands"] = {}
    for c in lad:
        if c["usable"]: C[c["name"]] = {"what": f"tables, prior {c['prior']:g}" + (f", {100 * c['step']:.0f} % of the way" if c["step"] < 1 else ""), "val": c["val"]}
    con = constants(r, P)
    for n, v in con.items(): C[n] = {"what": v[2]}
    for n in list(C):
        C[n].update(candidate(r, n, ["ladder"], params=r.path("ladder", n + ".json")) if n not in con else candidate(r, n, [n], const=con[n]))
        if C[n]["same"]: del C[n]
    if not C: D["verdict"] = "NO CANDIDATE"; D["why"] = "this data adds nothing to the present evaluation"; return
    data = [r.path("set", "test.epd")] + ([r.path("set", f"{s['id']}.test.epd") for s in P["sources"] if D["sets"][s["id"]]["test"] >= 1000] if len(P["sources"]) > 1 else [])
    r.step("offline", "comparing the candidates on the test positions", ["clean"] + ["cand_" + n for n in C], ["offline/report.json"], lambda: r.call("offline", "tuner/at_mix.py", "report", r.path("offline", "report.json"),
           "--engines", "base=" + e, *[f"{n}={r.path('cand', n, 'dist', EXE)}" for n in C], "--data", *data, "--threads", min(a.workers, 16)) and None, "offline")
    D["offline"] = read_json(r.path("offline", "report.json"))
    for n, q in D["offline"][0]["engines"].items():
        if n in C: C[n]["test"] = [q["change"], q["lo"], q["hi"]]
    left = [n for n in C if C[n].get("test", [0, 0, 0])[1] <= 0]; D["verdict"] = "UNVERIFIED"
    for n in C: C[n]["state"] = "" if n in left else "out: worse on the test positions"
    if not left: D["verdict"] = "REJECTED"; D["why"] = "every candidate is worse on the test positions"; D["pick"] = min(C, key=lambda n: C[n]["test"][0]); return
    D["pick"] = min(left, key=lambda n: C[n].get("test", [0])[0])
    if a.profile == "build": D["why"] = "no games were played (--profile build)"; return
    contest(r, D, left)


def contest(r, D, left):
    """games of the candidates `left`: the same openings at fixed nodes for each of them, more for the best two, then the SPRT; sets verdict, why and pick"""
    a = r.a; C = D["cands"]; seed = 7000 + 10 * a.seed; fixed = ["--nodes", NODES, "--nosprt"]
    def screen(n, k, s, g):
        r.say(f"{n}: {g} games at {NODES} nodes"); m = play(r, n, f"screen{k}", s, fixed + ["--games", g]); C[n][f"s{k}"] = m; C[n]["screen"] = both(C[n]["s1"], C[n].get("s2")); q = C[n]["screen"]
        print(f"        {n}: {q['elo']:+.1f} +- {q['err']:.1f} Elo in {q['games']} games", flush=True)
        if m.get("paused"): raise Paused("stopped in the games")
        return q
    by = lambda n: -C[n]["screen"]["elo"]
    for n in left: screen(n, 1, seed + 1, a.screen)
    D["pick"] = min(left, key=by)
    if a.profile == "quick": D["why"] = "no SPRT was played (--profile quick)"; return
    def drop():
        for n in left:
            if C[n]["screen"]["elo"] + C[n]["screen"]["err"] < 0: C[n]["state"] = "out: loses at fixed nodes"
        return sorted((n for n in left if not C[n]["state"]), key=by)
    left = drop()
    for n in left[:2]: screen(n, 2, seed + 2, 2 * a.screen)
    left = drop()
    if not left: D["verdict"] = "REJECTED"; D["why"] = "every candidate loses at fixed nodes"; return
    D["pick"] = left[0]; tried = []
    for i, n in enumerate(left[:MAX_SPRT]):
        r.say(f"{n}: SPRT {' '.join(a.sprt_args)}"); D["pick"] = n; D["verdict"] = "INCONCLUSIVE"; D["why"] = "the SPRT is not finished: the same command goes on"
        m = C[n]["sprt"] = play(r, n, "sprt", seed + 3 + i, a.sprt_args); tried.append(n); D["sprts"] = len(tried)
        if m.get("paused"): raise Paused("stopped in the SPRT")
        if m["llr"] >= LLR: D["verdict"] = "ACCEPTED"; D["why"] = "the SPRT passed"; C[n]["state"] = "SPRT passed"; return
        C[n]["state"] = "SPRT failed" if m["llr"] <= -LLR else "SPRT without a decision"
    open_ = [n for n in tried if C[n]["state"].endswith("decision")]
    if open_: D["pick"] = max(open_, key=lambda n: C[n]["sprt"]["elo"]); D["verdict"] = "INCONCLUSIVE"; D["why"] = "the SPRT reached its last game without a decision"
    else: D["pick"] = tried[0]; D["verdict"] = "REJECTED"; D["why"] = "the SPRT failed"


# ---------------------------------------------------------------------------------------------------------------- the result
def eval_patch(r, name):
    """git diff of src/eval.asm between the base and a candidate, with LF"""
    t = r.path("patch"); remove(t)
    for d, tree in (("a", r.path("base")), ("b", r.path("cand", name))):
        os.makedirs(os.path.join(t, d, "src"))
        with open(os.path.join(tree, "src", "eval.asm"), "rb") as f, open(os.path.join(t, d, "src", "eval.asm"), "wb") as o: o.write(f.read().replace(b"\r\n", b"\n"))
    try: out = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "diff", "--no-index", "--no-prefix", "--no-color", "--no-ext-diff", "a", "b"], cwd=t, stdin=subprocess.DEVNULL, capture_output=True).stdout
    except OSError: out = b""
    if not out:
        import difflib
        A, B = (open(os.path.join(t, d, "src", "eval.asm"), encoding="utf-8").readlines() for d in "ab")
        out = "".join(difflib.unified_diff(A, B, "a/src/eval.asm", "b/src/eval.asm")).encode()
    remove(t); return out


def table(D):
    L = ["| Candidate | What | Loss on the test positions | Fixed nodes | SPRT | |", "|---|---|---|---|---|---|"]; f = lambda m: f"{m['elo']:+.1f} \u00b1 {m['err']:.1f} ({m['games']})" if m else "-"
    for n, c in D["cands"].items():
        t = c.get("test"); L.append(f"| {n} | {c['what']} | " + (f"{t[0]:+.2f} % [{t[1]:+.2f}, {t[2]:+.2f}]" if t else "-") + f" | {f(c.get('screen'))} | {f(c.get('sprt'))} | {c.get('state', '')} |")
    return L


def deliver(a, b):
    try: shutil.copy2(a, b)
    except PermissionError:                                                 # Windows: the engine from the last report is running
        if not os.path.exists(b) or file_hash(a) != file_hash(b): raise Fail(f"{b} is in use: close the program that runs it")


def report(r, D, note=""):
    """out/: the engines of the picked candidate, the patch, report.md, manifest.json"""
    o = r.path("out"); remove(o); os.makedirs(o, exist_ok=True); V = D.get("verdict", "PAUSED" if note else "NO CANDIDATE"); n = D.get("pick"); c = D.get("cands", {}).get(n) or {}; m = c.get("sprt") or c.get("screen"); P = D.get("plan", {}); files = []
    if n:
        for x, y in (("zeval", ""), ("zeval.exe", ".exe")): files.append(f"zeval_{r.name}_{V}{y}"); deliver(r.path("cand", n, "dist", x), os.path.join(o, files[-1]))
        with open(os.path.join(o, "eval.patch"), "wb") as f: f.write(eval_patch(r, n))
        files.append("eval.patch"); q = r.path("ladder", n + ".json")
        if os.path.exists(q): shutil.copy2(q, os.path.join(o, "params.json")); files.append("params.json")
    L = [f"# Autotune {r.name}: {V}", "", D.get("why", note or "nothing to deliver") + (f" ({note})" if note and D.get("why") else "") + "."]
    if n: L += ["", f"Candidate `{n}`: {c['what']}." + (f" {m['elo']:+.1f} \u00b1 {m['err']:.1f} Elo in {m['games']} games " + ("with a clock (" + r.clock + ")." if c.get("sprt") else f"at {NODES} nodes.") if m else " No games yet.")]
    if D.get("cands"): L += [""] + table(D) + ["", "Elo with its 95 % interval and the number of games. The loss only throws candidates out, it does not predict Elo."]
    if D.get("sprts"): L += [f"SPRTs played: {D['sprts']} (H0 0, H1 +4 Elo, 5 % errors)."]
    src = D.get("offline", [])[1:]
    if src and n:
        L += ["", "Change of the loss per source: " + "; ".join(f"{s['data'].split('.')[0]} " + (f"{s['engines'][n]['change']:+.2f} %" if n in s["engines"] else s.get("note", "")) for s in src) + "."]
        ch = [s["engines"][n] for s in src if n in s["engines"]]
        if any(x["lo"] > 0 for x in ch) and any(x["hi"] < 0 for x in ch): D["notes"].append("better on one source and worse on another: the tune may have learned the habits of one set")
    nx = {"ACCEPTED": [f"`git apply {os.path.join(o, 'eval.patch')}`, then \"New default\" in tuner/README.md, or on Linux: `python3 tuner/autotune.py promote {r.name}`"], "INCONCLUSIVE": ["Run the same command again: the SPRT goes on." if note else "The gain is too small for this test to see, if there is one. More data is worth more than more games."],
          "UNVERIFIED": ["Play an SPRT before the tables are used: the same command without --profile does it."]}.get(V, [])
    if nx: L += ["", "**Next:** " + nx[0]]
    if P: L += ["", "## Data and plan", "", "```", P["text"], "```"]
    if D.get("features"): L += ["", f"Training set: {D['features']['n']} different positions, {D['features']['games']} games. Check: correlation of evaluation and result {D['health']['corr']:+.2f}, bishop pair {D['health']['bp'][0]}/{D['health']['bp'][1]}, tempo {D['health']['tempo']}." if D.get("health") else ""]
    if D.get("tune"): L += ["", "Validation loss per prior: " + ", ".join(f"{k}: {v:.6f}" for k, v in D["tune"]["val"].items()) + f". Best: {D['tune']['best']:g}."]
    if D["notes"]: L += ["", "## Notes", ""] + [f"- {x}" for x in dict.fromkeys(D["notes"])]
    b = D.get("base") or {}
    L += ["", "## Run", "", f"- Source: {b.get('branch', '')} {b.get('commit', '')}" + (f", with changes that are not committed: {', '.join(b['changed'])}" if b.get("changed") else ""), f"- {platform.system()} {platform.machine()}, {r.a.workers} workers, Python {platform.python_version()}",
          f"- Run and checked here: `{EXE}`. The other file was built and its layout checked, it was not run.", f"- Command: `{' '.join(sys.argv)}`", "- Time: " + ", ".join(f"{k} {hms(v['seconds'])}" for k, v in list(r.state["steps"].items()) + [(k, {"seconds": s}) for k, s in r.state.get("games", {}).items()] if v["seconds"] >= 1)]
    with open(os.path.join(o, "report.md"), "w", encoding="utf-8", newline="\n") as f: f.write("\n".join(L) + "\n")
    sha = {x: file_hash(os.path.join(o, x)) for x in files}
    with open(os.path.join(o, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as f: f.writelines(f"{h}  {x}\n" for x, h in sha.items())
    M = {"id": r.name, "verdict": V, "why": D.get("why", note), "candidate": n, "time": time.strftime("%Y-%m-%d %H:%M"), "data": D["data"], "tree": D["tree"], "commit": b.get("commit"), "files": sha,
         "candidates": {k: {x: v.get(x) for x in ("what", "val", "test", "screen", "sprt", "state")} for k, v in D.get("cands", {}).items()}}
    write_json(os.path.join(o, "manifest.json"), M); led = os.path.join(os.path.dirname(r.dir), "ledger.jsonl"); key = [M["id"], V, m and m["games"]]
    if (D.get("cands") or D.get("why")) and r.state.get("ledger") != key:
        with open(led, "a", encoding="utf-8", newline="\n") as f: f.write(json.dumps(M) + "\n")
        r.state["ledger"] = key; r.save()
    return V, o


def known(runs, D, name):
    """earlier runs on the same data"""
    try:
        with open(os.path.join(runs, "ledger.jsonl"), encoding="utf-8") as f: L = [json.loads(x) for x in f if x.strip()]
    except (OSError, ValueError): return []
    last = {x["id"]: x for x in L if x["data"] == D["data"] and x["id"] != name}
    return [f"the same data was used in run {i} ({x['time']}): {x['verdict']}" for i, x in last.items()]


def status(runs, name):
    ids = [name] if name else sorted((x for x in os.listdir(runs) if os.path.exists(os.path.join(runs, x, "state.json"))), key=lambda x: os.path.getmtime(os.path.join(runs, x, "state.json"))) if os.path.isdir(runs) else []
    if not ids: print("no runs"); return
    for i in ids:
        d = os.path.join(runs, i); p = os.path.join(d, "state.json")
        if not os.path.exists(p): raise Fail(f"no run {i} in {runs}")
        S = read_json(p); going = False
        try: L = read_json(os.path.join(d, "run.lock")); going = proc_start(L["pid"]) == L["start"]
        except (OSError, ValueError, KeyError): pass
        try: M = read_json(os.path.join(d, "out", "manifest.json")); v = f"{M['verdict']}: {M['why']}"
        except (OSError, ValueError): v = ""
        now = [k for k in S["started"] if k not in S["steps"]]
        print(f"{i}  {'going on' if going else 'stopped'}  {len(S['steps'])} steps done, {hms(sum(x['seconds'] for x in S['steps'].values()) + sum(S.get('games', {}).values()))}" + (f", in: {now[-1]}" if now else "") + (f"\n    {v}" if v else ""))
        logs = glob.glob(os.path.join(d, "logs", "*.txt"))
        if logs and (going or name): q = max(logs, key=os.path.getmtime); print(f"    {os.path.basename(q)}: {Run.tail(q, 0)[:150]}")


def data_files(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            for d, _, F in sorted(os.walk(p)): out += [os.path.join(d, f) for f in sorted(F) if not f.startswith(".")]
        elif os.path.isfile(p): out.append(p)
        else: raise Fail(f"{p}: no such file or folder")
    return out


def options():
    cpu = os.cpu_count() or 1
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); add = ap.add_argument
    add("data", nargs="*", metavar="DATA"); add("--plan-only", action="store_true", help="read and measure the data, print the plan, stop")
    add("--profile", choices=("standard", "quick", "build"), default="standard", help="quick: the first games at fixed nodes, no SPRT; build: candidates without games")
    add("--max-hours", type=float, default=0, help="stop after this time; the same command goes on"); add("--workers", type=int, default=max(1, cpu - 2 if cpu > 4 else cpu - 1), help="default: logical processors - 2")
    add("--stages", default="auto", help="auto, or a list of tune, ks2, scale"); add("--syzygy", default="", metavar="DIR", help="also fit the endgame scale constants, with these tables")
    add("--label-pov", choices=("auto", "white", "stm"), default="auto", help="whose view the labels are; measured by default"); add("--allow-soft", action="store_true", help="no limit for labels of an evaluation")
    add("--add-selfplay", type=int, default=0, metavar="N", help="play N games of the present engine and add them to the data"); add("--selfplay-tc", default="2+0.02", help="their clock"); add("--selfplay-nodes", type=int, default=0, metavar="N", help="fixed nodes per move instead of a clock")
    add("--phase-balance", type=float, default=0, metavar="F", help="keep the share F of the training positions, with more middlegames (extract.py)")
    add("--search-hours", type=float, default=8, help="at most this time for searching positions that are not quiet"); add("--depth", type=int, default=0, help="depth of these searches (default 12 for games, 8 for positions)")
    add("--per-game", type=int, default=0, help="positions of a game (default 10)"); add("--max-games", type=int, default=200000, help="PGN: games per file")
    add("--candidates", type=int, default=5); add("--seed", type=int, default=1); add("--fresh", action="store_true", help="a new run although one with the same data exists (other openings)")
    add("--runs-dir", default=os.path.join(HERE, "data", "runs"), metavar="DIR"); add("--every", type=float, default=30, help=argparse.SUPPRESS); add("--screen", type=int, default=SCREEN1, help=argparse.SUPPRESS)
    add("--sprt-args", default="", help=argparse.SUPPRESS)
    return ap


def main():
    for s in (sys.stdout, sys.stderr): s.reconfigure(errors="backslashreplace")
    ap = options(); a = ap.parse_args(); a.sprt_args = a.sprt_args.split() or SPRT_ARGS; a.runs_dir = os.path.abspath(a.runs_dir); a.workers = max(1, a.workers)
    if a.data[:1] == ["status"] and not os.path.exists("status"): return status(a.runs_dir, a.data[1] if len(a.data) > 1 else "")
    if a.data[:1] == ["promote"] and not os.path.exists("promote"):
        if len(a.data) != 2: ap.error("promote ID")
        import at_promote
        return at_promote.promote(os.path.join(a.runs_dir, a.data[1]), ROOT)
    if not 0 <= a.phase_balance < 1: ap.error("--phase-balance: from 0 (off) to below 1")
    if a.stages != "auto" and set(a.stages.split(",")) - {"tune", "ks2", "scale"}: ap.error("--stages: auto, or a list of tune, ks2, scale")
    for s in ("SIGTERM", "SIGHUP", "SIGBREAK"):                                                    # a closed window or a kill: end the engines too
        if hasattr(signal, s) and signal.getsignal(getattr(signal, s)) != signal.SIG_IGN: signal.signal(getattr(signal, s), signal.default_int_handler)
    preflight()
    if not a.data and not a.add_selfplay:
        d = os.path.join(HERE, "data", "in"); os.makedirs(d, exist_ok=True); a.data = [d]
        if not data_files(a.data): raise Fail(f"no data. Put files into {d} (positions with results, PGN, games of tests/match.py, archives of them) or name them:\n   autotune.py FILE ...   or let the engine play: autotune.py --add-selfplay 20000")
    files = a.data = data_files(a.data); print(f"{len(files)} files, {sum(map(os.path.getsize, files)) / 2 ** 20:.0f} MB", flush=True)
    D = {"data": sorted(file_hash(p) for p in files), "tree": tree_hash(), "notes": []}
    ident = [D["data"], D["tree"], a.label_pov, a.allow_soft, a.add_selfplay, a.selfplay_tc, a.selfplay_nodes, a.phase_balance, a.search_hours, a.depth, a.per_game, a.max_games, a.stages, bool(a.syzygy), a.candidates]
    os.makedirs(a.runs_dir, exist_ok=True); seed = a.seed
    if a.fresh:
        while os.path.exists(os.path.join(a.runs_dir, digest([ident, seed])[:8])): seed += 1
    else:                                                                                     # a run that was started with --fresh goes on without it
        while os.path.exists(os.path.join(a.runs_dir, digest([ident, seed + 1])[:8])): seed += 1
    a.seed = seed; name = digest([ident, seed])[:8]; d = os.path.join(a.runs_dir, name); new = not os.path.exists(os.path.join(d, "state.json")); os.makedirs(d, exist_ok=True)
    r = Run(d, a); r.name = name; r.notes = D["notes"]; r.clock = a.sprt_args[a.sprt_args.index("--tc") + 1] if "--tc" in a.sprt_args else " ".join(a.sprt_args[:2]); D["notes"] += known(a.runs_dir, D, name); code = 0; note = ""
    if WIN: ctypes.WinDLL("kernel32").SetThreadExecutionState(ctypes.c_uint(0x80000001))                # no sleep while this runs
    print(f"run {name} ({'new' if new else 'goes on'}): {d}" + "".join(f"\nnote: {x}" for x in D["notes"]), flush=True)
    try:
        try: flow(r, D)
        except Paused as e: note = str(e)
        except KeyboardInterrupt: note = "stopped"; code = 130
        except (Fail, SystemExit): raise
        except Exception as e:
            with open(r.path("logs", "error.txt"), "a", encoding="utf-8") as f: traceback.print_exc(file=f)
            raise Fail(f"unexpected: {type(e).__name__}: {e}\n        details: {r.path('logs', 'error.txt')}")
        if a.plan_only and not note: print("plan only: the same command without --plan-only goes on from here"); return 0
        V, o = report(r, D, note); print()
        if note: print(f"PAUSED: {note}. The same command goes on from here.")
        if D.get("cands"): print("\n".join(table(D)))
        print(f"\n{V}: {D.get('why', note)}\nresult: {o}")
    finally: r.unlock()
    return code


if __name__ == "__main__":
    try: sys.exit(main())
    except Fail as e: print(f"\nERROR: {e}", file=sys.stderr); sys.exit(1)
    except KeyboardInterrupt: print("\nstopped", file=sys.stderr); sys.exit(130)
