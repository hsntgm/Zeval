#!/usr/bin/env python3
"""Checks the layout of the two engine binaries: what the linker made of them, not what they do.  Standard library only; reads the files,
runs nothing.   Milliseconds.

usage:  python3 tools/check_binaries.py [--elf zeval] [--exe zeval.exe]          (at least one of the two)

Linux ELF (x86-64):
  - a static executable: no PT_INTERP and no PT_DYNAMIC (no libc, no loader);
  - PT_GNU_STACK present and not executable (without it a kernel before 5.8 maps every readable page as executable; `ld -z noexecstack`
    in build/build.sh writes it);
  - no PT_LOAD segment that is both writable and executable.
Windows PE (x64):
  - NX compatible, large address aware, a console program;
  - no section that is both writable and executable;
  - the only import is KERNEL32.dll, and no function that loads a DLL (LoadLibrary*): the loader of Windows 10 and later starts worker
    threads for a DLL, which stay for 30 seconds.
Exit code 0 = every check passed, 1 = a check failed (each one is listed), 2 = usage / a file that is not of the expected kind.
"""
import struct, sys

bad = 0


def check(ok, what):
    global bad
    print(("ok    " if ok else "WRONG ") + what)
    if not ok:
        bad = 1


def elf(path):
    d = open(path, "rb").read()
    if d[:4] != b"\x7fELF" or d[4] != 2 or d[5] != 1:
        print("check_binaries.py: %s is not a 64-bit little-endian ELF file" % path, file=sys.stderr)
        sys.exit(2)
    e_machine, = struct.unpack_from("<H", d, 18)
    e_phoff, = struct.unpack_from("<Q", d, 32)
    e_phentsize, e_phnum = struct.unpack_from("<HH", d, 54)
    ph = []
    for i in range(e_phnum):
        p_type, p_flags = struct.unpack_from("<II", d, e_phoff + i * e_phentsize)
        ph.append((p_type, p_flags))
    PT_LOAD, PT_DYNAMIC, PT_INTERP, PT_GNU_STACK = 1, 2, 3, 0x6474E551
    X, W = 1, 2
    check(e_machine == 62, "%s: x86-64" % path)
    check(not any(t in (PT_INTERP, PT_DYNAMIC) for t, _ in ph), "%s: static (no PT_INTERP, no PT_DYNAMIC)" % path)
    st = [f for t, f in ph if t == PT_GNU_STACK]
    check(len(st) == 1 and not st[0] & X, "%s: PT_GNU_STACK present, stack not executable" % path)
    check(not any(t == PT_LOAD and f & X and f & W for t, f in ph), "%s: no segment writable and executable" % path)


def pe(path):
    d = open(path, "rb").read()
    if d[:2] != b"MZ":
        print("check_binaries.py: %s is not a PE file" % path, file=sys.stderr)
        sys.exit(2)
    pe_off, = struct.unpack_from("<I", d, 0x3C)
    if d[pe_off:pe_off + 4] != b"PE\0\0":
        print("check_binaries.py: %s has no PE header" % path, file=sys.stderr)
        sys.exit(2)
    c = pe_off + 4
    machine, nsec, _, _, _, optsize, fchar = struct.unpack_from("<HHIIIHH", d, c)
    o = c + 20
    magic, = struct.unpack_from("<H", d, o)
    if magic != 0x20B:
        print("check_binaries.py: %s is not a PE32+ file" % path, file=sys.stderr)
        sys.exit(2)
    subsystem, dllchar = struct.unpack_from("<HH", d, o + 68)
    imp_rva, = struct.unpack_from("<I", d, o + 112 + 8)
    secs = []
    s = o + optsize
    for i in range(nsec):
        name = d[s:s + 8].rstrip(b"\0").decode("ascii", "replace")
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", d, s + 8)
        chars, = struct.unpack_from("<I", d, s + 36)
        secs.append((name, vaddr, max(vsize, rsize), rptr, chars))
        s += 40

    def off(rva):
        for _, va, sz, rp, _ in secs:
            if va <= rva < va + sz:
                return rp + rva - va
        return None

    dlls = []; names = []
    p = off(imp_rva) if imp_rva else None
    while p is not None:
        name_rva, = struct.unpack_from("<I", d, p + 12)
        if name_rva == 0:
            break
        q = off(name_rva)
        dlls.append(d[q:d.index(b"\0", q)].decode("ascii", "replace").upper())
        ilt, = struct.unpack_from("<I", d, p)
        t = off(ilt or struct.unpack_from("<I", d, p + 16)[0])
        while t is not None:
            v, = struct.unpack_from("<Q", d, t)
            if v == 0:
                break
            if not v >> 63:                                              # by name: hint (2 bytes), name
                q = off(v & 0x7FFFFFFF) + 2
                names.append(d[q:d.index(b"\0", q)].decode("ascii", "replace"))
            t += 8
        p += 20
    check(machine == 0x8664, "%s: x64" % path)
    check(bool(dllchar & 0x100), "%s: NX compatible" % path)
    check(bool(fchar & 0x20), "%s: large address aware" % path)
    check(subsystem == 3, "%s: console subsystem" % path)
    check(not any(ch & 0x20000000 and ch & 0x80000000 for *_, ch in secs), "%s: no section writable and executable" % path)
    check(dlls == ["KERNEL32.DLL"], "%s: imports only KERNEL32.dll (%s)" % (path, ", ".join(dlls) or "none"))
    bad = [n for n in names if n.startswith("LoadLibrary")]
    check(bool(names) and not bad, "%s: %d imported functions, none loads a DLL%s" % (path, len(names), " (%s)" % ", ".join(bad) if bad else ""))


def main(argv):
    files = []
    i = 0
    while i < len(argv):
        if argv[i] in ("--elf", "--exe") and i + 1 < len(argv):
            files.append((argv[i], argv[i + 1]))
            i += 2
        else:
            files = []
            break
    if not files:
        print("usage: python3 tools/check_binaries.py [--elf zeval] [--exe zeval.exe]", file=sys.stderr)
        return 2
    for kind, path in files:
        try:
            (elf if kind == "--elf" else pe)(path)
        except OSError as ex:
            print("check_binaries.py: %s" % ex, file=sys.stderr)
            return 2
    print("binaries: every check passed" if not bad else "binaries: a check failed")
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
