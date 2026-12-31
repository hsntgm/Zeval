#!/usr/bin/env python3
"""Build both engines, zeval (Linux) and zeval.exe (Windows), from a source tree, on either system and without a shell.  The same steps as
build/build.sh; with GNU ld both files are the same bytes, with ld.lld (the linker on Windows) the Linux file has another layout and the same code.

usage: python3 tuner/at_build.py ROOT OUT [--units 32] [--jobs N] [--lld] [--flags "-DNAME=1 ..."]
  ROOT  a checkout or a copy of it       OUT  folder for the two files
Needs nasm and LLVM (ld.lld, lld-link, llvm-rc, llvm-dlltool); GNU ld is used for the Linux file where it exists."""
import argparse, glob, os, re, shutil, subprocess, time
from concurrent.futures import ThreadPoolExecutor

PARTS = ("p1_data.asm eval.asm p2_core.asm p2b_bb_data.inc p2b_bb.asm p3_cmd.asm p4_search.asm p5_main.asm p6_win.asm "
         "p7_units.asm p8_tb.asm p9_numa.asm").split()                                               # the order of build/build.sh
TOOLS = ("nasm", "ld.lld", "lld-link", "llvm-rc", "llvm-dlltool")
INSTALL = ("winget install NASM.NASM LLVM.LLVM" if os.name == "nt" else "sudo apt install nasm lld llvm")


def tool(name):
    """the path of a build tool: the PATH, the folders of the Windows installers, a name with a version (lld-link-18); None without it"""
    p = shutil.which(name)
    if p: return p
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432"), os.environ.get("LOCALAPPDATA")):
            for d in ("LLVM\\bin", "NASM", "bin\\NASM"):
                q = os.path.join(base or "C:\\", d, name + ".exe")
                if os.path.isfile(q): return q
        return None
    c = [q for d in os.environ.get("PATH", "").split(os.pathsep) for q in glob.glob(os.path.join(d, name + "-[0-9]*"))]
    return max(c, key=lambda q: int(re.search(r"-(\d+)", os.path.basename(q)).group(1))) if c else None


def missing():
    """the build tools that are not there"""
    return [t for t in TOOLS if not tool(t) and not (t == "ld.lld" and os.name != "nt" and shutil.which("ld"))]


def run(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    if r.returncode: raise SystemExit(f"{os.path.basename(cmd[0])} failed ({r.returncode}):\n{r.stdout[-2000:]}")


def build(root, out, flags=(), units=32, jobs=None, lld=False):
    """write out/zeval and out/zeval.exe"""
    if missing(): raise SystemExit(f"build tools missing: {', '.join(missing())}   ({INSTALL})")
    root, out = os.path.abspath(root), os.path.abspath(out); tmp = os.path.join(out, "tmp"); res = os.path.join(root, "build")
    shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    with open(os.path.join(tmp, "zeval.asm"), "wb") as f:
        for p in PARTS:
            with open(os.path.join(root, "src", p), "rb") as g: f.write(g.read())
    nasm = tool("nasm")

    def unit(a):
        k, win = a
        run([nasm, "-f", "win64" if win else "elf64"] + (["-DWIN"] if win else []) + [f"-DUNIT={k}", f"-DNUNITS={units}", *flags, "zeval.asm",
             "-o", f"u{k}." + ("obj" if win else "o")], tmp)
    with ThreadPoolExecutor(jobs or os.cpu_count() or 1) as ex: list(ex.map(unit, [(k, w) for k in range(units) for w in (0, 1)]))
    ld = None if lld or os.name == "nt" else shutil.which("ld")
    run([ld or tool("ld.lld"), "-z", "noexecstack", *[f"u{k}.o" for k in range(units)], "-o", "zeval"], tmp)
    run([tool("llvm-dlltool"), "-m", "i386:x86-64", "-d", os.path.join(res, "kernel32_min.def"), "-l", os.path.join(tmp, "kernel32_min.lib")])
    run([tool("llvm-rc"), "-no-preprocess", "/FO", os.path.join(tmp, "zeval.res"), "zeval.rc"], res)
    run([tool("lld-link"), "/nologo", "/subsystem:console,6.00", "/entry:win_entry", "/nodefaultlib", "/base:0x400000", "/fixed:no",
         "/dynamicbase:no", "/highentropyva:no", "/largeaddressaware", "/stack:4194304,4194304", "/brepro", "/out:zeval.exe",
         *[f"u{k}.obj" for k in range(units)], "zeval.res", "kernel32_min.lib"], tmp)
    for f in ("zeval", "zeval.exe"):
        for i in range(20):                                                  # a virus scanner can hold a new .exe for a moment
            try: os.replace(os.path.join(tmp, f), os.path.join(out, f)); break
            except PermissionError:
                if i == 19: raise
                time.sleep(0.5)
    os.chmod(os.path.join(out, "zeval"), 0o755); shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root"); ap.add_argument("out"); ap.add_argument("--units", type=int, default=32); ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--lld", action="store_true", help="ld.lld for the Linux file also where GNU ld exists"); ap.add_argument("--flags", default="")
    a = ap.parse_args()
    build(a.root, a.out, a.flags.split(), a.units, a.jobs, a.lld)
    for f in ("zeval", "zeval.exe"): print(f"{os.path.join(a.out, f)}  {os.path.getsize(os.path.join(a.out, f))} bytes")


if __name__ == "__main__":
    main()
