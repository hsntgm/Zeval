#!/usr/bin/env python3
"""The tablebase code must not change the engine when it is not used.  Two guarantees, checked mechanically:

  A  --eq REF     The engine without the tablebase code is the engine of REF (a git commit, e.g. the commit before a tablebase change):
                  every flag set of candidates/FLAGS.txt, the default and a few extra sets (-DTUNE, -DBB=0), each with -DSYZYGY=0
                  -DTT_R50=0 added (OFF: both switches that touch the decided scores off), are built from REF and from this tree with
                  tests/build1.sh (Linux, one unit) and compared byte for byte after strip (the build directory name is in the symbol
                  table).  --full also builds the default (with OFF) with build/build.sh (Linux ELF and Windows exe, all units) in both
                  trees and compares the files as they are; --full-all does that for every set (slow).  A control build (-DEV_ENDG3=1)
                  must differ from the default, so that a comparison that sees nothing is noticed.
  B  --golden     SYZYGY 1 (the default of the bitboard build) without tables searches exactly like the reference: every golden variant
                  of tests/t_golden.py that the tablebase build supports (BB 1) is built with its flags plus -DSYZYGY=1 and must reproduce
                  its golden file.  With
                  --tb DIR also with the tables mapped and SyzygyProbeLimit 0 (no table can be probed): the same.  With --tb and
                  --report, the searches with the tables usable are run as well and the differences are counted (the search may
                  differ there by design: a report, not a check).

usage: python3 tests/t_syzygy_off.py [--eq REF] [--full | --full-all] [--golden] [--tb DIR] [--report]
Linux only (git, nasm, ld, strip; build/build.sh also needs the LLVM tools of the Windows build).  Run from anywhere in the checkout.
Exit code 0 = all passed, 1 = a check failed, 2 = a tool failed."""
import argparse, hashlib, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FAILS = []

# golden variants (tests/t_golden.py) that the tablebase build supports (SYZYGY needs BB 1): file -> build flags
GOLDEN = {
    "golden_depth8.json": "",
    "golden_depth8_nopairs.json": "-DEV_PAIRS=0",
    "golden_depth8_nokzone.json": "-DEV_KZONE=0",
    "golden_depth8_noscmg.json": "-DEV_SCMG=0",
    "golden_depth8_nostaged.json": "-DEV_SCMG=0 -DSTAGED=0",
    "golden_depth8_ttfirst.json": "-DEV_SCMG=0 -DSTAGED=0 -DTTFIRST=1",
    "golden_depth8_noklines.json": "-DEV_SCMG=0 -DSTAGED=0 -DEV_KLINES=0",
    "golden_depth8_zeval10.json": "-DEV_SCMG=0 -DSTAGED=0 -DCAPHIST=0 -DEV_KLINES=0 -DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0 -DEV_KS2=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0",
    "golden_depth8_sem2.json": "-DEV_SCMG=0 -DSTAGED=0 -DCAPHIST=0 -DEV_KLINES=0 -DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0 -DEV_KS2=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0 -DSE_M=2 -DSE_TTD=3",
    "golden_depth8_nosing.json": "-DEV_SCMG=0 -DSTAGED=0 -DCAPHIST=0 -DEV_KLINES=0 -DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0 -DEV_KS2=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0 -DSING=0",
    "golden_depth8_nosing_nocont.json": "-DEV_SCMG=0 -DSTAGED=0 -DCAPHIST=0 -DCONTHIST=0 -DSING=0 -DEV_KLINES=0 -DEV_KS2=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0",
    "golden_depth8_evalfull0.json": "-DSTAGED=0 -DCAPHIST=0 -DEVAL_FULL=0 -DSING=0 -DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0 -DSEE_PQ=0 -DQS_SEEM=0 -DQS_TTSP=0",
    "golden_depth8_dev8search.json": "-DSTAGED=0 -DDEV8SEARCH -DEVAL_FULL=0",
}
GOLDEN_BB0 = {"golden_depth8_0x88.json", "golden_depth8_0x88_nosee.json"}   # pure 0x88 engine: no tablebase build


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)


def sh(cmd, cwd=None, env=None):
    p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode:
        print(p.stdout)
        raise SystemExit(f"ERROR: {' '.join(cmd) if isinstance(cmd, list) else cmd} failed")
    return p.stdout


def build1(tree, out, flags):
    env = dict(os.environ, R=tree)
    sh(["sh", os.path.join(tree, "tests", "build1.sh"), out] + flags.split(), env=env)


def stripped(path):
    s = path + ".s"
    sh(["strip", "-o", s, path])
    return open(s, "rb").read()


def digest(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]


OFF = "-DSYZYGY=0 -DTT_R50=0"


def flag_sets():
    sets = [("default", "")]
    for line in open(os.path.join(ROOT, "candidates", "FLAGS.txt")):
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        name, flags = line.split(":", 1)
        if "-DSYZYGY=1" not in flags:                   # a set that asks for the tablebase build is not "everything else"
            sets.append((name.strip(), flags.strip()))
    sets += [("TUNE", "-DTUNE"), ("BB0", "-DBB=0")]
    return [(n, (f + " " + OFF).strip()) for n, f in sets]


def check_eq(ref, full, full_all):
    tmp = tempfile.mkdtemp(prefix="t_syzygy_off_")
    try:
        base = os.path.join(tmp, "base")
        os.makedirs(base)
        arch = subprocess.run(["git", "-C", ROOT, "archive", ref], stdout=subprocess.PIPE)
        if arch.returncode:
            raise SystemExit(f"ERROR: git archive {ref} failed")
        subprocess.run(["tar", "-x", "-C", base], input=arch.stdout, check=True)
        sets = flag_sets()
        same = 0
        for name, flags in sets:
            a, b = os.path.join(tmp, "a"), os.path.join(tmp, "b")
            build1(base, a, flags)
            build1(ROOT, b, flags)
            eq = stripped(a) == stripped(b)
            same += eq
            if not eq:
                check(False, f"A: {name} ({flags or 'no flags'}): this tree differs from {ref}")
        check(same == len(sets), f"A: {same} of {len(sets)} flag sets build the same engine as {ref} (one unit, Linux, stripped)")
        a, b = os.path.join(tmp, "a"), os.path.join(tmp, "b")      # control: the comparison sees a real difference
        build1(ROOT, a, OFF)
        build1(ROOT, b, OFF + " -DEV_ENDG3=1")
        check(stripped(a) != stripped(b), "A: control: the default and -DEV_ENDG3=1 differ (the comparison detects a change)")
        if full or full_all:
            for name, flags in (sets if full_all else sets[:1]):
                res = {}
                for label, tree in (("ref", base), ("new", ROOT)):
                    env = dict(os.environ, NASMFLAGS=flags)
                    work = os.path.join(tmp, "full_" + label)
                    if os.path.exists(work):
                        shutil.rmtree(work)
                    if tree == ROOT:
                        shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "dist", "tactics"))
                    else:
                        shutil.copytree(tree, work)
                    sh(["sh", "build/build.sh"], cwd=work, env=env)
                    res[label] = (digest(os.path.join(work, "dist", "zeval")), digest(os.path.join(work, "dist", "zeval.exe")))
                    shutil.rmtree(work)
                check(res["ref"] == res["new"], f"A: {name}: build/build.sh ELF and exe identical to {ref} {res['new']}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def golden_run(engine, gfile, pre=()):
    """run t_golden.py on the engine (with console lines sent first, through a wrapper) -> (identical, last line)"""
    cmd = engine
    tmpw = None
    if pre:
        tmpw = tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False)
        lines = "".join(f"{x}\\n" for x in pre)
        tmpw.write(f"#!/bin/sh\n(printf '{lines}'; cat) | exec '{engine}'\n")
        tmpw.close()
        os.chmod(tmpw.name, 0o755)
        cmd = tmpw.name
    p = subprocess.run([sys.executable, os.path.join(HERE, "t_golden.py"), cmd, os.path.join(HERE, gfile)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if tmpw:
        os.unlink(tmpw.name)
    last = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else "(no output)"
    return p.returncode == 0, last


def tb_tables(engine, tb):
    """number of tables the engine finds in tb (its summary line), 0 if none"""
    p = subprocess.run([engine], input=f"setoption name SyzygyPath value {tb}\nisready\nquit\n", stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, text=True, timeout=120)
    m = re.search(r"info string Syzygy: (\d+) tables", p.stdout)
    return int(m.group(1)) if m else 0


def check_golden(tb, report):
    listed = set(GOLDEN) | GOLDEN_BB0
    present = {f for f in os.listdir(HERE) if f.startswith("golden_depth8") and f.endswith(".json")}
    check(present <= listed, f"B: every golden file has a build here ({sorted(present - listed) or 'all listed'})")
    tmp = tempfile.mkdtemp(prefix="t_syzygy_off_")
    try:
        for gfile, flags in GOLDEN.items():
            if not os.path.exists(os.path.join(HERE, gfile)):
                continue
            e0, e1 = os.path.join(tmp, "z0"), os.path.join(tmp, "z1")
            build1(ROOT, e0, flags)
            build1(ROOT, e1, flags + " -DSYZYGY=1")
            ok0, l0 = golden_run(e0, gfile)
            check(ok0, f"B: {gfile} SYZYGY 0 ({l0})")
            ok1, l1 = golden_run(e1, gfile)
            check(ok1, f"B: {gfile} SYZYGY 1, no tables ({l1})")
            if tb:
                n = tb_tables(e1, tb)
                check(n > 0, f"B: {gfile} SYZYGY 1 finds the tables of {tb} ({n})")
                ok2, l2 = golden_run(e1, gfile, [f"setoption name SyzygyPath value {tb}", "setoption name SyzygyProbeLimit value 0"])
                check(ok2, f"B: {gfile} SYZYGY 1, tables mapped, SyzygyProbeLimit 0 ({l2})")
                if report:
                    ok3, l3 = golden_run(e1, gfile, [f"setoption name SyzygyPath value {tb}"])
                    print(f"REPORT {gfile} SYZYGY 1 with tables: {'same' if ok3 else 'differs'} ({l3})", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eq", metavar="REF")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--full-all", action="store_true")
    ap.add_argument("--golden", action="store_true")
    ap.add_argument("--tb")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if not a.eq and not a.golden:
        ap.error("nothing to do: give --eq REF and / or --golden")
    if a.eq:
        check_eq(a.eq, a.full, a.full_all)
    if a.golden:
        check_golden(os.path.abspath(a.tb) if a.tb else None, a.report)
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
