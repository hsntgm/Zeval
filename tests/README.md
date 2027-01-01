# Tests

The scripts in this folder check the engine: exact search reproduction, move generation, the UCI protocol, time management, the
evaluation, Lazy SMP and the transposition table. They also include tools for matches, benchmarks and diagnostics.

## Setup

- **Python 3.8 or newer.** Most scripts need `python-chess` (`pip install chess`); `t_div.py` needs `numpy`; `t_smp.py` uses `psutil` on Windows.
- **The engine.** Build it first (`sh build/build.sh` or `build\build.bat`). Without an argument, the scripts use `zeval` (`zeval.exe` on Windows) in the
  current folder, then in the root of the checkout, then in `dist/`. Set `ENGINE` to test another build:
  `ENGINE=/path/to/zeval python3 tests/t_uci.py`. `ENGINE` may also be a command line such as `"wine zeval.exe"`.
- **Test builds.** Scripts marked *build* compile their own instrumented engine in a temporary folder. They need Linux, `nasm` and `ld`
  (some also `nm` and `objdump`). The release binaries are never touched.
- **Exit codes.** `0` = passed, `1` = a check failed, `2` = the engine or a tool could not be run. Scripts marked *report* print numbers and
  have no pass/fail threshold.

## Quick check after a change

```sh
python3 tests/t_golden.py        # fixed-depth search identical to the reference
python3 tests/t_perft.py         # move generation
python3 tests/t_uci.py           # UCI protocol
python3 tests/t_ponder.py        # go ponder, ponderhit, stop
python3 tests/t_robust.py        # command queueing, long input, malformed FEN
python3 tests/t_pv.py            # info lines, PV, bestmove / ponder
python3 tests/t_timecontrol.py   # every kind of go returns
```

After a change of the evaluation, also run `python3 tests/t_eval.py`, `python3 tests/t_mirror.py` (random endgames; add EPD or game files for
a full scan) and `python3 tuner/check_eval.py`.

Before a push, `sh tools/ci_invariants.sh` runs every check that needs its own test build, as the CI does (`tools/README.md`, Continuous integration).

On Windows, `verify.bat` runs the core checks (search reference, robustness, info lines, time controls, a short clock game). `verify_smp.bat` and `verify_units.bat` also need the test builds made
by `tools\build_testbuilds.bat` (Linux: `sh tools/build_testbuilds.sh`).

## Search and move generation

| Script | What it checks |
|---|---|
| `t_golden.py` | 60 positions at depth 8: score, nodes and best move of every iteration must equal a recorded reference (`golden_depth8*.json`, one per build variant, listed in the script). |
| `t_identical.py` | Two builds (e.g. Linux and Windows) give identical search output on the same positions. |
| `t_perft.py` | Move generation against python-chess (divide, 400 positions), plus the published perft totals of the six standard positions. |
| `t_epdraw.py` | The en passant square is kept after a move and from a FEN exactly when a capture there is legal (python-chess, 3,000 double pushes), the repetition of such a position scores 0, and quiescence knows the 50-move rule and a mate on the 100th half-move. `--selftest` (Linux). |
| `t_ttage.py` | 130 identical searches in one process give identical trees (regression test for the table age counter). |
| `t_phash.py` | *build* Without the pawn cache (`-DEV_PHASH=0`; the default has it, with `EV_PPAIRS`), with the attack maps and with a 16-entry cache the evaluation searches the same trees as the default. |
| `t_evhash.py` | *build* The evaluation cache (`EV_HASH`): off, with 2 entries and with every hit evaluated again (`EVHVERIFY`, exit 45), also from the endgame starts and with `EV_ENDG3` 1, the search is the one of the default; a deliberate fault must be found; prints the hit rate. |
| `t_ppairs.py` | *build* `EV_PPAIRS` with random pawn-pair values: `check_eval.py` 0 mismatches with and without the pawn cache, colour mirror, the same tree with every cache size; three faults (`-DPPBREAK=1..3`) must be caught. |
| `t_kzone.py` | *build* `EV_KZONE` (on by default): the roots reach every capture class, castling, en passant and promotion and all 304 zone changes of a king; `check_eval.py` 0 mismatches with and without `EV_PAIRS`, colour mirror, perft with `verify`, a `-DPAIRVERIFY` build (exit 22) also in helper units; nine faults put into the source must be caught. |

## UCI protocol and robustness

| Script | What it checks |
|---|---|
| `t_uci.py` | 78 protocol checks: handshake, options, whitespace, `position` variants, every `go` limit, `searchmoves`, stop / quit / EOF, Hash, Clear Hash. |
| `t_ponder.py` | `go ponder` / `ponderhit` / `stop` with 1 and 4 threads: no bestmove before ponderhit, the clock from the `go`, searching on after the time is up, finished games, races, EOF. |
| `t_pv.py` | Format and range of every info line, legality of the whole PV, bestmove = PV[0], ponder = PV[1], mate distances, currmove, hashfull. |
| `t_matedist.py` | Report (not a gate): random endgames with a forced mate in 1 or 2; how often the shortest mate with a correct first move is announced under `go depth`, `go movetime` and a clock (python-chess reference). Exit 1 only for an unsound answer. |
| `t_robust.py` | Commands queued behind a running search, `go infinite` waits for `stop`, a 1160-ply move list, console-mode repetition draw, malformed FEN. |
| `t_memsafety.py` | Game history beyond the undo stack, an absurd perft depth, malformed or impossible en-passant fields, pawns on rank 1 / 8 and 300 malformed FEN strings: no crash, no false capture. |
| `t_stress.py` | 200 random positions with short searches: a legal bestmove, the position unchanged afterwards, latency. |
| `t_tactics.py` | 15 small tactical positions (mates, also on the 100th half-move; hanging pieces, promotion) at 600 ms: a quick tripwire. |

## Time management

| Script | What it checks |
|---|---|
| `t_timecontrol.py` | 14 `go` variants (clocks from 5 s down to 0 and negative, movetime, depth, infinite): every one ends with a bestmove. |
| `t_tmclock.py` | Short games on a real clock (`--mtg K`: a repeating control of K moves): legal moves, no flag fall; prints time per move. Use it to compare time-management builds. |
| `t_tmcurve.py` | The soft and hard limits of 1500 clock situations against a Python model of the formula (with movestogo the `TM_MTG` formula; `--mtg 0` for a `-DTM_MTG=0` build). Needs a `-DTMCDBG` build (see the script). |
| `t_tmeffort.py` | *build* `TM_EFFORT` 2: `go depth` unchanged; the nodes of the root moves over all attempts add up to those of the search, the time factor is the one of the formula (1 and 3 threads, a `-DTUNE` build with other values of T103 and T104); a source that counts only the last attempt must be caught. |

## Evaluation

| Script | What it checks |
|---|---|
| `t_eval.py` | Colour symmetry, incremental vs. from-scratch evaluation, tempo. `--selftest` (*build*) proves that broken evaluations are caught. |
| `t_mirror.py` | Colour symmetry of the evaluation on large position sets: EPD files, the games of `match.py --save-games`, random endgames of 35 material sets (about 50 seconds for 5 million positions on two cores). It finds rules that misfire only in rare cases (an exact tie, a scale rule, a special endgame), which the 1500 positions of `t_eval.py` miss. Run it after a change of the taper, the scale factor, the special endgames or any rule that picks a strong side; with an off-by-default switch you change turned on (`--engine` that build); and before a release on all data at hand. `--out` writes the asymmetric positions for `tuner/check_eval.py --fens`. |
| `t_div.py` | The divisions by a constant (taper, correction history update, `EV_SCMG` factor) equal exact integer division for every possible numerator. |
| `t_ks2.py` | `EV_KS2`: every value of the king safety core (attackers, checks, blockers, flank, shelter, danger, packed scores) against the python-chess reference `tuner/ks2.py`, each position evaluated twice so that the shelter cache is checked too; positions above the danger limit `KS2_DMAX`. Needs a `-DKS2VERIFY` build (see the script). |
| `t_endgames.py` | *report* Self-play from won and drawn basic endgames (KQK, KRK, KBNK, KPK, KBPK): conversions and holds per build. |

## Endgame tablebases

`t_syzygy.py`, `t_tbsearch.py`, `t_tbroot.py` and `t_tbspeed.py` need an engine with `SYZYGY` 1, the default build (the checks
with 2 threads a multi-unit one, `build/build.sh`), and a directory of Syzygy files (`--tb DIR`; `sh tools/get_syzygy.sh DIR` fetches the
3 to 5 men and checks them against `syzygy345.sha256`); the references come from python-chess. `tools/ci_tables.sh` runs them as CI does.
`t_syzygy_off.py` and `t_evbound.py` build their own engines. Run the first three also with a `-DTBVERIFY` build: a
probe that changes the position stops it (exit code 20).

| Script | What it checks |
|---|---|
| `t_syzygy.py` | Options, file scan and `SyzygyPath` forms, invalid files, unmapping; on Linux the material index, the decided bound and the clearing of the transposition table when the bound changes, in memory. `--raw` / `--dtz`: the stored WDL / DTZ values; `--probe`: WDL and DTZ with captures resolved (en passant, check, mate, stalemate); `--fuzz`: damaged files never crash. Run after any change of `src/p8_tb.asm` or of the Windows file calls, on both systems. |
| `t_syzygy_off.py` | The tablebase code changes nothing else. `--eq REF [--full]`: the default and every flag set, each with `-DSYZYGY=0 -DTT_R50=0`, build byte-identical to REF. `--golden [--tb DIR]`: the golden references with `SYZYGY` 1 and no tables, and with tables at `SyzygyProbeLimit` 0. |
| `t_tbsearch.py` | The probe in the search: limits (`tbinfo`), `tbhits`, and searches of 3 to 6 men with and without `Syzygy50MoveRule`, 2 threads, lower limits, a 1 MB hash: every tablebase or mate score agrees with the root's WDL, every winning capture into the tables is found, cursed wins are draws under the rule; `go movetime` stays on time. |
| `t_tbroot.py` | The root ranking against a python-chess reference: fifty-move counters 0 .. 97, a repetition, `go searchmoves`, WDL files only, missing tables, 2 threads: the best move is of the best rank and the printed score the rank's. `--play N`: won endings of 4 and 5 men, played by the engine on both sides, end in a mate. |
| `t_tbspeed.py` | *report* Time to depth with the tables against `SyzygyProbeLimit` 0 for positions of 5, 6 and 7 men: nodes, nps, `tbhits`, page faults; with a `-DTBPROF` build also cycles per probe and per root ranking. |
| `t_evbound.py` | *build* `-DEVBOUND`: no evaluation of the evaluation flag sets reaches the decided band (\|eval\| ≥ 29671); a low-limit self-test must stop. Run after evaluation changes that can raise the score. |

## Lazy SMP and thread units

| Script | What it checks |
|---|---|
| `t_smp.py` | The release engine with 1 to 64 threads: thread counts, no busy thread after bestmove, stop / quit / EOF, legal moves, node counts of the info lines. |
| `t_smp_equiv.py` | *build* Each of the 63 helper threads runs the same search as the main thread (nodes, score, move), also with game history. |
| `t_smp_vote.py` | *build* The best-thread vote chooses exactly what its written rules choose. |
| `t_smp_audit.py` | *build* Static audit: the helper code writes no shared variable except the transposition table; unit 0 code on a helper thread stores only to the stack (`pool_loop`: also `pool_busy`); every access to a unit mask is 64 bits wide and every mask 8-byte aligned (both with self-tests). |
| `t_chshared.py` | *build* With `CH_SHARED`, helpers write into the main thread's continuation history and nowhere else. |
| `t_units.py` | *build* Every thread unit searches exactly like unit 0 (golden), plus symbol audit and memory layout; units 1, N/2 and N−1 print the same info lines as unit 0, the whole pv included (self-test `-DUNITPVBREAK`). |
| `t_units_conc.py` | *build* 5 and 64 units searching at the same time give the same results as each unit alone. |

## Transposition table

| Script | What it checks |
|---|---|
| `t_ttrace.py` | *build* Threads hammering one table never read a torn entry (lock-free scheme); the old scheme is shown to fail. |
| `t_ttfuzz.py` | *build* With random moves in every table hit, no illegal move is ever played or announced as ponder. |
| `t_hugepage.py` | Linux: the transposition table and the static tables are 2 MB aligned and backed by huge pages; resizing leaks no memory; units that never searched stay untouched, and `ucinewgame` clears the tables of the others. |
| `t_largepage.py` | Windows: large pages. Every address in the static tables is in the relocation table (needs only NASM, any system); each branch of the code with `lpmock.asm` in place of the Windows calls, 21 scenarios (Windows or Wine); the engine itself, with `--require-large` on real large pages. |
| `t_numa.py` | NUMA placement (`NUMA`): the option and `numainfo` on this machine; Linux with a made-up two-node tree (affinity of every thread, sysfs files of unusual form; unit tables in 2 MB blocks of their own and no mapping boundary inside a block while bound); Windows with `numamock.c` in place of the Windows calls (`tools/build_numamock.sh`; Windows or Wine): processor groups (the process in one group or in all), restricted affinity, the node of the main thread (that of its tables; unequal node sizes), both affinity APIs, the sliced table with and without large pages, the helper tables moved to their nodes (also after a search, and every helper with moved tables equal to the main thread), every failure fallback. Memory placement on Linux needs real nodes and is not covered. |
| `t_rootinfo.py` | *build* `ROOT_INFO`: the default answers a single legal move at once; with `ROOT_INFO` 1 it is searched (at most `ROOT1_MS` under a clock, the whole time of `go movetime`) with the same bestmove; checkmate and stalemate print their depth-0 lines; the golden search is unchanged. |
| `t_ttr50.py` | *build* `TT_R50`: every golden reference is reproduced with it on; a `TTR50VERIFY` build searches mate positions at counters around their fifty-move limit with the table kept: no decision differs from the recomputation, both edges occur, every reported mate fits the counter. `--tb DIR`: the same for tablebase scores, and decided scores at counters 96 / 99 of pawnless 6-men positions have the sign of the true value. |

## Diagnostics with special builds

Each script names the build it needs (`sh tests/build1.sh OUT -D...`).

| Script | What it checks |
|---|---|
| `t_see.py` | Static exchange evaluation against an independent python-chess reference. |
| `t_ppverify.py` | The pre-make legality and check test against make / unmake (the king steps of `PPKING` and the line filters of `PPFAST` included; `-DPPKING=0` / `-DPPFAST=0` without them); `--selftest` builds broken variants. |
| `t_lmpskip.py` | `LMPSKIP` (it changes the tree): `LMPSKIPVERIFY` (the moves the pass drops = the moves the pruning drops one by one, exit 26), `STAGEVERIFY` (every move picked or dropped once) and `MCNTVERIFY` (the move count, exit 27); `--selftest` builds ten broken variants. |
| `t_moveprune.py` | *build* `PR_PV`, `CHP_LD`, `SEE_CL`, alone and together with `PR_MAXD` 12: the same node counts with and without the tests before the make (`PREPRUNE` 0, `SEE_PQD` 0, `PPVERIFY`), clean runs of `LMPSKIPVERIFY`, `STAGEVERIFY` and `MCNTVERIFY`; `--selftest` |
| `t_evpre.py` | `ev_ok` of `EVPRE` against the make at every move of a node in check (`EVPREVERIFY`, exit 25); the same search as `EVPRE=0`; `--selftest` builds seven broken variants. |
| `t_iirtt.py` | `IIR_HIT` / `IIR_TTD`: with `IIR_TTDO` 250 the tree of the default; the switches change the tree; the depth of the TT hit is read only with a bound (`TTDPOISON`, positions where `TT_R50` rejects an entry); `--selftest` removes the bound test. |
| `t_qthist.py` | `QT_HIST`: the attack set of every node against a fresh build and the mailbox, the cache of `LMR_HIST` and `EVALDIFF_HIST`, the history index of a move (`QTVERIFY`, exits 32 / 33 / 34), also with `EVALDIFF_HIST` 1; the test build searches the tree of the default, `QT_HIST=0` another tree; a 4-unit build at Threads=4; `--selftest` builds seven broken variants. |
| `t_qsmcp.py` | `QS_MCP`: every decision of the rule against other data (`MCPVERIFY`, exit 31) and the in-check hint it passes (`INCHKVERIFY`), also with `CYCLE` 0; the test build searches the tree of the default; with `QS_MCN` 250 the tree of `QS_MCP=0`; `--selftest` builds six broken variants. |
| `t_evq.py` | `QS_EVQ`: the quiet test against the generator at every move that quiescence examines in check (`EVQVERIFY`, exit 30); the test build searches the tree of the default; `--selftest` builds five broken variants. |
| `t_ccorr.py` | `CORR_CC`: every entry read and updated against one rebuilt from the undo stack (`CCVERIFY`, exit 36) and every unit's table 0 after a clear (exit 37), with `CORR_CC` 1, 3 and 3 with `CORR_X` 0; the test build searches the tree of the default (`CORR_CC` 3), which differs from `CORR_CC` 1 and `CORR_CC` 0; 4-unit builds at Threads=4, also with `CH_SHARED` 1; a search after `ucinewgame` equals a fresh one; `--selftest` builds eight broken variants. |
| `t_ordband.py` | Move ordering score classes: every score in the band of its class (`BANDVERIFY`, exit 38), also with `CONTHIST` 0, `SEE_BADLAST` 0, `CAPHIST` 0, `SEE_ORD` 0, `STAGED` 0; the test build searches the tree of the default; the assembler checks stop a quiet band past `ORD_QBAND`, bad captures above `ORD_BADLIM` and `LMR_BADCAP` without `SEE_BADLAST`; `--selftest` builds four broken variants. |
| `t_pawnhist.py` | `PAWN_HIST`: every bucket against one from the mailbox, the bucket the scoring keeps, every unit's table 0 after a clear (`PHVERIFY`, exits 39 / 41 / 40), with `BANDVERIFY`, also with `PH_BITS` 6 and 12, `QT_HIST` 0 and `CORR_CC` 0; the test build searches the tree of `PAWN_HIST` 1, which differs from `PH_BITS` 11 and from the default; 4-unit builds at Threads=4, also with `CH_SHARED` 1; a search after `ucinewgame` equals a fresh one; `--selftest` builds six broken variants. |
| `t_ordchk.py` | `ORD_CHK`: every check-square answer of the scoring against the mailbox (`QCVERIFY`, exit 42), with `BANDVERIFY`, also with `ORD_CHK` 32000, `ORD_CHKSEE` 0, `QT_HIST` 0 and `PAWN_HIST` 1; the test build searches the tree of `ORD_CHK` 8000, which differs from `ORD_CHKSEE` 0 and from the default; a 4-unit build at Threads=4; `--selftest` builds six broken variants. |
| `t_capthist.py` | `CAPT_HIST`: the threat bit of every capture history index against the mailbox (`CTVERIFY`, exit 43), with `QTVERIFY` and `BANDVERIFY`, also with `CAPHIST` 1, `CAP_LMR` 1, `STAGED` 0 and `ORD_CHK` 8000; the test build searches the tree of `CAPT_HIST` 1, which differs from the default; a 4-unit build at Threads=4; a search after `ucinewgame` equals a fresh one; `--selftest` builds six broken variants. |
| `t_flags.py` | Every flag of `docs/README.md` section 3 builds, runs and keeps its tree; the documented default of every switch is the one of the source, and its other values build and run; the Windows build assembles with the large page switches off; every candidate of `candidates/FLAGS.txt` assembles for Windows and differs from the default build (a helper unit too, when the main unit is the same); every option `T0` .. `T91` of a `-DTUNE` build gives the tree of a release build with the same value; `--selftest`. It builds all its engines itself. |
| `t_chkx.py` | `CHKX`: `disc_chk` against the mailbox (`CHKXVERIFY`, exit 28), the in-check hint of the child, the position after the SEE; `CHKX` 2 with `CHKX_D` −1 = the tree of `CHKX` 0; `SE_NOSP` with `SEVERIFY`; `--selftest` builds five broken variants. |
| `t_cycle.py` | `CYCLE`: `has_cycle` against making every move (`CYCVERIFY`, exit 29), the 3668 entries of its table; the repetition scan of `isdraw` with `REP_NULL` 0 and 1 (exit 44); `SE_DBL` with `SEVERIFY`; `--selftest` builds nine broken variants. |
| `t_singular.py` | Rules and counters of the singular-extension exclusion search. |
| `t_ttfirst.py` | `TTFIRST` alone (`-DSTAGED=0`, with `-DEV_SCMG=0`): eager build = `golden_depth8_nostaged.json`, `tt_pseudo` against `gen` (bit flips and random values), garbage TT moves, lazy build = `golden_depth8_ttfirst.json`; `--selftest` builds 12 broken validators. |
| `t_staged.py` | `STAGED` (the default): golden reproduced, every move of a staged node picked exactly once (`-DSTAGEVERIFY`), garbage killers and TT moves; `--selftest` builds 5 broken versions. |
| `t_seereuse.py` | `CAPIDX` / `QSSEE`: golden reproduced bit for bit (also with `STAGED` 0 and with `TTFIRST` alone), every capture that `score_moves` marks as losing is refused by `see_ge` too (`-DQSSEEVERIFY`); `--selftest` builds 2 broken marks. |
| `t_scmg.py` | `EV_SCMG` (the default): the model reproduces the engine with the switch (`check_eval.py --endgame`; `HWPOPCNT` 2 and 0), positions with full material keep their eval, `-DSFASTVERIFY` with the switch; `--selftest` builds 3 broken factors. |
| `t_pairs.py` | *build* `EV_PAIRS` with `PAIRS_LAZY`: roots that end with each of 85 move classes, repeated position commands, a game past the history limit; the lazy build equals `-DPAIRS_LAZY=0`; a `-DPAIRVERIFY` build (exit 22) searches every root, also in helper units; eight faults (`-DPAIRBREAK=1..8`) must be stopped. `--quick` about 2 minutes, `--syzygy DIR` adds probes. |
| `t_evspeed.py` | `EV_SFAST` / `EV_KLBITS` / `EV_BRSIGN` / `EV_FILT` (on by default): golden reproduced, the same eval as all four off on random, endgame-class and king-line positions (`HWPOPCNT` 2 and 0, other constants of scale rule 6), `ev_scale` agrees wherever the fast path takes 64 (`-DSFASTVERIFY`); `--selftest` builds 15 broken versions. |
| `t_ordering.py` | *report* Move-ordering statistics, optionally against a reference (`ordering_ref_*.json`) or a second build; `--gate` makes it a check. |
| `t_tune.py` | `-DTUNE`: every read of the option table is marked (`TUSE`), and `uci` declares the options `T<n>` the build uses, with their current values. |
| `t_spsa.py` | `tools/spsa.py`: schedule and rounding, every pair counted once with 12 workers, a dead worker, stop and resume; with a `-DTUNE` engine: engines that stay alive search the trees of new ones, and the groups of `tools/tune_group.py` hold every option once. |

## Matches and strength

| Script | Purpose |
|---|---|
| `match.py` | Self-play match between two builds: paired openings, pentanomial SPRT, optional game recording; clocks `--tc 10+0.1` or repeating `--tc 40/10`. `--single`: every opening once, training data of one engine. With `--state FILE` the same command goes on after a stop. |
| `sprt.py` | SPRT and Elo arithmetic used by `match.py`; `--selftest` checks the error rates. |
| `cand_matrix.py` | Every candidate build against the default on several opening seeds, with a pooled summary and LOS. |
| `t_epd.py` | *report* Solve rate on an EPD suite (`bm` / `am`), for one build or an A/B comparison. |
| `t_epd_play.py` | *report* Plays out positions with a known result (`c0 "win"` / `"draw"`); needs such a suite. |
| `t_vs_stockfish.py` | *report* Average centipawn loss against Stockfish on random positions. |
| `make_endgames.py` | Builds a set of contested endgame start positions for `match.py --epd`. |

## Benchmarks and helpers

| Script | Purpose |
|---|---|
| `perf_profile.sh` | *report* Linux hardware-counter profile (perf) of the search alone: counters per node, top-down levels 1–3, hash sizes and huge pages, hot functions, branch and cache-miss profiles. Shows where the time goes; `bench_ab.py` or `prune_ab.py ttd` decide a speed change. |
| `bench.py` | *report* Nodes, time and nps of fixed-depth searches. |
| `bench_ab.py` | Alternating speed comparison of two builds; fails above a 3 % slowdown or when the work differs. |
| `prune_ab.py` | *report* A / B of a pruning change (docs, section 1.5): `same` (the same tree at a fixed depth), `ttd` (CPU time to depth, positions 41–60), `pawn` (pawn endings against a reference build). |
| `smp_scale.py` | *report* nps and time to depth for several thread counts. |
| `smoke_switches.py` | Legal moves and a clean exit for a build with some switch changed. |
| `threads_proxy.py` | Runs another test script with several search threads. |
| `build1.sh` | Quick single-thread Linux build with extra `-D` flags, used for the special builds. |
| `_eng.py` | Shared helper: engine lookup, timed pipe reading, hang protection. |

## Data

| File | Content |
|---|---|
| `golden_depth8*.json` | Reference searches for `t_golden.py`: the default build and other build variants. |
| `ordering_ref_*.json` | Reference counters for `t_ordering.py`. |
| `wac.epd` | Win At Chess, 300 tactical positions. |
| `endgames.epd` | Endgame start positions for `match.py --epd`. |
| `syzygy345.sha256` | SHA-256 of the 290 Syzygy files of 3 to 5 men that the tablebase tests use (`tools/get_syzygy.sh`). |
| `books/noob_3moves.epd` | Default opening book of `match.py` (from the Stockfish book collection, CC0). |
