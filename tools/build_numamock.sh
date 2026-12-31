#!/bin/sh
# The Windows test pair of tests/t_numa.py (Linux: nasm, clang, lld-link, llvm-dlltool): zeval_numamock.exe and numamock.dll.  The engine
# is assembled from src/ as build/build.sh does it (same parts, same linker options, no resources) with -DLPTEST, but the calls that
# describe the machine are imported from numamock.dll (tests/numamock.c + numamock_stub.asm) instead of kernel32.  Test files only, never
# a release.
# usage:  sh tools/build_numamock.sh [OUTDIR]        (default testbuild/; NUNITS=n units, default 32; NASMFLAGS=... passed to nasm;
# NAME=... the name of the exe, default zeval_numamock)
ROOT=$(cd "$(dirname "$0")/.." 2>/dev/null && pwd) || { echo "build_numamock.sh: cannot find the checkout" >&2; exit 1; }
for t in nasm clang lld-link llvm-dlltool; do
  command -v "$t" >/dev/null 2>&1 || { echo "build_numamock.sh: '$t' not found (apt install nasm clang lld llvm)" >&2; exit 1; }
done
OUT=${1:-$ROOT/testbuild}
mkdir -p "$OUT" || exit 1
OUT=$(cd "$OUT" && pwd) || exit 1
NUNITS=${NUNITS:-32}
NAME=${NAME:-zeval_numamock}
MOCKED="GetProcAddress VirtualAlloc VirtualFree GetLargePageMinimum GetNumaHighestNodeNumber"
T=$(mktemp -d "${TMPDIR:-/tmp}/zeval_numa.XXXXXX") || exit 1
trap 'rm -rf "$T"' EXIT
fail() { echo "build_numamock.sh: $1 failed" >&2; exit 1; }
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
nasm -f win64 "$ROOT/tests/numamock_stub.asm" -o "$T/stub.obj" || fail "nasm numamock_stub.asm"
clang --target=x86_64-pc-windows-msvc -O1 -ffreestanding -fno-stack-protector -mno-stack-arg-probe -fno-builtin \
    -c "$ROOT/tests/numamock.c" -o "$T/mock.obj" || fail "clang numamock.c"
# the kernel32 import library of the engine without the mocked names, and the one of the mock itself
pat=$(echo $MOCKED | sed 's/ /|/g')
grep -vE "^($pat)\$" "$ROOT/build/kernel32_min.def" > "$T/k32.def"
llvm-dlltool -m i386:x86-64 -d "$T/k32.def" -l "$T/k32.lib" || fail "llvm-dlltool"
printf 'LIBRARY KERNEL32.dll\nEXPORTS\nGetProcAddress\nVirtualAlloc\nVirtualFree\nGetEnvironmentVariableA\nGetStdHandle\nWriteFile\nGetCurrentThreadId\nSetLastError\n' > "$T/mk32.def"
llvm-dlltool -m i386:x86-64 -d "$T/mk32.def" -l "$T/mk32.lib" || fail "llvm-dlltool"
EXPORTS=""
for n in $MOCKED; do EXPORTS="$EXPORTS /export:$n=s_$n"; done
lld-link /nologo /dll /entry:_DllMainCRTStartup /nodefaultlib /brepro "/implib:$T/numamock.lib" $EXPORTS "/out:$OUT/numamock.dll" "$T/mock.obj" "$T/stub.obj" "$T/mk32.lib" || fail "link of numamock.dll"
lld-link /nologo /subsystem:console,6.00 /entry:win_entry /nodefaultlib /base:0x400000 /fixed:no /dynamicbase:no /highentropyva:no \
    /largeaddressaware /stack:4194304,4194304 /brepro "/out:$OUT/$NAME.exe" $OBJS "$T/k32.lib" "$T/numamock.lib" || fail "link of $NAME.exe"
echo "done: $OUT/$NAME.exe $OUT/numamock.dll"
