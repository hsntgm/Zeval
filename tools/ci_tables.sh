#!/bin/sh
# The tablebase checks with real Syzygy files (Linux: nasm, ld, lld-link, llvm-dlltool, llvm-rc; python-chess): the release build and a
# -DTBVERIFY build (a probe that changes the position stops it, exit code 20) against the tables of DIR (tools/get_syzygy.sh fetches
# them), and tests/t_ttr50.py with the tables.  Used by .github/workflows/ci.yml; runs the same way by hand.
#
# usage:  sh tools/ci_tables.sh DIR [--full]
#   default  the sizes of the CI run (about 10 minutes on two cores)
#   --full   larger samples (the release workflow)
# The engines are built with build/build.sh into a temporary folder; an existing dist/ is kept.  The first failure stops the run (exit
# code 1); a missing tool or table folder gives exit code 2.
[ -n "$1" ] || { echo "usage: sh tools/ci_tables.sh DIR [--full]" >&2; exit 2; }
TB=$(cd "$1" 2>/dev/null && pwd) || { echo "ci_tables.sh: no folder $1" >&2; exit 2; }
FULL=0
case "$2" in
  "") ;;
  --full) FULL=1 ;;
  *) echo "usage: sh tools/ci_tables.sh DIR [--full]" >&2; exit 2 ;;
esac
ROOT=$(cd "$(dirname "$0")/.." && pwd) || exit 2
cd "$ROOT" || exit 2
python3 -c "import chess" 2>/dev/null || { echo "ci_tables.sh: python-chess is needed (pip install chess)" >&2; exit 2; }
n=$(ls "$TB"/*.rtbw 2>/dev/null | wc -l)
[ "$n" -ge 145 ] || { echo "ci_tables.sh: $TB holds $n WDL files, not the 145 of 3 to 5 men (sh tools/get_syzygy.sh $TB)" >&2; exit 2; }
B=$(mktemp -d "${TMPDIR:-/tmp}/zeval_tbci.XXXXXX") || exit 2
SAVED=""
[ -f zeval.asm ] && cp zeval.asm "$B/zeval.asm.orig"
if [ -e dist ]; then SAVED="dist.saved.$$"; mv dist "$SAVED"; fi
cleanup() {
  rm -rf dist
  [ -n "$SAVED" ] && [ -e "$SAVED" ] && mv "$SAVED" dist
  [ -f "$B/zeval.asm.orig" ] && cp "$B/zeval.asm.orig" zeval.asm
  rm -rf "$B"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
c=0
run() {  # run NAME COMMAND...: output to $B/NAME.txt; its last line is printed; a failure prints the end of the log and stops
  name=$1; shift
  c=$((c + 1))
  s=$(date +%s)
  "$@" > "$B/$name.txt" 2>&1
  rc=$?
  printf '%-18s rc=%s %4ss  %s\n' "$name" "$rc" "$(($(date +%s) - s))" "$(tail -n 1 "$B/$name.txt" | cut -c1-90)"
  if [ $rc != 0 ]; then
    echo "---- $name failed; the end of its log:"
    tail -n 30 "$B/$name.txt"
    exit 1
  fi
}
build() {  # build OUT [flags]: the multi-unit Linux engine of build/build.sh
  out=$1; shift
  rm -rf dist
  NASMFLAGS="$*" sh build/build.sh > "$B/build_$(basename "$out").txt" 2>&1 && cp dist/zeval "$out"
}
run build_rel  build "$B/zeval"
run build_tbv  build "$B/zeval_tbv" -DTBVERIFY
if [ $FULL = 1 ]; then
  SZ="--raw 20 --dtz 20 --probe 1000 --fuzz 20"; TS="--n 12 --six 1000 --cursed 120 --depth 9"; TR="--n 6 --depth 8 --play 400"
else
  SZ="--raw 5 --dtz 5 --probe 200 --fuzz 5"; TS="--n 6 --six 400 --cursed 40 --depth 8"; TR="--n 3 --depth 7 --play 200"
fi
for e in zeval zeval_tbv; do
  run "syzygy_$e"   python3 tests/t_syzygy.py --tb "$TB" --engine "$B/$e" $SZ
  run "tbsearch_$e" python3 tests/t_tbsearch.py --tb "$TB" --engine "$B/$e" $TS
  run "tbroot_$e"   python3 tests/t_tbroot.py --tb "$TB" --engine "$B/$e" $TR
done
if [ $FULL = 1 ]; then
  run ttr50 python3 tests/t_ttr50.py --tb "$TB"
else
  run ttr50 python3 tests/t_ttr50.py --tb "$TB" --quick
fi
run golden_tb python3 tests/t_syzygy_off.py --golden --tb "$TB"
echo "ci_tables.sh: $c checks passed"
