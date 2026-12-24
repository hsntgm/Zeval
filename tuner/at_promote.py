#!/usr/bin/env python3
"""The patch that makes an accepted candidate of tuner/autotune.py the default ("New default" in tuner/README.md).

usage: python3 tuner/autotune.py promote ID       (Linux, needs nasm and ld; valgrind for tests/ir_node.ref)
       python3 tuner/at_promote.py --check        record the golden references of this checkout again: they must come out as they are
In a copy of the source of the run: the evaluation of the candidate, K_TUNE, every tests/golden_depth8*.json with its own build (the flags are read
from the head of tests/t_golden.py), the node counts there, tests/ir_node.ref.  Written: out/promote.patch, out/promote_commit.txt.
Left to do by hand: CHANGELOG.md, the README files, and the tests whose expected values depend on the search tree."""
import json, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))


def flags(doc):
    """{file: nasm flags} out of the head of t_golden.py"""
    out = {}; z = ""
    for m in re.finditer(r"(golden_depth8\w*\.json)\s+(.*?)(?=\n  golden_depth8|\nThe Windows exe)", doc, re.S):
        t = re.sub(r"\s+", " ", m.group(2)); f = " ".join(dict.fromkeys(re.findall(r"-D\w+(?:=\d+)?", re.split(r"\([\d,]+ nodes|; also|[\d,]+ nodes", t)[0])))
        if m.group(1).endswith("_zeval10.json"): z = f
        out[m.group(1)] = (z + " " + f if "the zeval10 build" in t else f).split()
    return out


def record(tree, log=print):
    """record every reference of a tree again -> {file: nodes}"""
    with open(os.path.join(tree, "tests", "t_golden.py"), encoding="utf-8") as f: doc = f.read()
    F = flags(doc); have = {x for x in os.listdir(os.path.join(tree, "tests")) if x.startswith("golden_depth8")}
    if set(F) != have: raise SystemExit(f"tests/t_golden.py does not describe every reference: {sorted(set(F) ^ have)}")

    def one(name):
        with tempfile.TemporaryDirectory() as d:
            e = os.path.join(d, "zeval"); p = os.path.join(tree, "tests", name); env = {k: v for k, v in os.environ.items() if k not in ("R", "ENGINE", "GOLDEN_OPTS")}
            for cmd in (["bash", os.path.join(tree, "tests", "build1.sh"), e, *F[name]], [sys.executable, os.path.join(tree, "tests", "t_golden.py"), "--make", e, p]):
                r = subprocess.run(cmd, cwd=tree, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                if r.returncode: raise SystemExit(f"{name}: {r.stdout[-500:]}")
        with open(p, encoding="utf-8") as f: n = sum(int(x) for rec in json.load(f)["records"] for l in rec if l.startswith("d") for x in re.findall(r" n(\d+)", l)[:1])
        log(f"   {name}: {n:,} nodes"); return name, n
    with ThreadPoolExecutor(os.cpu_count() or 1) as ex: N = dict(ex.map(one, F))
    for name, n in N.items():                                              # the counts in the head of t_golden.py
        doc, k = re.subn(r"(" + re.escape(name) + r"\s[\s\S]*?)[\d,]+(?= nodes)", lambda m: m.group(1) + f"{n:,}", doc, count=1)
        if not k: raise SystemExit(f"{name}: no node count in tests/t_golden.py")
    with open(os.path.join(tree, "tests", "t_golden.py"), "w", encoding="utf-8", newline="\n") as f: f.write(doc)
    return N


def diff(a, b):
    """git diff between two trees that hold the same files"""
    with tempfile.TemporaryDirectory() as t:
        for n, src in (("a", a), ("b", b)):
            for d in ("src", "tests", "tuner"):
                shutil.copytree(os.path.join(src, d), os.path.join(t, n, d), ignore=shutil.ignore_patterns("__pycache__", "openings_*", "data", "eval.asm.orig*", "books"))
        return subprocess.run(["git", "diff", "--no-index", "--no-prefix", "--no-color", "--no-ext-diff", "a", "b"], cwd=t, stdin=subprocess.DEVNULL, capture_output=True).stdout


def promote(run, root):
    if os.name == "nt": raise SystemExit("promote needs Linux: apply out/eval.patch and follow \"New default\" in tuner/README.md")
    try:
        with open(os.path.join(run, "out", "manifest.json"), encoding="utf-8") as f: M = json.load(f)
    except OSError: raise SystemExit(f"{run}: no finished run")
    if M["verdict"] != "ACCEPTED": raise SystemExit(f"run {M['id']} is {M['verdict']}: only a candidate that passed its SPRT becomes the default")
    n = M["candidate"]; C = M["candidates"][n]; base = os.path.join(run, "base"); tree = os.path.join(run, "promote"); shutil.rmtree(tree, ignore_errors=True)
    shutil.copytree(base, tree, ignore=shutil.ignore_patterns("dist", "__pycache__", "openings_*")); shutil.copy2(os.path.join(run, "cand", n, "src", "eval.asm"), os.path.join(tree, "src", "eval.asm"))
    p = os.path.join(run, "out", "params.json"); k = ""
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f: k = f"{json.load(f)['K']:.3f}"
        m = os.path.join(tree, "tuner", "model.py")
        with open(m, encoding="utf-8") as f: s = f.read()
        s, c = re.subn(r"(?m)^(K_TUNE = )[\d.]+", r"\g<1>" + k, s)
        if c != 1: raise SystemExit("K_TUNE was not found in tuner/model.py")
        with open(m, "w", encoding="utf-8", newline="\n") as f: f.write(s)
    print("recording the golden references", flush=True); N = record(tree); left = []
    os.makedirs(os.path.join(tree, "dist")); shutil.copy2(os.path.join(run, "cand", n, "dist", "zeval"), os.path.join(tree, "dist", "zeval"))
    if shutil.which("valgrind"):
        print("counting the instructions", flush=True); r = subprocess.run(["sh", "tools/ir_node.sh", "--record"], cwd=tree, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if r.returncode: left.append("sh tools/ir_node.sh --record")
    else: left.append("sh tools/ir_node.sh --record (valgrind is not installed here)")
    d = diff(base, tree); q = os.path.join(run, "out", "promote.patch")
    with open(q, "wb") as f: f.write(d)
    e = C["sprt"]; what = C["what"]
    with open(os.path.join(run, "out", "promote_commit.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f"eval: tuned {'tables' if k else what}\n\n{what[0].upper() + what[1:]}" + (f", K {k}" if k else "") + f".\nSPRT 10+0.1 [0, 4]: {e['elo']:+.1f} +- {e['err']:.1f} Elo, {e['games']} games, LLR {e['llr']:.2f}, pairs {e['P']}.\n"
                f"The golden references are recorded again (the default: {N['golden_depth8.json']:,} nodes).\n")
    print(f"written: {q}\nto do by hand: CHANGELOG.md, README files, then tools/ci_invariants.sh --full" + "".join("\n   " + x for x in left))


if __name__ == "__main__":
    if sys.argv[1:] != ["--check"]: sys.exit(__doc__)
    root = os.path.dirname(HERE)
    with tempfile.TemporaryDirectory() as t:
        for d in ("src", "tests", "tuner"): shutil.copytree(os.path.join(root, d), os.path.join(t, d), ignore=shutil.ignore_patterns("data", "books", "__pycache__", "openings_*"))
        record(t); d = diff(root, t)
    print("identical" if not d else d[:3000].decode("utf-8", "replace")); sys.exit(1 if d else 0)
