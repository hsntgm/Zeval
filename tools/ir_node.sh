#!/bin/sh
# Instructions per node of the search, counted by valgrind (callgrind): the same number on every machine, so it can tell a build that
# got slower or bigger from a change of the code, which a timing cannot do on a shared runner.  Informational: a speed decision is made
# with tests/bench_ab.py (same tree) or tests/prune_ab.py ttd (another tree).
#
# usage:  sh tools/ir_node.sh [--record] [ENGINE]        ENGINE default: dist/zeval (a Linux build)
#   no option  searches three positions (startpos, kiwipete, a middlegame) to depth 8, Hash 16, Threads 1, and compares the
#              instructions per node and the node count with tests/ir_node.ref
#   --record   writes the reference (after a change of the default that moves the tree or the speed on purpose: the same step as the
#              golden references)
# Env:    IR_TOL=3 (per cent allowed), IR_STRICT=1 (exit code 1 on a difference; the default is a warning)
# Needs:  valgrind.  The count includes the start of the engine and the clearing of the tables, which are the same every time.
# A different node count means the tree changed (the golden references say which change); the instructions per node then follow
# the new tree and the reference is recorded again.
ROOT=$(cd "$(dirname "$0")/.." && pwd) || exit 2
REF="$ROOT/tests/ir_node.ref"
REC=0
[ "$1" = "--record" ] && { REC=1; shift; }
ENGINE=${1:-$ROOT/dist/zeval}
TOL=${IR_TOL:-3}
command -v valgrind >/dev/null 2>&1 || { echo "ir_node.sh: valgrind not found"; exit 2; }
[ -x "$ENGINE" ] || { echo "ir_node.sh: engine not found: $ENGINE"; exit 2; }
T=$(mktemp -d "${TMPDIR:-/tmp}/zeval_ir.XXXXXX") || exit 2
trap 'rm -rf "$T"' EXIT
{
  echo uci; echo "setoption name Hash value 16"; echo isready
  for p in "startpos" \
           "fen r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1" \
           "fen r1bq1rk1/pp2ppbp/2np1np1/8/3NP3/2N1BP2/PPPQ2PP/R3KB1R w KQ - 0 1"; do
    echo ucinewgame; echo "position $p"; echo "go depth 8"
  done
  echo quit
} > "$T/in"
valgrind --tool=callgrind --callgrind-out-file="$T/cg.out" "$ENGINE" < "$T/in" > "$T/out" 2> "$T/err"
IR=$(sed -n 's/^==[0-9]*== Collected : *\([0-9]*\).*/\1/p' "$T/err" | tail -1)
BM=$(grep -c '^bestmove' "$T/out")
# nodes of the last (deepest) info line of every search = the info line before each bestmove
NODES=$(awk '/^info depth [0-9]+ / && !/currmove/ { for (i = 1; i < NF; i++) if ($i == "nodes") n = $(i + 1) }
             /^bestmove/ { t += n } END { print t + 0 }' "$T/out")
[ -n "$IR" ] && [ "$BM" = 3 ] && [ "$NODES" -gt 0 ] || { echo "ir_node.sh: the run failed (Ir '$IR', $BM bestmove lines, $NODES nodes): see valgrind output"; sed -n 1,5p "$T/err"; exit 2; }
IRN=$(awk -v a="$IR" -v b="$NODES" 'BEGIN { printf "%.1f", a / b }')
echo "ir_node: $IR instructions, $NODES nodes, $IRN per node"
if [ $REC = 1 ]; then
  printf 'nodes %s\nir_per_node %s\n' "$NODES" "$IRN" > "$REF"
  echo "ir_node: reference written to tests/ir_node.ref"
  exit 0
fi
[ -f "$REF" ] || { echo "ir_node: no reference (sh tools/ir_node.sh --record)"; exit 0; }
RN=$(sed -n 's/^nodes //p' "$REF"); RI=$(sed -n 's/^ir_per_node //p' "$REF")
rc=0
if [ "$NODES" != "$RN" ]; then
  echo "ir_node: NOTE the tree differs ($NODES nodes, reference $RN): compare the golden references; record the reference again"
fi
D=$(awk -v a="$IRN" -v b="$RI" 'BEGIN { printf "%.2f", (a - b) / b * 100 }')
if awk -v d="$D" -v t="$TOL" 'BEGIN { if (d < 0) d = -d; exit !(d > t) }'; then
  echo "ir_node: WARNING instructions per node $IRN against the reference $RI ($D %, limit $TOL %)"
  [ "${IR_STRICT:-0}" = 1 ] && rc=1
else
  echo "ir_node: ok ($D % from the reference $RI, limit $TOL %)"
fi
exit $rc
