#!/usr/bin/env bash
# perf_profile.sh - hardware-counter profile of a Linux build of the engine (perf), with a short sanity check.  Informational: it prints
# numbers and notes; a speed decision between two builds is made with tests/bench_ab.py (same tree) or tests/prune_ab.py ttd (another tree).
#
# usage:  bash tests/perf_profile.sh [ENGINE]                       default: dist/zeval
#         SECTIONS="env stat" bash tests/perf_profile.sh dist/zeval  only some sections: env sanity stat topdown hash prof compare
#         COMPARE="old/zeval dist/zeval" bash tests/perf_profile.sh  the compare section for these Linux builds
# Env:    PERF=perf  OUT=dir  HASH=64  SDEPTH=19 (stat, compare)  HDEPTH=20 (hash sweep)  DEPTH=21 (profiles)  CPU=n (pin; default the last
#         one)  TIMEOUT=120 (seconds per search)
# Needs:  perf (linux-tools), binutils (objcopy, objdump for perf annotate), awk, bash 4.1+.  Hardware counters need a real machine (not a
#         VM / WSL) and kernel.perf_event_paranoid <= 2 (1 for kernel samples).  For steady numbers: the performance governor, turbo off,
#         the NMI watchdog off (it takes one counter):  sudo cpupower frequency-set -g performance;  sudo sysctl -w kernel.nmi_watchdog=0
#
# How it measures:
#   - Threads 1, Hash HASH, the engine pinned to one CPU (taskset).  Before every search: ucinewgame and isready, so the tables are
#     cleared and the memory of the hash table is touched before the measurement, as before a game.
#   - perf starts with its counters off (-D -1) and is switched on only for the search itself (--control: enable after the position is
#     set, disable at bestmove), so loading, table allocation and clearing do not count.
#   - The search is deterministic (Threads 1, fresh tables): the three counter groups of a position run the same tree, so their node
#     counts must be equal (this is checked), and no group needs counter multiplexing (a multiplexed count is flagged).
#   - Profiles use precise events (PEBS, :pp) when the CPU has them; without them a sample can land a few instructions after its cause
#     (skid), and the report says so.  The profiled copy of the engine has NASM's macro-local labels (..@N) removed from its symbol
#     table (same code), so every sample is counted in its function.
# Output: printed and saved to OUT/report.txt; perf data, annotations and engine logs stay in OUT/.
# When to use it (docs/README.md, section 3.1): to find where the time of the search goes (lower nps after a change, or before speed work
# on the hot code), on a real Linux machine.  It explains a speed difference; it does not decide one.
set -u
trap '' PIPE

ENGINE=${1:-${ENGINE:-dist/zeval}}
PERF=${PERF:-perf}
HASH=${HASH:-64}
SDEPTH=${SDEPTH:-19}
HDEPTH=${HDEPTH:-20}
DEPTH=${DEPTH:-21}
TIMEOUT=${TIMEOUT:-120}
SECTIONS=${SECTIONS:-"env sanity stat topdown hash prof"}
[ -n "${COMPARE:-}" ] && case " $SECTIONS " in *" compare "*) ;; *) SECTIONS="$SECTIONS compare";; esac
OUT=${OUT:-perf_out_$(date +%Y%m%d_%H%M%S)}
mkdir -p "$OUT" || { echo "cannot create $OUT"; exit 1; }
OUT=$(cd "$OUT" && pwd)
ENGINE=$(readlink -f "$ENGINE" 2>/dev/null || echo "$ENGINE")
[ -x "$ENGINE" ] || { echo "engine not found or not executable: $ENGINE"; exit 1; }
command -v "$PERF" >/dev/null 2>&1 || { echo "perf not found (Ubuntu: sudo apt install linux-tools-common linux-tools-generic linux-tools-\$(uname -r))"; exit 1; }
CPU=${CPU:-$(( $(nproc) - 1 ))}
PIN=""
command -v taskset >/dev/null 2>&1 && PIN="taskset -c $CPU"
REPORT="$OUT/report.txt"

PN=(startpos kiwipete middle endgame)
PA=("startpos"
    "fen r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
    "fen r1bq1rk1/pp2ppbp/2np1np1/8/3NP3/2N1BP2/PPPQ2PP/R3KB1R w KQ - 0 1"
    "fen 8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1")

FLAGS=()
HWOK=0
say()  { printf '\n==== %s ====\n' "$*"; }
ok()   { printf '  [ok] %s\n' "$*"; }
flag() { FLAGS+=("$*"); printf '  [!!] %s\n' "$*"; }
info() { printf '       %s\n' "$*"; }

# ---------------------------------------------------------------------------------------------------------------------------------------
# An engine session.  eng_start OUTFILE [perf subcommand and options]: starts the engine (under perf with its counters off and a control
# channel when perf arguments are given).  eng_send LINE..., eng_wait REGEX [COUNT], perf_on / perf_off, eng_stop.  Sets EPID (the started
# process), RC (exit code after eng_stop) and TIMED_OUT.
# ---------------------------------------------------------------------------------------------------------------------------------------
EPID=""; IFD=""; CFD=""; AFD=""; CUR=""; RC=0; TIMED_OUT=0; SESS=0
eng_start() {
    CUR=$1; shift
    SESS=$((SESS + 1))
    local base="$OUT/.s$$.$SESS"
    mkfifo "$base.in" || { RC=99; return 1; }
    TIMED_OUT=0; RC=0; CFD=""; AFD=""
    if [ $# -gt 0 ]; then
        mkfifo "$base.ctl" "$base.ack" || { RC=99; return 1; }
        exec {CFD}<>"$base.ctl"
        exec {AFD}<>"$base.ack"
        # shellcheck disable=SC2086
        $PIN "$PERF" "$@" -D -1 --control "fd:$CFD,$AFD" -- "$RUNBIN" <"$base.in" >"$CUR" 2>"$CUR.err" &
    else
        # shellcheck disable=SC2086
        $PIN "$RUNBIN" <"$base.in" >"$CUR" 2>"$CUR.err" &
    fi
    EPID=$!
    exec {IFD}>"$base.in"
    rm -f "$base.in" "$base.ctl" "$base.ack"            # the open descriptors keep the pipes
}
eng_send() { local l; for l in "$@"; do printf '%s\n' "$l" >&"$IFD"; done; }
eng_wait() {
    local re=$1 n=${2:-1} i=0 max=$(( TIMEOUT * 20 ))
    while [ "$(grep -c -E "$re" "$CUR" 2>/dev/null)" -lt "$n" ]; do
        kill -0 "$EPID" 2>/dev/null || return 1
        i=$((i + 1)); [ "$i" -gt "$max" ] && { TIMED_OUT=1; return 2; }
        sleep 0.05
    done
}
perf_ctl() {                                            # enable / disable, and wait for perf's acknowledgement
    [ -n "$CFD" ] || return 0
    local a=""
    printf '%s\n' "$1" >&"$CFD"
    read -r -t 10 -u "$AFD" a || flag "perf did not acknowledge '$1' (perf older than 5.9?)"
}
perf_on()  { perf_ctl enable; }
perf_off() { perf_ctl disable; }
eng_pid()  { local p; p=$(pgrep -P "$EPID" -n 2>/dev/null); echo "${p:-$EPID}"; }   # the engine itself (a child of perf, or EPID)
eng_stop() {
    local i=0
    printf 'quit\n' >&"$IFD" 2>/dev/null
    exec {IFD}>&-
    while kill -0 "$EPID" 2>/dev/null && [ "$i" -lt 60 ]; do sleep 0.05; i=$((i + 1)); done
    if kill -0 "$EPID" 2>/dev/null; then pkill -9 -P "$EPID" 2>/dev/null; kill -9 "$EPID" 2>/dev/null; TIMED_OUT=1; fi
    wait "$EPID" 2>/dev/null; RC=$?
    [ -n "$CFD" ] && exec {CFD}>&-
    [ -n "$AFD" ] && exec {AFD}>&-
    CFD=""; AFD=""
}
# eng_ready HASH [EXTRA UCI LINES...]: uci, options, ucinewgame, isready (the tables are cleared and touched)
eng_ready() {
    local h=$1; shift
    eng_send uci; eng_wait '^uciok' || return 1
    eng_send "setoption name Hash value $h" "$@" ucinewgame isready
    eng_wait '^readyok' || return 1
}
# measure OUTFILE POSITION GOLINE DONE_REGEX [perf args...]: one measured command on a fresh, ready engine (Hash $HASH unless H is set)
measure() {
    local out=$1 pos=$2 go=$3 done_re=$4; shift 4
    eng_start "$out" "$@" || return 1
    eng_ready "${H:-$HASH}" ${EXTRA:+"$EXTRA"} || { eng_stop; return 1; }
    eng_send "position $pos" isready; eng_wait '^readyok' 2
    perf_on
    eng_send "$go"; eng_wait "$done_re"
    perf_off
    [ -n "${AFTER:-}" ] && "$AFTER"
    eng_stop
}

# ---------------------------------------------------------------------------------------------------------------------------------------
last_info() { grep -E '^info depth [0-9]+ ' "$1" 2>/dev/null | grep -v ' currmove ' | tail -1; }
fld()  { awk -v k="$2" '{for (i = 1; i < NF; i++) if ($i == k) { print $(i + 1); exit }}' <<<"$1"; }
pv()   { awk -F, -v e="$2" '$0 !~ /^#/ && $3 ~ ("^" e "(:[a-zA-Z]+)?$") { print $1; exit }' "$1" 2>/dev/null; }
mux()  { awk -F, '$0 !~ /^#/ && $5 ~ /^[0-9.]+$/ && $5 + 0 < 99 { print $3 " " $5 "%" }' "$1" 2>/dev/null; }
div()  { awk -v a="${1:-}" -v b="${2:-}" -v s="${3:-1}" -v d="${4:-2}" \
             'BEGIN { if (a ~ /^[0-9.]+$/ && b ~ /^[0-9.]+$/ && b + 0 > 0) printf "%.*f", d, a / b * s; else printf "n/a" }'; }
isnum(){ [[ "${1:-}" =~ ^[0-9]+([.][0-9]+)?$ ]]; }
secs() { date +%s.%N; }
avail_mb() { awk '/MemAvailable/ { print int($2 / 1024) }' /proc/meminfo; }
vmstat_thp() { awk '$1 == "thp_fault_alloc" { a = $2 } $1 == "thp_fault_fallback" { f = $2 } END { print a + 0, f + 0 }' /proc/vmstat; }
rec_ok() { "$PERF" record -q -e "$1" -o "$OUT/.probe.data" -- true >/dev/null 2>&1; local r=$?; rm -f "$OUT/.probe.data"; return $r; }
rep_sym() { "$PERF" report -i "$1" --stdio --sort symbol -q 2>/dev/null |       # percent and symbol (the field after "[.]")
             awk '/^ *[0-9.]+%/ { p = $1; sub("%", "", p); for (i = 2; i < NF; i++) if ($i == "[.]" || $i == "[k]") { print p, $(i + 1); break } }'; }
top_fn() { rep_sym "$1" | awk -v n="${2:-20}" '{ t += $1; if (k < n) { printf "    %6.2f%%  %s\n", $1, $2; k++ } }
                  END { printf "    %6.2f%%  (all samples in the report)\n", t }'; }
rec_ev() { "$PERF" evlist -i "$1" 2>/dev/null | grep -v '^dummy' | head -1; }   # the event perf really recorded (it may fall back)

# ---------------------------------------------------------------------------------------------------------------------------------------
sec_env() {
    say "ENVIRONMENT"
    echo "kernel    : $(uname -r)"
    echo "cpu       : $(lscpu 2>/dev/null | awk -F: '/Model name/ { gsub(/^ +/, "", $2); print $2; exit }')"
    echo "logical   : $(nproc) cpus, $(lscpu 2>/dev/null | awk -F: '/Thread\(s\) per core/ { gsub(/ /, "", $2); print $2 }') thread(s)/core; engine pinned to cpu $CPU${PIN:+ (taskset)}"
    echo "caches    : $(lscpu 2>/dev/null | awk -F: '/L[123][di]? cache/ { gsub(/^ +/, "", $2); printf "%s=%s  ", $1, $2 }')"
    echo "perf      : $("$PERF" --version 2>&1)"
    local par g nt bo nmi thp
    par=$(cat /proc/sys/kernel/perf_event_paranoid 2>/dev/null)
    g=$(cat "/sys/devices/system/cpu/cpu$CPU/cpufreq/scaling_governor" 2>/dev/null)
    nt=$(cat /sys/devices/system/cpu/intel_pstate/no_turbo 2>/dev/null); bo=$(cat /sys/devices/system/cpu/cpufreq/boost 2>/dev/null)
    nmi=$(cat /proc/sys/kernel/nmi_watchdog 2>/dev/null)
    thp=$(cat /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null)
    echo "paranoid  : ${par:-n/a}    governor: ${g:-n/a}    turbo: $( [ "$nt" = 1 ] && echo off || { [ "$bo" = 0 ] && echo off || echo "on/unknown"; } )    nmi_watchdog: ${nmi:-n/a}"
    echo "THP       : ${thp:-n/a}  (defrag: $(cat /sys/kernel/mm/transparent_hugepage/defrag 2>/dev/null))"
    echo "MemAvail  : $(avail_mb) MB"
    echo "engine    : $ENGINE ($(stat -c %s "$ENGINE") bytes, sha256 $(sha256sum "$ENGINE" | cut -c1-16))"
    [ -n "$par" ] && [ "$par" -gt 2 ] && flag "perf_event_paranoid=$par blocks perf for normal users: sudo sysctl -w kernel.perf_event_paranoid=1"
    if "$PERF" stat -x, -e cycles,instructions -- true 2>&1 | grep -qE '^[0-9]+,'; then HWOK=1; ok "hardware counters work"
    else HWOK=0; flag "no hardware counters (virtual machine, WSL or paranoid): the counter columns show n/a, profiles use cpu-clock"; fi
    [ -n "$g" ] && [ "$g" != performance ] && info "governor '$g': for steadier numbers  sudo cpupower frequency-set -g performance"
    [ "$nmi" = 1 ] && info "the NMI watchdog holds one hardware counter: sudo sysctl -w kernel.nmi_watchdog=0 while profiling"
    [ -z "$PIN" ] && info "taskset not found: the engine is not pinned to one cpu"
    RUNBIN=$ENGINE
    eng_start "$OUT/uci.out"; eng_send uci; eng_wait '^uciok'; eng_stop
    grep -E '^(id|option)' "$OUT/uci.out" | sed 's/^/       /'
}

# ---------------------------------------------------------------------------------------------------------------------------------------
sec_sanity() {
    say "SANITY"
    RUNBIN=$ENGINE
    local i ns=() a b got

    for i in 1 2 3; do measure "$OUT/det$i.out" startpos "go depth 17" '^bestmove'; ns+=("$(fld "$(last_info "$OUT/det$i.out")" nodes)"); done
    if [ -n "${ns[0]}" ] && [ "${ns[0]}" = "${ns[1]}" ] && [ "${ns[1]}" = "${ns[2]}" ]; then ok "T1 determinism: 3 runs of depth 17, ${ns[0]} nodes each"
    else flag "T1 not deterministic (nodes ${ns[*]}): a single-thread search on fresh tables must repeat itself"; fi

    eng_start "$OUT/newgame.out"; eng_ready "$HASH"
    eng_send "position startpos" "go depth 14"; eng_wait '^bestmove'
    eng_send ucinewgame isready; eng_wait '^readyok' 2
    eng_send "position startpos" "go depth 14"; eng_wait '^bestmove' 2; eng_stop
    a=$(grep -E '^info depth 14 ' "$OUT/newgame.out" | grep -v currmove | sed -n 1p); b=$(grep -E '^info depth 14 ' "$OUT/newgame.out" | grep -v currmove | sed -n 2p)
    if [ -n "$a" ] && [ "$(fld "$a" nodes)" = "$(fld "$b" nodes)" ]; then ok "T2 ucinewgame resets the search state ($(fld "$a" nodes) nodes both times)"
    else flag "T2 the search after ucinewgame differs ($(fld "$a" nodes) / $(fld "$b" nodes) nodes): a table is not cleared"; fi

    measure "$OUT/mate1.out" "fen 6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1" "go depth 8" '^bestmove'
    if grep -q 'score mate 1 ' "$OUT/mate1.out" && grep -q '^bestmove d1d8' "$OUT/mate1.out"; then ok "T3 mate in 1 (d1d8)"; else flag "T3 mate in 1 not found: $(last_info "$OUT/mate1.out")"; fi
    measure "$OUT/stale.out" "fen 7k/5Q2/6K1/8/8/8/8/8 b - - 0 1" "go depth 8" '^bestmove'
    if [ "$TIMED_OUT" = 0 ] && grep -q '^bestmove' "$OUT/stale.out"; then ok "T3 stalemate: $(grep '^bestmove' "$OUT/stale.out")"; else flag "T3 stalemate: no answer (rc $RC)"; fi

    local pn=(startpos kiwipete pos3 pos4 pos5 pos6) pd=(5 4 5 4 4 4) pe=(4865609 4085603 674624 422333 2103487 3894594)
    local pf=("startpos" "${PA[1]}" "fen 8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1"
              "fen r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1"
              "fen rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8"
              "fen r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10") bad=0
    for i in "${!pn[@]}"; do
        measure "$OUT/perft_${pn[$i]}.out" "${pf[$i]}" "perft ${pd[$i]}" '^Nodes searched'
        got=$(awk '/^Nodes searched/ { print $3 }' "$OUT/perft_${pn[$i]}.out")
        [ "$got" = "${pe[$i]}" ] || { flag "T4 perft ${pn[$i]} depth ${pd[$i]}: ${got:-none}, expected ${pe[$i]}: move generation"; bad=1; }
    done
    [ "$bad" = 0 ] && ok "T4 perft: ${#pn[@]} positions match the known counts"

    local t0 t1
    eng_start "$OUT/stop.out"; eng_ready "$HASH"; eng_send "position startpos" "go infinite"; sleep 1
    t0=$(secs); eng_send stop; eng_wait '^bestmove'; t1=$(secs); eng_stop
    t1=$(awk -v a="$t0" -v b="$t1" 'BEGIN { printf "%.2f", b - a }')
    if grep -q '^bestmove' "$OUT/stop.out" && awk -v t="$t1" 'BEGIN { exit !(t < 0.5) }'; then ok "T5 stop answered in ${t1} s"; else flag "T5 stop: ${t1} s or no bestmove"; fi

    local tmax th
    tmax=$(grep -E '^option name Threads ' "$OUT/uci.out" 2>/dev/null | sed -E 's/.* max ([0-9]+).*/\1/')
    for th in 2 4; do
        [ -n "$tmax" ] && [ "$th" -le "$tmax" ] && [ "$th" -le "$(nproc)" ] || continue
        PIN_SAVE=$PIN; PIN=""
        EXTRA="setoption name Threads value $th" measure "$OUT/smp$th.out" startpos "go movetime 1500" '^bestmove'
        PIN=$PIN_SAVE
        if [ "$TIMED_OUT" = 0 ] && [ "$RC" -eq 0 ] && grep -q '^bestmove' "$OUT/smp$th.out"; then ok "T6 Threads $th: bestmove, clean exit"
        else flag "T6 Threads $th: hang or crash (rc $RC)"; fi
    done
}

# ---------------------------------------------------------------------------------------------------------------------------------------
sec_stat() {
    say "COUNTERS  (fixed depth $SDEPTH, Hash $HASH MB, the search only; per position three runs of the same tree)"
    RUNBIN=$ENGINE
    printf '  %-9s %9s %6s %5s %5s %7s %7s %6s %6s %6s %6s %6s\n' position nodes ms Mnps IPC cyc/nd ins/nd brMPKI L1MPKI LLCMPK TLBMPK faults
    local k g ev name f li nodes ms n2 n3 cyc ins bm l1m llc dtm pfl m
    for k in "${!PN[@]}"; do
        name=${PN[$k]}
        for g in A B C; do
            case $g in
                A) ev=cycles,instructions,branches,branch-misses;;
                B) ev=L1-dcache-loads,L1-dcache-load-misses,LLC-loads,LLC-load-misses;;
                C) ev=dTLB-loads,dTLB-load-misses,page-faults,task-clock;;
            esac
            measure "$OUT/stat_${name}_$g.out" "${PA[$k]}" "go depth $SDEPTH" '^bestmove' stat -x, -o "$OUT/stat_${name}_$g.perf" -e "$ev"
            m=$(mux "$OUT/stat_${name}_$g.perf"); [ -n "$m" ] && flag "stat $name: counters multiplexed ($m): the values are estimates"
        done
        f="$OUT/stat_${name}"
        li=$(last_info "${f}_A.out"); nodes=$(fld "$li" nodes); ms=$(fld "$li" time)
        n2=$(fld "$(last_info "${f}_B.out")" nodes); n3=$(fld "$(last_info "${f}_C.out")" nodes)
        [ "$nodes" = "$n2" ] && [ "$nodes" = "$n3" ] || flag "stat $name: the three runs searched different trees ($nodes / $n2 / $n3 nodes)"
        cyc=$(pv "${f}_A.perf" cycles); ins=$(pv "${f}_A.perf" instructions); bm=$(pv "${f}_A.perf" branch-misses)
        l1m=$(pv "${f}_B.perf" L1-dcache-load-misses); llc=$(pv "${f}_B.perf" LLC-load-misses)
        dtm=$(pv "${f}_C.perf" dTLB-load-misses); pfl=$(pv "${f}_C.perf" page-faults)
        printf '  %-9s %9s %6s %5s %5s %7s %7s %6s %6s %6s %6s %6s\n' "$name" "$nodes" "$ms" "$(div "$nodes" "$ms" 0.001)" "$(div "$ins" "$cyc")" \
            "$(div "$cyc" "$nodes" 1 0)" "$(div "$ins" "$nodes" 1 0)" "$(div "$bm" "$ins" 1000)" "$(div "$l1m" "$ins" 1000)" \
            "$(div "$llc" "$ins" 1000)" "$(div "$dtm" "$ins" 1000)" "${pfl:-n/a}"
    done
    info "cyc/nd, ins/nd = per node; MPKI = events per 1000 instructions; faults = page faults during the search (the hash table is"
    info "touched by ucinewgame before it, so this count does not grow with Hash).  A search makes many data-dependent branches: a branch"
    info "miss rate of a few per cent is normal."
}

# ---------------------------------------------------------------------------------------------------------------------------------------
# td_level TITLE GROUP...: the first metric group of the list that this perf knows for this CPU, measured on one search of startpos; prints
# its tma_* metrics.  A level needs more events than the CPU has counters, so perf multiplexes them and a value can even fall outside
# 0 .. 100 %.  Then every metric of the level is measured again alone (the search is the same tree each time): "~" = still multiplexed
# when alone (an estimate), "n/a" = no valid value.
td_mux()   { grep -qE '\(([0-9]|[1-9][0-9])\.[0-9]+%\)' "$1"; }
td_parse() { awk '/#.*%[ ]+tma_/ { sub(/.*# */, ""); print $1, $3 }' "$1"; }
td_valid() { awk -v v="$1" 'BEGIN { exit !(v ~ /^-?[0-9.]+$/ && v + 0 >= 0 && v + 0 <= 100) }'; }
td_level() {
    local title=$1 g grp="" f line val name bad=0 mark solo; shift
    for g in "$@"; do "$PERF" stat -M "$g" -o "$OUT/.td.probe" -- true >/dev/null 2>&1 && { grp=$g; break; }; done
    rm -f "$OUT/.td.probe"
    [ -z "$grp" ] && { info "$title: no metric group ($*) in this perf for this CPU (skipped)"; return; }
    f="$OUT/topdown_$grp"
    measure "$f.out" startpos "go depth $SDEPTH" '^bestmove' stat -M "$grp" -o "$f.perf"
    local rows=(); mapfile -t rows < <(td_parse "$f.perf")
    [ ${#rows[@]} -eq 0 ] && { info "$title ($grp): perf printed no tma_* values (see $f.perf)"; return; }
    td_mux "$f.perf" && bad=1
    for line in "${rows[@]}"; do td_valid "${line%% *}" || bad=1; done
    echo "  $title  ($grp, $(fld "$(last_info "$f.out")" nodes) nodes)$([ $bad = 1 ] && echo ': multiplexed, every metric measured again alone')"
    for line in "${rows[@]}"; do
        val=${line%% *}; name=${line##* }; mark=" "
        if [ $bad = 1 ]; then
            solo="$OUT/topdown_$name"
            measure "$solo.out" startpos "go depth $SDEPTH" '^bestmove' stat -M "$name" -o "$solo.perf"
            val=$(td_parse "$solo.perf" | awk -v n="$name" '$2 == n { print $1; exit }')
            td_mux "$solo.perf" && mark="~"
        fi
        if td_valid "${val:-x}"; then printf '    %6s %%%s %s\n' "$val" "$mark" "$name"; else printf '    %8s  %s\n' "n/a" "$name"; fi
    done
}
sec_topdown() {
    say "TOP-DOWN  (startpos, fixed depth $SDEPTH, Hash $HASH MB, the search only; each level is a run of its own, the same tree)"
    RUNBIN=$ENGINE
    [ "$HWOK" = 1 ] || { info "needs hardware counters (skipped)"; return; }
    td_level "Level 1" TopdownL1 PipelineL1
    td_level "Level 2" TopdownL2 PipelineL2
    td_level "Level 3" TopdownL3
    info "frontend_bound -> fetch_latency (icache_misses, itlb_misses, branch_resteers, dsb_switches, lcp, ms_switches) or"
    info "fetch_bandwidth (mite, dsb); bad_speculation -> branch_mispredicts or machine_clears; backend_bound -> memory_bound or"
    info "core_bound; retiring -> light / heavy operations.  Levels 1 and 2 are percent of the pipeline slots and add up to their"
    info "parent; the level 3 items of the frontend (mite, dsb, icache / itlb misses, branch_resteers, dsb_switches, lcp, ms_switches) and of"
    info "the backend (l1 / l2 / l3 / dram / store bound) are percent of the cycles, not of the slots: they need not add up to their parent."
}

# ---------------------------------------------------------------------------------------------------------------------------------------
tt_thp() {                                              # AFTER hook: huge pages of the mapping of the hash table (Size = H MB)
    local p; p=$(eng_pid)
    awk -v want=$(( H * 1024 )) '/^[0-9a-f]+-[0-9a-f]+ / { inmap = 0 } $1 == "Size:" { inmap = ($2 == want) }
         inmap && $1 == "AnonHugePages:" { print $2; exit }' "/proc/$p/smaps" 2>/dev/null > "$CUR.thp"
}
sec_hash() {
    say "HASH SIZES  (fixed depth $HDEPTH, the search only; TT_THP = kB of the table on huge pages, thp = huge page faults / fallbacks)"
    RUNBIN=$ENGINE
    local thpmode; thpmode=$(sed -n 's/.*\[\(.*\)\].*/\1/p' /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null)
    printf '  %-9s %6s %9s %6s %5s %5s %6s %6s %6s %10s %9s\n' position hashMB nodes ms Mnps IPC LLCMPK TLBMPK faults TT_THP thp
    local k h f li nodes ms cyc ins llc dtm pfl thp a0 f0 a1 f1
    for k in 0 1; do
        for h in 16 64 256 1024; do
            [ "$(( $(avail_mb) / 3 ))" -lt "$h" ] && { info "Hash $h MB skipped (not enough free memory)"; continue; }
            f="$OUT/hash_${PN[$k]}_$h"
            read -r a0 f0 < <(vmstat_thp)
            H=$h AFTER=tt_thp measure "$f.out" "${PA[$k]}" "go depth $HDEPTH" '^bestmove' stat -x, -o "$f.perf" \
                -e cycles,instructions,LLC-load-misses,dTLB-load-misses,page-faults
            read -r a1 f1 < <(vmstat_thp)
            li=$(last_info "$f.out"); nodes=$(fld "$li" nodes); ms=$(fld "$li" time)
            cyc=$(pv "$f.perf" cycles); ins=$(pv "$f.perf" instructions); llc=$(pv "$f.perf" LLC-load-misses)
            dtm=$(pv "$f.perf" dTLB-load-misses); pfl=$(pv "$f.perf" page-faults); thp=$(cat "$f.out.thp" 2>/dev/null)
            printf '  %-9s %6s %9s %6s %5s %5s %6s %6s %6s %10s %9s\n' "${PN[$k]}" "$h" "$nodes" "$ms" "$(div "$nodes" "$ms" 0.001)" \
                "$(div "$ins" "$cyc")" "$(div "$llc" "$ins" 1000)" "$(div "$dtm" "$ins" 1000)" "${pfl:-n/a}" "${thp:-n/a}" "$((a1 - a0))/$((f1 - f0))"
            if [ "$thpmode" = always ] || [ "$thpmode" = madvise ]; then
                if isnum "${thp:-}" && [ "$thp" -lt $(( h * 512 )) ]; then
                    flag "Hash $h MB: $thp of $(( h * 1024 )) kB on huge pages ($((f1 - f0)) fallbacks: the kernel found no free 2 MB pages). tests/t_hugepage.py checks the engine side"
                fi
            fi
        done
    done
    info "The tree changes with the table size, so compare Mnps and the per-instruction columns, not the node counts."
}

# ---------------------------------------------------------------------------------------------------------------------------------------
sec_prof() {
    say "PROFILES  (kiwipete, depth $DEPTH, Hash $HASH MB, the search only)"
    RUNBIN="$OUT/engine.prof"
    if command -v objcopy >/dev/null 2>&1 &&
       objcopy --wildcard --strip-symbol='..@*' --strip-symbol='[A-Za-z_]*.*' "$ENGINE" "$RUNBIN" 2>/dev/null; then
        chmod +x "$RUNBIN"
        info "profiled copy: $RUNBIN (the same code; NASM's local labels (name.label, ..@N) removed from the symbol table)"
    else RUNBIN=$ENGINE; info "objcopy not found: NASM's local labels stay in the profile as entries of their own"; fi
    local ev d sym note
    ev=""; for d in cycles:upp cycles:u cpu-clock:u cpu-clock; do rec_ok "$d" && { ev=$d; break; }; done
    [ -z "$ev" ] && { flag "perf record does not work here (paranoid?): profiles skipped"; RUNBIN=$ENGINE; return; }
    d="$OUT/cycles.data"
    measure "$OUT/prof_cycles.out" "${PA[1]}" "go depth $DEPTH" '^bestmove' record -q -F 4999 -e "$ev" -o "$d"
    echo "  -- time by function  (event $(rec_ev "$d"))"
    top_fn "$d" 22
    for sym in $(rep_sym "$d" | awk '$2 !~ /unknown|^0x/ { print $2 }' | head -6); do
        "$PERF" annotate -i "$d" --stdio -M intel -s "$sym" 2>/dev/null | head -400 > "$OUT/annotate_${sym}.txt"
    done
    info "annotated hot functions: $OUT/annotate_*.txt"

    if [ "$HWOK" = 1 ]; then
        ev=""; for d in branch-misses:upp branch-misses:u; do rec_ok "$d" && { ev=$d; break; }; done
        if [ -n "$ev" ]; then
            note=""; case $ev in *pp) ;; *) note="  (not precise: a sample can land a few instructions after the branch)";; esac
            d="$OUT/branch.data"
            measure "$OUT/prof_branch.out" "${PA[1]}" "go depth $DEPTH" '^bestmove' record -q -e "$ev" -c 20011 -o "$d"
            echo "  -- branch mispredictions by function  (event $(rec_ev "$d"))$note"
            top_fn "$d" 14
        fi
        ev=""; for d in mem_load_uops_retired.l3_miss:upp mem_load_retired.l3_miss:upp LLC-load-misses:u; do rec_ok "$d" && { ev=$d; break; }; done
        if [ -n "$ev" ]; then
            note=""; case $ev in *pp) ;; *) note="  (not precise: skid moves a miss to the code after the load, e.g. from tt_probe into eval)";; esac
            d="$OUT/llc.data"
            measure "$OUT/prof_llc.out" "${PA[1]}" "go depth $DEPTH" '^bestmove' record -q -e "$ev" -c 1009 -o "$d"
            echo "  -- last-level-cache misses by function  (event $(rec_ev "$d"))$note"
            top_fn "$d" 14
        fi
    else info "branch and cache-miss profiles need hardware counters (skipped)"; fi

    ev=""; for d in cycles:upp cycles:u cpu-clock:u cpu-clock; do rec_ok "$d" && { ev=$d; break; }; done
    d="$OUT/perft.data"
    local t0 t1 got
    t0=$(secs)
    measure "$OUT/prof_perft.out" "${PA[1]}" "perft 5" '^Nodes searched' record -q -F 4999 -e "$ev" -o "$d"
    t1=$(secs); got=$(awk '/^Nodes searched/ { print $3 }' "$OUT/prof_perft.out")
    if [ "$got" = 193690690 ]; then ok "perft kiwipete 5 = $got"; else flag "perft kiwipete 5: ${got:-none}, expected 193690690: move generation"; fi
    echo "  -- move generation only  (perft 5 on kiwipete; no search, no evaluation)"
    top_fn "$d" 10
    RUNBIN=$ENGINE
}

# ---------------------------------------------------------------------------------------------------------------------------------------
sec_compare() {
    say "COMPARE  (depth $SDEPTH; another build may search another tree: compare cyc/nd and ins/nd, decide with bench_ab / prune_ab ttd)"
    printf '  %-30s %-9s %9s %6s %5s %5s %7s %7s\n' binary position nodes ms Mnps IPC cyc/nd ins/nd
    local f k o li nodes ms cyc ins keep=$ENGINE
    for f in ${COMPARE:-}; do
        [ -x "$f" ] && [ "$(head -c4 "$f" | tail -c3)" = ELF ] || { info "skipped $f (not a Linux executable)"; continue; }
        ENGINE=$(readlink -f "$f"); RUNBIN=$ENGINE
        for k in 0 1; do
            o="$OUT/cmp_$(basename "$f")_${PN[$k]}"
            measure "$o.out" "${PA[$k]}" "go depth $SDEPTH" '^bestmove' stat -x, -o "$o.perf" -e cycles,instructions
            li=$(last_info "$o.out"); nodes=$(fld "$li" nodes); ms=$(fld "$li" time)
            cyc=$(pv "$o.perf" cycles); ins=$(pv "$o.perf" instructions)
            printf '  %-30s %-9s %9s %6s %5s %5s %7s %7s\n' "$(basename "$f")" "${PN[$k]}" "$nodes" "$ms" "$(div "$nodes" "$ms" 0.001)" \
                "$(div "$ins" "$cyc")" "$(div "$cyc" "$nodes" 1 0)" "$(div "$ins" "$nodes" 1 0)"
        done
    done
    ENGINE=$keep; RUNBIN=$ENGINE
}

# ---------------------------------------------------------------------------------------------------------------------------------------
main() {
    echo "perf_profile.sh  $(date)   engine: $ENGINE   output: $OUT"
    RUNBIN=$ENGINE
    local s
    for s in $SECTIONS; do
        case $s in
            env) sec_env;; sanity) sec_sanity;; stat) sec_stat;; topdown) sec_topdown;; hash) sec_hash;; prof) sec_prof;; compare) sec_compare;;
            *) echo "unknown section: $s";;
        esac
    done
    say "NOTES"
    if [ "${#FLAGS[@]}" -eq 0 ]; then echo "  nothing flagged"; else printf '  [!!] %s\n' "${FLAGS[@]}"; fi
    echo
    echo "Raw data and logs: $OUT/  (this report: $REPORT)"
}

main 2>&1 | tee "$REPORT"
