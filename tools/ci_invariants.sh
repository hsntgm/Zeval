#!/bin/sh
# The checks that build their own instrumented engines (Linux: nasm, ld, nm, objdump; python-chess, numpy): the second job of
# .github/workflows/ci.yml, and a local run before a push.  Every script builds in a temporary folder; the release binaries and dist/
# are not touched.  The first failure stops the run (exit code 1); a missing tool gives exit code 2.
#
# usage:  sh tools/ci_invariants.sh [--full] [--part all|smp|search|eval|flags|selftest|tuner]
#   default  the quick variants of the long scripts (about 75 minutes on two cores)
#   --full   their full variants, and the tests of the tuner (needs scipy; the release workflow)
#   --part   one share of the checks (CI runs the parts as parallel jobs): smp = Lazy SMP, thread units and the table;
#            search = search and move generation invariants, all golden references; eval = the evaluation; flags = every
#            documented build flag and candidate; selftest = the tests of the tests: each script with --selftest builds broken
#            engines, which it must catch; tuner = the tests of the tuner (with --full only).  Default: all.
# Logs: one file per check in $CI_LOGS (default: a temporary folder, printed at the end).
FULL=0; PART=all
while [ $# -gt 0 ]; do
  case "$1" in
    --full) FULL=1 ;;
    --part) shift; PART=$1 ;;
    *) echo "usage: sh tools/ci_invariants.sh [--full] [--part all|smp|search|eval|flags|selftest|tuner]" >&2; exit 2 ;;
  esac
  shift
done
case "$PART" in all|smp|search|eval|flags|selftest|tuner) ;; *) echo "ci_invariants.sh: unknown part '$PART'" >&2; exit 2 ;; esac
[ "$PART" = tuner ] && [ $FULL = 0 ] && { echo "ci_invariants.sh: --part tuner runs only with --full (the tests of the tuner); without it nothing would be checked" >&2; exit 2; }
want() { [ "$PART" = all ] || [ "$PART" = "$1" ]; }
ROOT=$(cd "$(dirname "$0")/.." && pwd) || exit 2
cd "$ROOT" || exit 2
for t in nasm ld nm objdump python3; do
  command -v "$t" >/dev/null 2>&1 || { echo "ci_invariants.sh: '$t' not found" >&2; exit 2; }
done
python3 -c "import chess, numpy" 2>/dev/null || { echo "ci_invariants.sh: python-chess and numpy are needed (pip install chess numpy)" >&2; exit 2; }
if [ $FULL = 1 ] && want tuner; then
  python3 -c "import scipy" 2>/dev/null || { echo "ci_invariants.sh: --full needs scipy (pip install scipy)" >&2; exit 2; }
fi
LOGS=${CI_LOGS:-$(mktemp -d "${TMPDIR:-/tmp}/zeval_ci.XXXXXX")}
B=$(mktemp -d "${TMPDIR:-/tmp}/zeval_cib.XXXXXX") || exit 2
mkdir -p "$LOGS"
trap 'rm -rf "$B"' EXIT
Q="--quick"; [ $FULL = 1 ] && Q=""
n=0
run() {  # run NAME COMMAND...: the command's output goes to $LOGS/NAME.txt; its last line is printed
  name=$1; shift
  n=$((n + 1))
  s=$(date +%s)
  "$@" > "$LOGS/$name.txt" 2>&1
  rc=$?
  printf '%-12s rc=%s %4ss  %s\n' "$name" "$rc" "$(($(date +%s) - s))" "$(tail -n 1 "$LOGS/$name.txt" | cut -c1-90)"
  if [ $rc != 0 ]; then
    echo "---- $name failed; the end of its log ($LOGS/$name.txt):"
    tail -n 30 "$LOGS/$name.txt"
    exit 1
  fi
}
if want smp; then  # Lazy SMP, thread units, the lock-free table
  run smp_equiv  python3 tests/t_smp_equiv.py
  run smp_vote   python3 tests/t_smp_vote.py
  run chshared   python3 tests/t_chshared.py
  run units      python3 tests/t_units.py
  run units_conc python3 tests/t_units_conc.py $Q
  run ttrace     python3 tests/t_ttrace.py
fi
if want search; then  # search and move generation invariants
  run b_ppv      sh tests/build1.sh "$B/zeval_ppv" -DPPVERIFY -DPPKING=0
  run b_ppvk     sh tests/build1.sh "$B/zeval_ppvk" -DPPVERIFY
  run b_ppvf     sh tests/build1.sh "$B/zeval_ppvf" -DPPVERIFY -DPPFAST=0
  run b_lmps     sh tests/build1.sh "$B/zeval_lmps"
  run b_corrx    sh tests/build1.sh "$B/zeval_corrx" -DCORR_X=0
  run b_see      sh tests/build1.sh "$B/zeval_see" -DSEETEST
  run b_se       sh tests/build1.sh "$B/zeval_se" -DSING=2 -DSEVERIFY -DSESTAT
  run b_tmc      sh tests/build1.sh "$B/zeval_tmc" -DTMCDBG
  run b_tmcm     sh tests/build1.sh "$B/zeval_tmcm" -DTMCDBG -DTM_MTG=0
  run b_tmcmt    sh tests/build1.sh "$B/zeval_tmcmt" -DTMCDBG -DTUNE
  run b_tune     sh tests/build1.sh "$B/zeval_tune" -DTUNE
  run ttfuzz     python3 tests/t_ttfuzz.py $Q
  run staged     python3 tests/t_staged.py $Q
  run ttfirst    python3 tests/t_ttfirst.py $Q
  run seereuse   python3 tests/t_seereuse.py
  run ppverify   python3 tests/t_ppverify.py "$B/zeval_ppv"
  run ppverify_k python3 tests/t_ppverify.py "$B/zeval_ppvk"
  run ppverify_f python3 tests/t_ppverify.py "$B/zeval_ppvf"   # pp_ok without the line filters of PPFAST
  run evpre      python3 tests/t_evpre.py
  run evq        python3 tests/t_evq.py   # QS_EVQ: the quiet test against the generator, the tree of the default
  run qsmcp      python3 tests/t_qsmcp.py   # QS_MCP: each decision against other data, the hint, the tree of QS_MCN 250 = QS_MCP=0
  run iirtt      python3 tests/t_iirtt.py   # IIR_HIT / IIR_TTD: IIR_TTDO 250 keeps the default tree, the switches change it, TTDPOISON
  run qthist     python3 tests/t_qthist.py   # QT_HIST: the attack set against the mailbox, its cache, the history index, 4 units
  run ccorr      python3 tests/t_ccorr.py   # CORR_CC: every entry against the undo stack, the trees, 4 units (CH_SHARED too), the clear
  run ordband    python3 tests/t_ordband.py   # move ordering scores: every class in its band, the assembler checks of the bands
  run pawnhist   python3 tests/t_pawnhist.py   # PAWN_HIST: the bucket against the mailbox, its cache, the clear, 4 units (CH_SHARED too)
  run capthist   python3 tests/t_capthist.py   # CAPT_HIST: the threat bit against the mailbox, the trees, 4 units, the clear
  run ordchk     python3 tests/t_ordchk.py     # ORD_CHK: the check squares against the mailbox, the band, the trees, 4 units
  run chkx       python3 tests/t_chkx.py   # CHKX / SE_NOSP: disc_chk against the mailbox, the in-check hint, CHKX_D -1 = the tree of CHKX 0
  run cycle      python3 tests/t_cycle.py --games 600   # CYCLE / SE_DBL: has_cycle against every move made, the cuckoo table, the exclusion search
  run epdraw     python3 tests/t_epdraw.py "$B/zeval_lmps"   # the en passant square in the key, the 50-move rule in quiescence
  run lmpskip    python3 tests/t_lmpskip.py --random 150 --golden 30   # LMPSKIP: predicted = dropped, every move once, the move count
  run moveprune  python3 tests/t_moveprune.py   # PR_PV, CHP_LD, SEE_CL: the test before the make = the test after it
  run lmps_smoke python3 tests/smoke_switches.py "$B/zeval_lmps" 100 0 clock   # LMPSKIP under a clock: legal moves, exit code 0
  run corrx_smoke python3 tests/smoke_switches.py "$B/zeval_corrx" 100 0 clock   # CORR_X 0 (the pawn correction table only): legal moves, exit code 0
  run see        python3 tests/t_see.py "$B/zeval_see"
  run singular   python3 tests/t_singular.py "$B/zeval_se"
  run tmcurve    python3 tests/t_tmcurve.py "$B/zeval_tmc"
  run tmcurve_mtg python3 tests/t_tmcurve.py "$B/zeval_tmcm" --mtg 0   # TM_MTG 0: the old limits with movestogo
  run tmcurve_t91 python3 tests/t_tmcurve.py "$B/zeval_tmcmt" --mtgk 700 --uciopt T91=700   # a -DTUNE build: TMM_K from T91
  run tmeffort   python3 tests/t_tmeffort.py   # TM_EFFORT 2: the nodes of every root move over all attempts, the factor, 3 threads
  run tune       env ENGINE="$B/zeval_tune" python3 tests/t_tune.py
  run spsa       env ENGINE="$B/zeval_tune" python3 tests/t_spsa.py   # tools/spsa.py: arithmetic, scheduling, stop and resume, engines that stay alive
  run ttr50      python3 tests/t_ttr50.py $Q
  run rootinfo   python3 tests/t_rootinfo.py
  run golden_all python3 tests/t_syzygy_off.py --golden
  run same_tree  python3 tests/prune_ab.py same build:-DLMPSKIP=0 "build:-DLMPSKIP=0 -DSEE_PQD=0" "build:-DLMPSKIP=0 -DPREPRUNE=0" --depth 10   # speed-only switches: the same tree (they turn LMPSKIP off)
  run same_evpre python3 tests/prune_ab.py same build:-DLMPSKIP=0 "build:-DLMPSKIP=0 -DEVPRE=0" "build:-DLMPSKIP=0 -DPPKING=0" "build:-DLMPSKIP=0 -DEVPRE=0 -DPPKING=0" --depth 10   # EVPRE / PPKING: the same tree (PPKING 0 changes the moves LMPSKIP drops)
  run same_evprl python3 tests/prune_ab.py same build: build:-DEVPRE=0 --depth 10   # EVPRE with LMPSKIP: the same tree
  run same_ppfast python3 tests/prune_ab.py same build: build:-DPPFAST=0 --depth 10   # PPFAST: the same tree
  run same_ppfst0 python3 tests/prune_ab.py same build:-DLMPSKIP=0 "build:-DLMPSKIP=0 -DPPFAST=0" --depth 10   # PPFAST without LMPSKIP: the same tree
  run same_pairs python3 tests/prune_ab.py same build:-DPAIRS_LAZY=0 build: --depth 10   # PAIRS_LAZY: the same tree (EV_PAIRS 1 is the default)
fi
if want eval; then  # the evaluation
  run b_ks2v     sh tests/build1.sh "$B/zeval_ks2v" -DKS2VERIFY
  run b_one      sh tests/build1.sh "$B/zeval_one"
  run ks2        python3 tests/t_ks2.py "$B/zeval_ks2v"
  run scmg       python3 tests/t_scmg.py
  run evspeed    python3 tests/t_evspeed.py
  run phash      python3 tests/t_phash.py
  run evhash     python3 tests/t_evhash.py
  run evselftest python3 tests/t_eval.py --engine "$B/zeval_one" --selftest
  run evbound    python3 tests/t_evbound.py
  run pairs      python3 tests/t_pairs.py --quick
  run ppairs     python3 tests/t_ppairs.py
  run kzone      python3 tests/t_kzone.py
fi
if want flags; then  # every documented build flag, switch default and candidate
  run flags      python3 tests/t_flags.py
fi
if want selftest; then  # the tests of the tests: a source change can leave the text patches of a self-test behind
  for f in tests/t_*.py; do
    grep -q -e '--selftest' "$f" && [ "$f" != tests/t_eval.py ] || continue        # (t_eval.py: part eval, it needs an engine)
    b=$(basename "$f" .py)
    run "st_${b#t_}" python3 "$f" --selftest
  done
fi
if [ $FULL = 1 ] && want tuner; then  # the tuning pipeline
  [ -x "$B/zeval_one" ] || run b_one sh tests/build1.sh "$B/zeval_one"
  run tunerself  python3 tuner/selftest.py --engine "$B/zeval_one" --build
  run tunermicro python3 tuner/micro_tests.py --engine "$B/zeval_one"
  run candself   python3 tuner/cand_report.py --selftest
  run ppself     python3 tuner/pp_report.py --selftest
  run ks2self    python3 tuner/fit_ks2.py --selftest
  run tabself    python3 tuner/fit_tables.py --selftest
  run promote    python3 tuner/at_promote.py --check
  run autotune   python3 tuner/at_tests.py --smoke
fi
[ "$n" -gt 0 ] || { echo "ci_invariants.sh: part $PART: no check ran" >&2; exit 1; }
echo "ci_invariants.sh: part $PART: $n checks passed (logs: $LOGS)"
