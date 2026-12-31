#!/bin/sh
# The Windows test pair of tests/t_largepage.py (Linux: nasm, lld-link, llvm-dlltool): zeval_lpmock.exe and lpmock.dll.  The engine is assembled from
# src/ as build/build.sh does it (same parts, same linker options, no resources) with -DLPTEST, but the calls of the large page code are imported
# from lpmock.dll (tests/lpmock.asm) instead of kernel32.  Test files only, never a release.
# usage:  sh tools/build_lpmock.sh [OUTDIR]        (default testbuild/; NUNITS=n units, default 32; NASMFLAGS=... passed to nasm)
ROOT=$(cd "$(dirname "$0")/.." 2>/dev/null && pwd) || { echo "build_lpmock.sh: cannot find the checkout" >&2; exit 1; }
for t in nasm lld-link llvm-dlltool; do
  command -v "$t" >/dev/null 2>&1 || { echo "build_lpmock.sh: '$t' not found (apt install nasm lld llvm)" >&2; exit 1; }
done
OUT=${1:-$ROOT/testbuild}
mkdir -p "$OUT" || exit 1
OUT=$(cd "$OUT" && pwd) || exit 1
NUNITS=${NUNITS:-32}
MOCKED="GetLargePageMinimum GetCurrentProcess GetLastError GetProcAddress VirtualAlloc VirtualFree VirtualProtect CloseHandle GetModuleHandleA GetNumaHighestNodeNumber"
T=$(mktemp -d "${TMPDIR:-/tmp}/zeval_lp.XXXXXX") || exit 1
trap 'rm -rf "$T"' EXIT
fail() { echo "build_lpmock.sh: $1 failed" >&2; exit 1; }
cd "$ROOT/src" || exit 1
cat p1_data.asm eval.asm p2_core.asm p2b_bb_data.inc p2b_bb.asm p3_cmd.asm p4_search.asm p5_main.asm p6_win.asm p7_units.asm p8_tb.asm p9_numa.asm > "$T/zeval.asm" || fail "cat"
k=0; OBJS=""
while [ $k -lt $NUNITS ]; do
  nasm -f win64 -DWIN -DLPTEST -DUNIT=$k -DNUNITS=$NUNITS $NASMFLAGS "$T/zeval.asm" -o "$T/u$k.obj" &
  OBJS="$OBJS $T/u$k.obj"; k=$((k+1))
  [ $((k % 8)) -ne 0 ] || wait
done
wait
for o in $OBJS; do [ -s "$o" ] || fail "nasm"; done
nasm -f win64 "$ROOT/tests/lpmock.asm" -o "$T/lpmock.obj" || fail "nasm lpmock.asm"
# the kernel32 import library of the engine without the mocked names, and the one of the mock itself
pat=$(echo $MOCKED | sed 's/ /|/g')
grep -vE "^($pat)\$" "$ROOT/build/kernel32_min.def" > "$T/k32.def"
llvm-dlltool -m i386:x86-64 -d "$T/k32.def" -l "$T/k32.lib" || fail "llvm-dlltool"
printf 'LIBRARY KERNEL32.dll\nEXPORTS\nGetEnvironmentVariableA\nGetStdHandle\nWriteFile\nVirtualAlloc\nVirtualFree\nVirtualProtect\nCloseHandle\nGetModuleHandleA\nGetProcAddress\n' > "$T/mk32.def"
llvm-dlltool -m i386:x86-64 -d "$T/mk32.def" -l "$T/mk32.lib" || fail "llvm-dlltool"
EXPORTS=""
for n in $MOCKED; do EXPORTS="$EXPORTS /export:$n=m_$n"; done
lld-link /nologo /dll /noentry /nodefaultlib /brepro "/implib:$T/lpmock.lib" $EXPORTS "/out:$OUT/lpmock.dll" "$T/lpmock.obj" "$T/mk32.lib" || fail "link of lpmock.dll"
lld-link /nologo /subsystem:console,6.00 /entry:win_entry /nodefaultlib /base:0x400000 /fixed:no /dynamicbase:no /highentropyva:no \
    /largeaddressaware /stack:4194304,4194304 /brepro "/out:$OUT/zeval_lpmock.exe" $OBJS "$T/k32.lib" "$T/lpmock.lib" || fail "link of zeval_lpmock.exe"
echo "done: $OUT/zeval_lpmock.exe $OUT/lpmock.dll"
