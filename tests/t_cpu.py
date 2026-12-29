#!/usr/bin/env python3
"""CPU compatibility of the release build: it must run, and search the same tree, on x86-64 CPUs that the test machine is not.  Linux.

usage:  python3 tests/t_cpu.py [--engine ./zeval] [--exe zeval.exe] [--static]
  --engine  the Linux release build (default: found as in the other tests)
  --exe     also check the instructions of the Windows exe (static part only)
  --static  static part and its self-test only (needs objdump, nasm)

1. Static (objdump): covers all code, also code that no test runs.
   - every instruction of the executable sections is one of ALLOWED below, so that a new instruction set cannot slip in;
   - no flag of tzcnt is read, also through jumps, calls and returns: a CPU without BMI1 runs tzcnt as bsf, whose flags mean something
     else.  (Its result for a zero source differs too; no static check sees that, the runs below do where they reach it.  Indirect
     calls are taken to read no flags.)
   - a build with the run-time choice switched off (PLAIN_BUILD) has none of DISPATCHED: every POPCNT or SSE4.1 instruction of the
     source hangs on a switch that asks the CPU, also in code that no test runs.  The exe must have as many of them as the ELF.
2. Emulation (qemu-x86_64): golden search, evaluation against tuner/model.py and a search with 4 threads on every model of MODELS;
   perft on the first one.  Each of them must have started the emulator.  The engine chooses at start-up by CPUID (POPCNT, SSE4.1); the models
   cover what it chooses between.
3. Controls: builds that need POPCNT or SSE4.1 without asking the CPU must die with an illegal instruction on a model that lacks it,
   so that a lenient emulator cannot make part 2 pass for nothing.
The emulator does not reject every instruction its CPU model lacks (SSE3 x87, for one), which is why part 1 is needed; it says nothing
about speed.

Needs: objdump, nasm, ld, qemu-x86_64 (package qemu-user), python-chess, numpy.  OBJDUMP and QEMU name other programs.
Exit code 0 = passed, 1 = a check failed, 2 = a tool or the engine is missing.
"""
import argparse, collections, os, re, shlex, shutil, signal, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from _eng import EngineGone, default_engine, expect, start

OBJDUMP = os.environ.get("OBJDUMP", "objdump")
QEMU = os.environ.get("QEMU", "qemu-x86_64")

# (qemu model, what the CPU lacks).  None of them has BMI1.  A Haswell or Zen CPU has everything and is what the other tests run on.
MODELS = [("core2duo", "no POPCNT, no SSE4.1"),
          ("phenom", "POPCNT, no SSE4.1 (AMD)"),
          ("SandyBridge", "POPCNT and SSE4.1")]
CONTROLS = [("-DSIMDPICK=4", "phenom"), ("-DHWPOPCNT=1", "core2duo")]     # (build flags, model that must refuse the build)

CC = "o no b ae e ne be a s ns p np l ge le g".split()
ALLOWED = set("""
    adc add and bsf bsr bswap bt btc btr bts call cbw cdq cdqe cld cmp cmps cmpxchg cpuid cqo cwd cwde dec div idiv imul inc int3 jmp
    jrcxz lea leave lods loop mov movabs movs movsx movsxd movzx mul neg nop not or pause pop popf push pushf rcl rcr rdtsc ret rol ror
    sar sbb scas shl shld shr shrd std stos sub syscall test ud2 xadd xchg xor
    fadd fiadd fidiv fild fimul fld1 fldcw fmul fmulp fstp fyl2x
    movd movdqa movdqu movq paddd pand pandn pcmpeqd pcmpgtd por prefetcht0 pshufd pxor
""".split())
ALLOWED |= {p + c for p in ("j", "set", "cmov") for c in CC}
DISPATCHED = {"popcnt",               # POPCNT: chosen at start-up (ev_hw)
              "pmaxsd", "pminsd"}     # SSE4.1: chosen at start-up (cpu_sse41)
ALLOWED |= DISPATCHED
ALLOWED |= {"tzcnt",                  # runs as bsf without BMI1: see the flag check
            "fisttp"}                 # SSE3: init_lmr, run at every start
PLAIN_BUILD = ["-DHWPOPCNT=0", "-DSIMDPICK=3"]
MAXDEPTH = 8                          # calls followed into by the flag check
# the only data inside the code section (.c0123, .c4, .cbig of pick() in src/p4_search.asm): blanked before the disassembly, which would
# read it as instructions.  New data in the code section shows up as a failed check: move it to a data section or add it here.
DATA_IN_TEXT = struct.pack("<12I", 0, 1, 2, 3, 4, 4, 4, 4, *[0x40000000] * 4)
PREFIXES = {"lock", "rep", "repz", "repnz", "repe", "repne", "data16", "addr32", "cs", "ds", "bnd", "notrack"}

# ---- the flags an instruction reads and writes: C, P, Z, S, O ----------------------------------------------------------------------
ALL = frozenset("CPZSO")
_CC_READS = {"o": "O", "no": "O", "b": "C", "ae": "C", "e": "Z", "ne": "Z", "be": "CZ", "a": "CZ", "s": "S", "ns": "S",
             "p": "P", "np": "P", "l": "SO", "ge": "SO", "le": "ZSO", "g": "ZSO"}
_WRITES_ALL = set("add adc sub sbb cmp and or xor test neg popcnt cmps scas xadd cmpxchg popf".split())
_WRITES_SOME = {"inc": ALL - {"C"}, "dec": ALL - {"C"}, "mul": frozenset("CO"), "imul": frozenset("CO"), "bsf": frozenset("Z"),
                "bsr": frozenset("Z"), "tzcnt": frozenset("CZ"), "bt": frozenset("C"), "bts": frozenset("C"), "btr": frozenset("C"),
                "btc": frozenset("C")}


def flags_read(m):
    if m in ("adc", "sbb", "rcl", "rcr"): return frozenset("C")
    if m == "pushf": return ALL
    for p in ("set", "cmov", "j"):
        if m.startswith(p) and m[len(p):] in _CC_READS: return frozenset(_CC_READS[m[len(p):]])
    return frozenset()


def flags_written(m, ops, rep):
    """the flags that certainly get a defined value: a flag that stays or is left undefined may still differ between CPUs"""
    if rep and m in ("cmps", "scas"): return frozenset()                  # rcx = 0 leaves them
    if m in _WRITES_ALL: return ALL
    if m in _WRITES_SOME: return _WRITES_SOME[m]
    if m in ("shl", "shr", "sar", "shld", "shrd", "rol", "ror", "rcl", "rcr"):
        last = ops.split(",")[-1].strip()
        if last == "cl" or last in ("0", "0x0"): return frozenset()       # a count of 0 leaves them
        if m in ("rol", "ror", "rcl", "rcr"): return frozenset("C")
        return ALL if last in ("1", "0x1") else ALL - {"O"}
    return frozenset()


def disassemble(path):
    """[(address, mnemonic, operands, has a rep prefix, symbol)] of the executable sections"""
    with tempfile.TemporaryDirectory() as tmp:
        copy = os.path.join(tmp, "blanked")
        with open(path, "rb") as f, open(copy, "wb") as g:
            g.write(f.read().replace(DATA_IN_TEXT, b"\x90" * len(DATA_IN_TEXT)))
        r = subprocess.run([OBJDUMP, "-d", "-M", "intel", "--no-show-raw-insn", copy], capture_output=True, text=True)
    if r.returncode:
        sys.exit("ERROR: %s cannot read %s: %s" % (OBJDUMP, path, r.stderr.strip()))
    ins, sym = [], "?"
    for line in r.stdout.splitlines():
        s = re.match(r"[0-9a-f]+ <(.*)>:$", line)
        if s:
            sym = s[1]; continue
        m = re.match(r"\s*([0-9a-f]+):\t(.*)$", line)
        if not m: continue
        words = m[2].split("#")[0].split()
        rep = False
        while len(words) > 1 and (words[0] in PREFIXES or words[0].startswith("rex")):
            rep |= words.pop(0).startswith("rep")
        if words:
            ins.append((int(m[1], 16), words[0], " ".join(words[1:]), rep, sym))
    return ins


def tzcnt_flag_use(ins, i, index):
    """None, or what reads a flag of the tzcnt at ins[i] (or what cannot be followed)"""
    work, seen = [(i + 1, ALL, ())], set()
    while work:
        j, live, stack = work.pop()
        while live and j < len(ins) and (j, live, stack) not in seen:
            seen.add((j, live, stack))
            a, m, ops, rep, sym = ins[j]
            if flags_read(m) & live: return "%s at 0x%x in %s" % (m, a, sym)
            if m in ("syscall", "ud2", "int3"): break
            if m == "ret":
                if not stack: return "ret at 0x%x in %s returns the flags" % (a, sym)
                j, stack = stack[-1], stack[:-1]; continue
            if m == "call" or m.startswith("j") or m.startswith("loop"):
                t = re.match(r"(?:0x)?([0-9a-f]+)\b", ops)
                t = index.get(int(t[1], 16)) if t else None
                if m == "call":
                    if t is None or len(stack) >= MAXDEPTH: break          # indirect, or too deep
                    j, stack = t, stack + (j + 1,); continue
                if t is None: return "%s %s at 0x%x cannot be followed" % (m, ops, a)
                if m == "jmp":
                    j = t; continue
                work.append((t, live, stack))
            live = live - flags_written(m, ops, rep)
            j += 1
    return None


def static_check(path, allowed=ALLOWED):
    """(number of instructions, how often each mnemonic occurs, list of what is wrong)"""
    ins = disassemble(path)
    index = {a: i for i, (a, *_) in enumerate(ins)}
    wrong, foreign, used = [], {}, collections.Counter()
    for i, (a, m, ops, rep, sym) in enumerate(ins):
        used[m] += 1
        if m not in allowed:
            foreign.setdefault(m, "%s at 0x%x in %s" % (m, a, sym))
        if m == "tzcnt":
            use = tzcnt_flag_use(ins, i, index)
            if use: wrong.append("flag of tzcnt (0x%x in %s) read: %s" % (a, sym, use))
    wrong = ["instruction not allowed: " + v for v in foreign.values()] + wrong
    return len(ins), used, wrong


fails = 0


def check(ok, what, detail=()):
    global fails
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        fails += 1
        for d in list(detail)[:10]:
            print("       " + d)


def selftest(tmp):
    """the static check must name the faults of a sample, and nothing in its correct lines"""
    src, obj, out = (os.path.join(tmp, n) for n in ("bad.asm", "bad.o", "bad"))
    with open(src, "w") as f:
        f.write("global _start\nsection .text\n_start:\n"
                "  andn eax, ebx, ecx\n"                                    # BMI1
                "  lzcnt eax, ebx\n"                                        # ABM
                "f1: tzcnt eax, ebx\n  jz f2\n"                             # ZF read directly
                "f2: tzcnt eax, ebx\n  inc ecx\n  jc f3\n"                  # CF passes inc
                "f3: tzcnt eax, ebx\n  shr edx, cl\n  sete al\n"            # a count of 0 keeps the flags
                "f4: tzcnt eax, ebx\n  jmp f6\n"                            # through a jump
                "f5: tzcnt eax, ebx\n  test eax, eax\n  jz f6\n"            # correct
                "f6: cmovb eax, ecx\n  tzcnt eax, ebx\n  call g\n  mov eax, 60\n  syscall\n"   # through a call
                "g:  jz f7\n"
                "f7: tzcnt eax, ebx\n  call h\n  setz al\n  mov eax, 60\n  syscall\n"         # through a return
                "h:  ret\n")
    subprocess.run(["nasm", "-f", "elf64", src, "-o", obj], check=True)
    subprocess.run(["ld", obj, "-o", out], check=True)
    _, used, wrong = static_check(out)
    text = "\n".join(wrong)
    named = sorted(re.findall(r"flag of tzcnt \(0x[0-9a-f]+ in (\w+)\)", text))
    check(used["tzcnt"] == 7 and len(wrong) == 8 and named == ["f1", "f2", "f3", "f4", "f6", "f7"] and ": andn " in text and ": lzcnt " in text,
          "static check finds the eight faults of the sample", wrong)


def emulated(model, engine):
    """the engine under the emulator, as the other test scripts take it in ENGINE"""
    return [QEMU, "-cpu", model, engine]


def run_script(model, engine, args, what, want, tmp):
    """a test script with the emulator in ENGINE; the wrapper leaves a mark, so a script that ran the engine natively cannot pass"""
    mark, wrapper = os.path.join(tmp, "mark"), os.path.join(tmp, "emulated-engine")
    with open(wrapper, "w") as f:
        f.write("#!/bin/sh\necho >>%s\nexec %s \"$@\"\n" % (shlex.quote(mark), " ".join(map(shlex.quote, emulated(model, engine)))))
    os.chmod(wrapper, 0o755)
    if os.path.exists(mark): os.remove(mark)
    env = dict(os.environ, ENGINE=wrapper)
    env.pop("GOLDEN_OPTS", None)
    try:
        r = subprocess.run([sys.executable] + args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        check(False, "%-11s %s" % (model, what), ["no result within 900 s"]); return
    out = (r.stdout + r.stderr).strip().splitlines()
    ran = os.path.exists(mark)
    check(r.returncode == 0 and ran and any(want in l for l in out), "%-11s %s" % (model, what),
          out[-6:] if ran else ["the script did not start the engine of ENGINE"])


def threads(model, engine):
    fens = ["startpos", "fen r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
            "fen 8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1"]
    p = start(emulated(model, engine))
    try:
        def send(s): p.stdin.write(s + "\n"); p.stdin.flush()
        info = []
        send("uci"); expect(p, "uciok", 60, collect=info)
        most = [int(l.rsplit(" ", 1)[1]) for l in info if l.startswith("option name Threads ")]
        if not most or most[0] < 4:
            check(False, "%-11s search with 4 threads" % model, ["this build has no 4 threads: give the release build"]); return
        send("setoption name Threads value 4")
        for f in fens:
            send("ucinewgame"); send("isready"); expect(p, "readyok", 60)
            send("position " + f); send("go depth 8")
            if expect(p, "bestmove", 300).split()[1] in ("0000", "(none)"):
                check(False, "%-11s search with 4 threads" % model, ["no best move for " + f]); return
        send("quit")
        rc = p.wait(timeout=60)
        check(rc == 0, "%-11s search with 4 threads" % model, ["exit code %d" % rc])
    except (EngineGone, BrokenPipeError, subprocess.TimeoutExpired) as e:
        check(False, "%-11s search with 4 threads" % model, [str(e)])
    finally:
        if p.poll() is None: p.kill()


def search_rc(model, engine):
    """None when a depth 6 search ends with a best move, else the exit code of the dead process"""
    p = start(emulated(model, engine))
    try:
        p.stdin.write("uci\nisready\nposition startpos\ngo depth 6\n"); p.stdin.flush()
        expect(p, "bestmove", 120)
        return None
    except (EngineGone, BrokenPipeError):
        try: return p.wait(timeout=30)
        except subprocess.TimeoutExpired: return 0
    finally:
        if p.poll() is None: p.kill()


def controls(tmp):
    for flag, model in CONTROLS:
        out = os.path.join(tmp, "control")
        r = subprocess.run(["sh", os.path.join(HERE, "build1.sh"), out, flag], capture_output=True, text=True)
        if r.returncode:
            check(False, "control %s builds" % flag, r.stderr.splitlines()[-5:]); continue
        good, bad = search_rc("SandyBridge", out), search_rc(model, out)
        check(good is None and bad == -signal.SIGILL,
              "control %s: runs on SandyBridge, illegal instruction on %s" % (flag, model),
              ["SandyBridge: %s, %s: %s (None = searched)" % (good, model, bad)])


def main():
    ap = argparse.ArgumentParser(description="CPU compatibility of the release build")
    ap.add_argument("--engine", default="")
    ap.add_argument("--exe", default="")
    ap.add_argument("--static", action="store_true")
    a = ap.parse_args()
    engine = os.path.abspath(a.engine or os.environ.get("ENGINE") or default_engine())
    need = [OBJDUMP, "nasm", "ld"] + ([] if a.static else [QEMU])
    missing = [t for t in need if not shutil.which(t)]
    missing += [p for p in [engine] + ([a.exe] if a.exe else []) if not os.path.isfile(p)]
    if missing:
        print("ERROR: not found: %s" % ", ".join(missing), file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        selftest(tmp)
        counts = []
        for path in [engine] + ([os.path.abspath(a.exe)] if a.exe else []):
            n, used, wrong = static_check(path)
            ntz = used["tzcnt"]
            counts.append({m: used[m] for m in DISPATCHED})
            if n < 10000 or not ntz:
                wrong.append("only %d instructions and %d tzcnt: not the engine, or the disassembly failed" % (n, ntz))
            check(not wrong, "%s: %d instructions all allowed, no flag of %d tzcnt read" % (os.path.basename(path), n, ntz), wrong)
        if a.exe:       # one source: a difference is code of one system only, which the plain build below does not see in the exe
            check(counts[0] == counts[1], "both executables have the same POPCNT and SSE4.1 instructions", ["%s / %s" % tuple(counts)])
        plain = os.path.join(tmp, "plain")
        r = subprocess.run(["sh", os.path.join(HERE, "build1.sh"), plain] + PLAIN_BUILD, capture_output=True, text=True)
        if r.returncode:
            check(False, "plain build", r.stderr.splitlines()[-5:])
        else:
            _, _, wrong = static_check(plain, ALLOWED - DISPATCHED)
            check(not wrong, "build %s: no POPCNT or SSE4.1 instruction" % " ".join(PLAIN_BUILD), wrong)
        if not a.static:
            for k, (model, lacks) in enumerate(MODELS):
                print("---- %s: %s, no BMI1" % (model, lacks), flush=True)
                run_script(model, engine, [os.path.join("tests", "t_golden.py")], "golden search", "IDENTICAL", tmp)
                run_script(model, engine, [os.path.join("tuner", "check_eval.py"), "--n", "1500", "--endgame", "500"],
                           "evaluation = model", " 0 mismatches", tmp)
                if k == 0:
                    run_script(model, engine, [os.path.join("tests", "t_perft.py")], "perft", " 0 mismatches", tmp)
                threads(model, engine)
            controls(tmp)
    print("ALL PASSED" if not fails else "%d FAILED" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
