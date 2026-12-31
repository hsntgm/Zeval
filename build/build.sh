#!/bin/sh
# Build zeval.exe (Windows x64) and the Linux ELF from a Linux box.
# needs: nasm, lld-link (LLVM lld), llvm-dlltool, llvm-rc   (apt install nasm lld llvm); llvm-rc runs with -no-preprocess (zeval.rc has no directives, no clang needed)
set -e
# default = magic bitboard build (src/p2b_bb.asm);  NASMFLAGS="-DBB=0" sh build/build.sh  -> the pure 0x88 engine (0x88 move generator)
# NUNITS = number of thread units (default 32 = the maximum number of search threads): the engine is assembled
# once per unit (nasm -DUNIT=k) and the objects are linked together; unit 0 is the whole engine, units 1.. only the search code and
# their own state block (src/p1_data.asm).  NUNITS=1 gives the single-thread engine.
#   NUNITS=2 NASMFLAGS="-DUNITTEST" sh build/build.sh   -> test build with the helper-unit hook (tests/t_units.py)
# BUILD_JOBS = units assembled at the same time (default: the number of processors); the objects, and so the files, are the same.
cd "$(dirname "$0")/.."
NUNITS=${NUNITS:-32}
cat src/p1_data.asm src/eval.asm src/p2_core.asm src/p2b_bb_data.inc src/p2b_bb.asm src/p3_cmd.asm src/p4_search.asm src/p5_main.asm src/p6_win.asm src/p7_units.asm src/p8_tb.asm src/p9_numa.asm > zeval.asm
mkdir -p dist
rm -f dist/u*.o dist/u*.obj
# Linux (p6 is skipped by %ifdef WIN)
JOBS=${BUILD_JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)}
case "$JOBS" in ''|*[!0-9]*|0) JOBS=1 ;; esac
export NUNITS NASMFLAGS
k=0
while [ $k -lt $NUNITS ]; do echo $k; k=$((k+1)); done |
  xargs -P "$JOBS" -n 1 sh -c 'nasm -f elf64 -DUNIT=$1 -DNUNITS=$NUNITS $NASMFLAGS zeval.asm -o dist/u$1.o &&
    nasm -f win64 -DWIN -DUNIT=$1 -DNUNITS=$NUNITS $NASMFLAGS zeval.asm -o dist/u$1.obj' sh ||
  { echo "build.sh: nasm failed" >&2; exit 1; }
LOBJ=""; WOBJ=""; k=0
while [ $k -lt $NUNITS ]; do
  LOBJ="$LOBJ dist/u$k.o"; WOBJ="$WOBJ dist/u$k.obj"
  k=$((k+1))
done
# -z noexecstack: the objects carry no .note.GNU-stack, so without it the ELF has no PT_GNU_STACK and a kernel before 5.8 maps every
# readable page of the process as executable (tools/check_binaries.py checks it).  The code and the data are the same.
ld -z noexecstack $LOBJ -o dist/zeval
# Windows
llvm-dlltool -m i386:x86-64 -d build/kernel32_min.def -l dist/kernel32_min.lib
( cd build && llvm-rc -no-preprocess /FO ../dist/zeval.res zeval.rc )
lld-link /nologo /subsystem:console,6.00 /entry:win_entry /nodefaultlib \
    /base:0x400000 /fixed:no /dynamicbase:no /highentropyva:no /largeaddressaware \
    /stack:4194304,4194304 /brepro /out:dist/zeval.exe $WOBJ dist/zeval.res dist/kernel32_min.lib
rm -f dist/u*.o dist/u*.obj
ls -l dist/zeval dist/zeval.exe
