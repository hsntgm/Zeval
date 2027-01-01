#!/usr/bin/env python3
"""Lazy SMP - audit of the HELPER code: a helper thread must not write ANY shared variable except the contents of the
transposition table (and the stack / its own state block).  A helper that did would be a silent data race.

Linux only (needs nasm, nm, objdump).  Assembles the release flavour (SMP = 1, no -DUNITTEST, no -DWIN) of unit 1 (a helper) and unit 0 (the main thread),
and reads the machine code of the helper object:

  1. every instruction of unit 1 that carries a relocation (= names a symbol or a section offset) is classified:
       - memory operand that is WRITTEN (mov / add / inc / bts / xchg / lock ... with the memory operand first) or READ (cmp / test / bt / mov reg, [mem] ...);
       - an ADDRESS taken (mov reg, imm32 / lea) of a symbol.
  2. a WRITE must hit the unit's own state block (tlb_1 .. tlb_end), or the stack-less local data of the unit (nothing else exists); a write to an
     undefined symbol (= a variable of unit 0) or to any other place FAILS.
  3. an address taken of an undefined symbol (a variable or table of unit 0) must be a READ-ONLY table on the list below, because everything that is
     written through such an address would be invisible to step 2.  (The transposition table is reached through the pointer in the variable ttbase,
     not through a symbol address; with CH_SHARED the main thread's continuation-history table is reached the same way through chbase.
     Those two are the only intended shared writes; tests/t_chshared.py checks that the helpers' writes land in that table and nowhere else.)
  4. the helper object must not call any function that prints, reads stdin or looks at the clock (poll_input, gettime_ms, ob_*, print_*).
  5. unit 0 code that runs on a helper thread is read in the unit 0 object, steps 1 - 4 do not see it:
       - every function of unit 0 the helper object calls (tb_raw / tb_rawz with SYZYGY), with every function it calls or jumps to: a store may only
         go to the stack ([rsp ...]); no syscall, no indirect call or jump (a target the audit cannot follow);
       - pool_loop (SMP_POOL 1, the life of a helper thread) and what it calls: stores to the stack and to pool_busy only (the thread clears its
         own slot); its one indirect call is helper_main_<k>, the helper search of steps 1 - 4.
  6. self-test (a broken variant must be caught): the same audit on a helper object assembled from a source in which think writes bestmv (or clears
     stopflag) in the helper flavour MUST fail; step 5 MUST fail for a tb_dec that writes a variable of unit 0 (SYZYGY) and for a pool_loop that
     clears hstop (SMP_POOL 1).
  7. the unit masks (bit k = unit k, up to 64 units), read in the source: no bt / bts / btr / btc / bsf / bsr / tzcnt / popcnt on a 32-bit
     register in p6_win.asm / p7_units.asm (there every one of them walks a unit mask); every access to a mask variable is 64 bits wide; in an
     object of unit 0, Linux and Windows, every mask is 8 bytes and 8-byte aligned (no locked operation across a cache line).  A narrow load,
     store or register operation would be wrong only for units 32 and above (the upper half is lost, the index wraps).  Self-test: a narrow access
     put back must FAIL.

usage: python3 tests/t_smp_audit.py [--bb 0|1] [-DNAME=value ...]       exit code 0 = everything passed
(-D switches build the audited flavour with them, e.g. -DSTAGED=1; the fuzz test builds write their own random state and fail it)
"""
import os, re, subprocess, sys, tempfile, shutil

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
args = sys.argv[1:]
BB = args[args.index("--bb") + 1] if "--bb" in args else "1"
DEFS = [a for a in args if a.startswith("-D")]                       # extra switches, e.g. -DSTAGED=1: the audit of that build
N = 4

# read-only tables of unit 0 that the search code takes the address of
READONLY = set("""kztab lmrtab mgt egt zobp zobc zobe zobs cmask phasew pvalue atab rtab btab knight_att king_att patt_to to7 k_nfa k_nfh k_r1 k_r3 k_r6 k_r8 k_nr1 k_nr8
knightoff kingoff bishoff rookoff ptab pcnt smoves evp ev_k55 ev_k33 ev_k0f ev_k01 ev_filea ev_outr ev_hw ev_dark ev_qside ev_kside kpk_bb mateg ev_r23 ev_r5 ev_r6 ev_r7 ev_center ev_space ev_dtab""".split())
FORBIDDEN_CALLS = ("poll_input", "gettime_ms", "ob_ch", "ob_flush", "ob_move", "ob_num", "ob_str", "smp_", "check_time_main")
# instructions that only READ their first (memory) operand
READ_FIRST = {"cmp", "test", "bt", "push", "jmp", "call", "ucomisd", "ucomiss", "prefetcht0", "prefetchnta"}

def sh(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode: print("FAILED:", " ".join(cmd), "\n", r.stdout[-800:], r.stderr[-1500:]); sys.exit(2)
    return r.stdout

def assemble(tmp, srcdir, k, name, fmt=("-f", "elf64")):
    asm_path = os.path.join(tmp, name + ".asm")
    parts = ["p1_data.asm", "eval.asm", "p2_core.asm", "p2b_bb_data.inc", "p2b_bb.asm", "p3_cmd.asm", "p4_search.asm", "p5_main.asm", "p6_win.asm", "p7_units.asm", "p8_tb.asm", "p9_numa.asm"]
    with open(asm_path, "wb") as o:
        for p in parts: o.write(open(os.path.join(srcdir, p), "rb").read())
    ob = os.path.join(tmp, f"{name}_u{k}.o")
    sh(["nasm", *fmt, f"-DUNIT={k}", f"-DNUNITS={N}", f"-DBB={BB}"] + DEFS + [asm_path, "-o", ob])
    return ob

def symbols(ob):
    """(undefined names, {section: [(offset, name)]} of defined symbols)"""
    und = set(); defs = {}
    for l in sh(["nm", "-n", ob]).splitlines():
        w = l.split()
        if len(w) == 2 and w[0] == "U": und.add(w[1]); continue
        if len(w) != 3: continue
        defs.setdefault(w[1].upper(), []).append((int(w[0], 16), w[2]))
    return und, defs

def tlb_range(defs, k):
    lo = hi = None
    for a, n in defs.get("B", []):
        if n == f"tlb_{k}": lo = a
        if n == "tlb_end": hi = a
    return lo, hi

def audit(ob, k):
    """returns (problems, stats)"""
    und, defs = symbols(ob)
    lo, hi = tlb_range(defs, k)
    assert lo is not None and hi is not None, "state block labels not found"
    dis = sh(["objdump", "-dr", "-M", "intel", "--no-show-raw-insn", ob])
    prob = []; st = dict(reloc_insns=0, writes_own=0, reads_shared=0, addr_shared=set(), calls=set())
    ins = None
    for l in dis.splitlines():
        m = re.match(r"\s*([0-9a-f]+):\s+(.*\S)\s*$", l)
        if m and "R_X86_64" not in l:
            ins = m.group(2); continue
        r = re.match(r"\s*[0-9a-f]+:\s+R_X86_64_(\w+)\s+(\S+)", l)
        if not r or ins is None: continue
        rtype, target = r.groups(); st["reloc_insns"] += 1
        m2 = re.match(r"([^+-]+)([+-]0x[0-9a-f]+)?$", target)          # name, addend (a call names its target as sym-0x4)
        sym, add = (m2.group(1), int(m2.group(2), 16) if m2.group(2) else 0) if m2 else (target, 0)
        if rtype in ("PC32", "PLT32"):                      # call / jmp to a function
            mn = ins.split()[0]
            if mn in ("call", "jmp") or mn.startswith("j"):
                st["calls"].add(sym)
                if sym in und and any(sym.startswith(f) for f in FORBIDDEN_CALLS): prob.append(f"calls {sym}: {ins}")
            continue
        words = ins.replace("lock ", "lock_").replace("rep ", "rep_").split()
        mn = words[0]
        if mn.startswith("lock_") or mn.startswith("rep_"): mn = mn.split("_", 1)[1] if mn.startswith("rep_") else "lock"
        ops = ins.split(None, 1)[1] if len(ins.split(None, 1)) > 1 else ""
        first = ops.split(",")[0]
        is_mem_first = ("PTR" in first) or ("[" in first)
        mem_any = ("PTR" in ops) or ("[" in ops)
        if sym == ".bss" or sym == ".data" or sym == ".text":
            own = (sym == ".bss" and lo <= add < hi)
            target_name = f"{sym}+{add:#x}" + ("" if own else " (outside the state block)")
        else:
            own = False
            target_name = sym
        write = False
        if is_mem_first and mn not in READ_FIRST: write = True
        if mn.startswith("lock") or mn in ("xchg", "xadd", "cmpxchg"): write = True if mem_any else write
        if write:
            if own: st["writes_own"] += 1
            else: prob.append(f"WRITE to {target_name}: {ins}")
        elif not mem_any:                                   # the address of something is taken (mov reg, imm32 / lea)
            if sym in und:
                st["addr_shared"].add(sym)
                if sym not in READONLY: prob.append(f"address of {sym} taken (not a known read-only table): {ins}")
            elif sym in (".bss", ".data") and not own and sym == ".bss":
                prob.append(f"address of local data outside the state block taken: {target_name}: {ins}")
        else:
            if sym in und: st["reads_shared"] += 1
    return prob, st

def unit0_code(ob):
    """unit 0 object -> ({label: function}, {function: [(instruction, relocation symbol or None)]}).  A function is a label without a dot;
    local labels (name.x) and macro labels (..@n.x) belong to the function they lie in."""
    dis = sh(["objdump", "-dr", "-M", "intel", "--no-show-raw-insn", ob])
    owner = {}; body = {}; cur = None
    for l in dis.splitlines():
        m = re.match(r"^[0-9a-f]+ <([^>]+)>:", l)
        if m:
            name = m.group(1)
            if "." not in name: cur = name; body.setdefault(cur, [])
            owner[name] = cur
            continue
        r = re.match(r"\s*[0-9a-f]+:\s+R_X86_64_\w+\s+(\S+)", l)
        if r and cur and body[cur]:
            body[cur][-1] = (body[cur][-1][0], r.group(1)); continue
        m = re.match(r"\s*[0-9a-f]+:\s+(.*\S)\s*$", l)
        if m and cur: body[cur].append((m.group(1), None))
    return owner, body

def store_target(ins):
    """the memory operand an instruction writes, or None (stores through push / call are stack stores and not reported)"""
    words = ins.split(None, 1)
    mn = words[0]; ops = words[1] if len(words) > 1 else ""
    if mn in ("lock", "rep", "repz", "repnz", "repe", "repne") and len(words) > 1:
        words = ops.split(None, 1); mn = words[0]; ops = words[1] if len(words) > 1 else ""
    if mn in READ_FIRST or mn.startswith("j") or mn in ("lea", "nop", "ret"): return None
    first = ops.split(",")[0]
    if "[" in first or "PTR" in first: return first                # PTR: also a plain address (DWORD PTR ds:0x0)
    if mn in ("xchg", "xadd", "cmpxchg") and ("[" in ops or "PTR" in ops): return ops
    return None

def resolver(ob):
    """relocation target (sym, sym-0x4, .bss+0x40 ...) -> the name of the symbol it lies in"""
    _, defs = symbols(ob)
    def name(t):
        m = re.match(r"([^+-]+)([+-]0x[0-9a-f]+)?$", t)
        if not m: return t
        sym = m.group(1); off = int(m.group(2), 16) if m.group(2) else 0
        sec = {".bss": "B", ".data": "D", ".text": "T"}.get(sym)
        if not sec: return sym
        best = None
        for a, n in defs.get(sec, []):
            if a <= off and (best is None or a >= best[0]): best = (a, n)
        return best[1] if best else t
    return name

def walk_unit0(owner, body, entries, allowed):
    """problems of the unit 0 code reached from entries; allowed = symbols a store may name besides the stack"""
    prob = []; seen = set(); todo = list(entries); stores = 0
    while todo:
        f = todo.pop()
        if f in seen or f not in body: continue
        seen.add(f)
        for ins, rel in body[f]:
            mn = ins.split()[0]
            if mn == "syscall" and "syscall" not in allowed: prob.append(f"{f}: syscall")
            if mn in ("call", "jmp") or (mn.startswith("j") and mn != "jmp"):
                t = re.search(r"<([^>+]+)", ins)
                if t:
                    g = owner.get(t.group(1), t.group(1))
                    if g != f: todo.append(g)
                elif mn in ("call", "jmp") and "indirect" not in allowed: prob.append(f"{f}: indirect {mn} (target not audited): {ins}")
                continue
            tgt = store_target(ins)
            if tgt is None: continue
            stores += 1
            if re.search(r"\[rsp\b", tgt): continue
            if rel and RES(rel) in allowed: continue
            prob.append(f"{f}: store outside the stack" + (f" ({RES(rel)})" if rel else "") + f": {ins}")
    return prob, seen, stores

def audit_unit0(u0, helper_calls, und):
    """step 5: (problems, report text, functions reached from the helper's calls)"""
    global RES
    owner, body = unit0_code(u0); RES = resolver(u0)
    called = sorted(c for c in helper_calls if c in und and c in body)
    prob, seen, stores = walk_unit0(owner, body, called, set())
    rep = f"unit 0 functions the helper calls: {', '.join(called) or 'none'}; reached: {', '.join(sorted(seen - set(called))) or 'nothing more'}; {stores} store(s)"
    if "pool_loop" in body:                             # the indirect call of helper_main_<k> is the helper search itself (audited above)
        p2, _, st2 = walk_unit0(owner, body, ["pool_loop"], {"pool_busy", "syscall", "indirect"})
        prob += p2; rep += f"; pool_loop: {st2} store(s), pool_busy and the stack only"
    return prob, rep, seen

MASKS = "smp_run smp_last pool_alive unitran chdirty numa_placed lp_done lp_tried lp_onnode lp_smallm lp_ran".split()

def mask_lint(srcdir):
    """step 7, the source half: -> list of problems"""
    prob = []
    names = "|".join(MASKS)
    for f in sorted(os.listdir(srcdir)):
        if not f.endswith(".asm"): continue
        for n, line in enumerate(open(os.path.join(srcdir, f), encoding="utf-8"), 1):
            code = line.split(";")[0].strip()
            if not code: continue
            if f in ("p6_win.asm", "p7_units.asm") and re.search(r"\b(bt|bts|btr|btc|bsf|bsr|tzcnt|popcnt)\s+(e[a-z]{2}|r\d+d)\b", code):
                prob.append(f"{f}:{n}: bit operation on a 32-bit register: {code}")
            for m in re.finditer(r"\[(%s)\]" % names, code):
                name = m.group(1)
                wide = "qword" in code or re.search(r"(^|[\s,])(r[a-d]x|r[sd]i|r[bs]p|r8|r9|r1[0-5])(,|$|\s)", code.replace(m.group(0), ""))
                if not wide or re.search(r"\b(dword|word|byte)\b", code): prob.append(f"{f}:{n}: {name} not accessed as a qword: {code}")
    return prob

def mask_align(ob):
    """step 7, the object half: -> (masks found, list of problems)"""
    out = sh(["nm", "-n", ob])
    syms = [(int(l.split()[0], 16), l.split()[2], l.split()[1].lower()) for l in out.splitlines() if len(l.split()) == 3]
    prob, found = [], 0
    for i, (off, name, typ) in enumerate(syms):
        if name not in MASKS: continue
        found += 1
        if off % 8: prob.append(f"{name} at offset {off:#x} is not 8-byte aligned")
        nxt = [o for o, _, t in syms[i + 1:] if t == typ and o > off]
        if nxt and nxt[0] - off < 8: prob.append(f"{name} has {nxt[0] - off} bytes, a unit mask needs 8")
    return found, prob

def main():
    bad = 0
    def check(ok, msg):
        nonlocal bad
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok: bad += 1
    tmp = tempfile.mkdtemp(prefix="smpaudit_")
    try:
        src = os.path.join(ROOT, "src")
        u1 = assemble(tmp, src, 1, "rel")
        prob, st = audit(u1, 1)
        for p in prob[:20]: print("   ", p)
        check(not prob, f"helper unit 1: {st['reloc_insns']} instructions name a symbol / section offset; writes to its own state block {st['writes_own']}; "
                        f"reads of shared variables {st['reads_shared']}; addresses of shared tables taken: {', '.join(sorted(st['addr_shared'])) or 'none'}; "
                        f"writes to anything shared: {len(prob)}")
        und, defs = symbols(u1)
        check(not any(n in und for n in ("poll_input", "gettime_ms", "ob_flush", "ob_ch", "ob_num")),
              "helper unit 1 does not even reference poll_input / gettime_ms / ob_* (no stdin, no clock, no output in the helper flavour)")
        # the main thread object must still contain them (sanity: the audit looks at the right thing)
        u0 = assemble(tmp, src, 0, "rel")
        und0, defs0 = symbols(u0)
        check(any(n == "poll_input" for a, n in defs0.get("T", [])), "unit 0 defines poll_input (the audit looks at the flavours it should)")
        prob5, rep5, reached = audit_unit0(u0, st["calls"], und)
        for p in prob5[:20]: print("   ", p)
        check(not prob5, "unit 0 code on a helper thread stores to the stack (pool_loop: also pool_busy) only: " + rep5)
        # ---- self-test (a broken variant must be caught): a helper that writes bestmv must be caught
        bad_src = os.path.join(tmp, "src_bad"); shutil.copytree(src, bad_src)
        p4 = os.path.join(bad_src, "p4_search.asm"); s = open(p4).read()
        old = ".done:\n%if HELPER == 0\n"
        assert s.count(old) == 1
        s = s.replace(old, ".done:\n%if HELPER\n    mov dword [bestmv], 1\n%endif\n%if HELPER == 0\n"); open(p4, "w").write(s)
        ub = assemble(tmp, bad_src, 1, "bad")
        prob2, _ = audit(ub, 1)
        check(any("bestmv" in p for p in prob2), f"self-test: a helper that writes bestmv is caught ({len(prob2)} problem(s))")
        bad_src2 = os.path.join(tmp, "src_bad2"); shutil.copytree(src, bad_src2)
        p4 = os.path.join(bad_src2, "p4_search.asm"); s = open(p4).read()
        old = "%if HELPER == 0\n    mov dword [stopflag], 0\n%endif\n"
        assert s.count(old) == 1
        s = s.replace(old, "    mov dword [stopflag], 0\n"); open(p4, "w").write(s)
        ub2 = assemble(tmp, bad_src2, 1, "bad2")
        prob3, _ = audit(ub2, 1)
        check(any("stopflag" in p for p in prob3), f"self-test: a helper that clears stopflag is caught ({len(prob3)} problem(s))")
        if "tb_dec" in reached:
            bad_src3 = os.path.join(tmp, "src_bad3"); shutil.copytree(src, bad_src3)
            p8 = os.path.join(bad_src3, "p8_tb.asm"); s = open(p8).read()
            assert s.count("\ntb_dec:\n") == 1
            s = s.replace("\ntb_dec:\n", "\ntb_dec:\n    inc dword [nsm]\n"); open(p8, "w").write(s)
            ub3 = assemble(tmp, bad_src3, 1, "bad3"); _, st3 = audit(ub3, 1); und3, _ = symbols(ub3)
            prob6, _, _ = audit_unit0(assemble(tmp, bad_src3, 0, "bad3"), st3["calls"], und3)
            check(any("nsm" in p for p in prob6), f"self-test: a tablebase decoder that writes a variable of unit 0 is caught ({len(prob6)} problem(s))")
        else:
            print("     self-test of step 5 skipped: the helper calls no tablebase code in this build (SYZYGY 0)")
        bad_src4 = os.path.join(tmp, "src_bad4"); shutil.copytree(src, bad_src4)
        p7 = os.path.join(bad_src4, "p7_units.asm"); s = open(p7).read()
        if s.count("\n.go:mov r12d, eax\n") == 1 and "pool_loop" in unit0_code(u0)[1]:
            s = s.replace("\n.go:mov r12d, eax\n", "\n.go:mov r12d, eax\n    mov dword [hstop], 0\n"); open(p7, "w").write(s)
            prob7, _, _ = audit_unit0(assemble(tmp, bad_src4, 0, "bad4"), st["calls"], und)
            check(any("hstop" in p for p in prob7), f"self-test: a pool thread that clears hstop is caught ({len(prob7)} problem(s))")
        else:
            print("     self-test of pool_loop skipped: no pool threads in this build (SMP_POOL 0)")
        if "numa_bind" in unit0_code(u0)[1] and "pool_loop" in unit0_code(u0)[1]:     # NUMA: called by every pool thread
            bad_src5 = os.path.join(tmp, "src_bad5"); shutil.copytree(src, bad_src5)
            p9 = os.path.join(bad_src5, "p9_numa.asm"); s = open(p9).read()
            old = "    je .r                           ; nothing was ever bound\n    push rsi\n"
            assert s.count(old) == 1
            s = s.replace(old, "    je .r                           ; nothing was ever bound\n    mov dword [numa_on], 0\n    push rsi\n"); open(p9, "w").write(s)
            prob8, _, _ = audit_unit0(assemble(tmp, bad_src5, 0, "bad5"), st["calls"], und)
            check(any("numa_on" in p for p in prob8), f"self-test: a numa_bind that writes a shared variable is caught ({len(prob8)} problem(s))")
        # step 7: the unit masks
        prob9 = mask_lint(src); found, prob10 = mask_align(u0)
        for p in (prob9 + prob10)[:20]: print("   ", p)
        check(not prob9, f"unit masks: every bit operation on them is 64 bits wide ({len(prob9)} problem(s))")
        check(not prob10 and found == 6, f"unit masks: {found} in unit 0, each 8 bytes and 8-byte aligned ({len(prob10)} problem(s))")
        found_w, prob11 = mask_align(assemble(tmp, src, 0, "win", ("-f", "win64", "-DWIN", "-DLPTEST")))
        for p in prob11: print("   ", p)
        check(not prob11 and found_w == len(MASKS) - 1, f"unit masks, Windows object (LPTEST): {found_w} of {len(MASKS) - 1} (numa_placed is Linux only), each 8 bytes and 8-byte aligned ({len(prob11)} problem(s))")
        for tag, f, old, new in (("a 32-bit bit operation", "p7_units.asm", "bsf r14, r12", "bsf r14d, r12d"),
                                 ("a dword store to a mask", "p4_search.asm", "mov qword [smp_run], 0", "mov dword [smp_run], 0")):
            d = os.path.join(tmp, "src_bad6"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(src, d)
            path = os.path.join(d, f); s = open(path, encoding="utf-8").read(); assert old in s, old
            open(path, "w", encoding="utf-8").write(s.replace(old, new, 1))
            check(mask_lint(d), f"self-test: {tag} is caught")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASSED" if not bad else f"{bad} FAILED")
    sys.exit(1 if bad else 0)

main()
