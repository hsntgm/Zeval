# Changelog

Changes to the engine, the tests, the tuner and the tools. Documentation-only changes are not listed.

## Unreleased

### Search

- A queen promotion counts as a capture in the two places that read only the destination square: a TT move of this kind is a capture TT move
  (`RFP_EXT`, `LMR_TTC`), and such a best move no longer updates the correction history. Under-promotions are unchanged.
- The 13 golden references of the bitboard builds are recorded again; the 60 positions of the default build take 1,186,296 nodes (1,197,794 before).
- An en passant best move counts as a capture for the correction history and no longer updates it. The empty destination let it pass as a quiet move.
- The 13 golden references of the builds with `EV_CORR` are recorded again; the 60 positions of the default build take 1,197,823 nodes (1,195,025
  before), with the same best moves and three other final scores.
- An en passant TT move counts as a capture TT move (`RFP_EXT`, `LMR_TTC`).
- 12 of these references are recorded again (not the `DEV8SEARCH` one); the 60 positions of the default build take 1,197,794 nodes.

### Draws

- The en passant square is kept after a double push, and from a FEN, only when a capture there is legal. A pinned pawn next to the pushed one gave the
  same position two keys, so its repetition was missed.
- Quiescence follows the 50-move rule: a quiet evasion on the 100th half-move is a draw, unless it mates. It got the static score.
- Ten golden references are recorded again; the 60 positions of the default build take 1,195,025 nodes, with the same moves and scores.
  New `tests/t_epdraw.py`.

### Threads

- Up to 64 search threads (32 until now): UCI option `Threads` 1 to 64, `NUNITS` 64 in `build/build.sh`, `build/build.bat` and the build tools. The unit
  masks are 64 bits wide and 8-byte aligned. The search and the node counts with `Threads` 1 are unchanged. Each unit is a copy of the search code and
  its tables, so the binaries and their static memory about double (Linux 2.4 → 4.7 MB, `zeval.exe` 1.7 → 3.3 MB, `.bss` 142 → 277 MB on Linux,
  131 → 254 MB in `zeval.exe`, committed by Windows at start). `tests/t_smp_audit.py` checks the width and the alignment of every unit mask,
  `tests/t_smp_equiv.py` compares all 63 helpers with the main thread; the Lazy SMP, large page, NUMA and unit tests run with 64 units.
- Without a `go nodes` limit the main thread no longer sums the helpers' node counters at each time check. The search is unchanged.

### NUMA

- `NUMA` (on, `src/p9_numa.asm`), Linux and Windows: UCI option `NumaPolicy` (`auto` default, `system`, `none`) and console command `numainfo`. On a machine with several NUMA nodes the search threads are bound to nodes (the main thread to the one its tables lie on) and the transposition table is spread over them (Linux: interleaved, and the tables of a thread unit preferred on its node in whole 2 MB blocks, which keeps their huge pages; each unit's tables now start in a 2 MB block of their own; Windows: one slice per node, large pages included, and the static tables of each helper unit moved to a block of its node). The affinity of the process is respected; on Windows with several processor groups a process in one group only stays in it. One node, one thread or `none`: nothing changes (Windows: a node of more than 64 logical processors counts as two, one per processor group, when the process is in both). Same search tree. New `tests/t_numa.py`, `tests/numamock.c`, `tests/numamock_stub.asm`, `tools/build_numamock.sh`; `tools/build_testbuilds.sh` also builds `zeval_numasmp.exe`. No speed or game result on multi-node hardware yet.

### Time management

- `TM_EFFORT` 2 (off; candidate `X55_TMEFF2`, +9.1 ± 13.7 Elo in 880 games at 2+0.02, no decision): the nodes of every root move are summed over all attempts and iterations of the
  search, and the time factor falls in a line with the share of the best move in all nodes: (`TM_EFFB` 2360 − `TM_EFFS` 1792 · s) / 1024 (T103, T104).
  `TM_EFFORT` 1, the default, counts the best move only in the last attempt of an iteration but divides by the nodes of all of them, so it never
  acts when the window was missed. The default build is the same. New `tests/t_tmeffort.py` (also in `tools/ci_invariants.sh`); `tools/tune_group.py`
  takes T103 and T104 instead of T15 when the build has them, and `tune.bat build` takes a switch.
- `TM_MTG` (default 1; +17.0 ± 12.3 Elo, 900 games at 40/10, SPRT [0, 4] stopped at LLR +1.55): with movestogo the stop point at F = 1 is `TMM_K`/1024 (768,
  T91) of the even share of the time to the control: rem = clock + inc · (m − 1) − overhead · m, target = rem · `TMM_K` / 1024 / m,
  softlim = 2 · target. Until now softlim was clock/(m + 1), which the stop rule halves, so a move stopped at about half of the even
  share (14 s of a 60 s clock with movestogo 1) and the time stayed unused up to the control. The hard limit (at most 56 % of the
  clock) is unchanged. Ablation: `X40_NOMTG`.
- A build with `TMC_F1` < `TMC_F0`, or `TMC_PM`, `TMC_H`, `TMC_CAP` below 1, no longer assembles: the release build divides unsigned
  (a `-DTUNE` build divides signed), so such values gave a different share there.

### UCI

- **Pondering:** the option `Ponder`, `go ponder` and `ponderhit`. A ponder search has no time or node limit and prints no `bestmove`
  before `ponderhit` or `stop`; the clock counts from the `go`. When an iteration ends with the time up, the search goes on (at full
  depth) and moves on `ponderhit` at once; a fail low at the root cancels that. A finished game or a single legal move waits as well,
  and so does `go infinite` with no legal move. New `tests/t_ponder.py`.

### Search

- `PR_PV`, `CHP_LD`, `SEE_CL` (all off; candidate `X56_PRWIDE` with `PR_MAXD` 12): move loop pruning in PV nodes, a continuation history rule on the
  reduced depth, and a linear SEE margin for captures. Together +18.8 ± 20.0 Elo in 500 games at 160,000 nodes a move, +5.6 ± 11.1 in 1000 games
  at 5+0.05 and +13.5 ± 12.4 in 800 games at 10+0.1, no decision yet. The default build is the same. New `tests/t_moveprune.py` (also in `tools/ci_invariants.sh`).

- Speed, same tree: every `tzcnt` of the engine clears a separate destination register first (Haswell and Broadwell wait for its old value), and the
  bit scans of the move pick, of the quiet attack map, of the king shelter and of one evaluation term that used `bsf` use `tzcnt` (cheaper on AMD before Zen 4).

- `BSS_HUGE` (Linux, on): the static tables are backed by transparent huge pages like the transposition table. Same tree; time to depth 14 −1.4 % on Haswell (30 runs, one thread).
- `ucinewgame` clears the history, capture history and correction tables only of the thread units that searched since the last clear. With one
  thread the tables of the other units stay untouched: about 10 MB less memory. The instruction count (`tests/ir_node.ref`) is recorded again.

- CI: instructions per node, the generated tables, the marks of `check_decb.py` and the self-tests of the checks (`ci_invariants.sh --part
  selftest`) run on every push. Four self-tests whose text patches no longer fitted the source are repaired.

- Windows: large pages for the transposition table and the static tables (`TT_HUGE`, `BSS_HUGE`), for an account with the right "Lock pages in
  memory"; an info line after `uci`, `Hash` and `Threads` says what is on them. Without the right nothing changes and nothing is printed. New
  console command `lpinfo`; new `tests/t_largepage.py` with `tests/lpmock.asm` and `tools/build_lpmock.sh`. Same tree.

- **Search constants retuned by SPSA** (28 values on the tables of E44, one run of 40,000 games at 5+0.05): reverse futility 68 · d − 39 · improving
  (was 82 / 39), `NMP_EDIV` 145 (182), futility 94 + 98 · d (95 / 92), razoring 130 + 250 · d² (127 / 256), `DELTA_M` 246 (180), `LMP_B` 4 (5),
  `SEE_CM` 20 (21), `SEE_QA` 9 (10), LMR table 0.788 + 0.194 · log2 d · log2 m (0.763 / 0.2149), `LMR_HT` 8575 (7490), `LMR_DEEPM` 61 (60),
  `CH_PM` 2795 (2944), `SE_DBL` 6 (20), `ASP_W` 13 (16), `CAP_SEEB` −3 (−10), continuation bonus 194 / 1626 (145 / 1580), quiet history bonus
  18 / 1389 (15 / 1668), capture history bonus 107 / 831 (122 / 1182), `B2_TTM` 1698 (1500), `B2_PRMS` 7 (8); `LMR_SHALM` stays at 8.
  SPRT [0, 4] at 10+0.1: +23.3 ± 10.4 Elo in 1150 games (LLR +2.98, H1). The other builds from the run are in section 1.3 of
  `docs/README.md`. The golden references and the instruction count are recorded again: the 60 positions at depth 8 take 1,195,019 nodes
  instead of 1,278,115.
- **Check extension by depth** (`CHKX`, on by default, 2; `X32_NOCHKX` turns it off): a check gives the node in check its extra ply only at
  a parent depth above `CHKX_D` 9. SPRT [0, 4] at 10+0.1: +6.9 ± 5.0 Elo in 5410 games (LLR +2.93 of +2.94, stopped by hand).
  The golden references were recorded again. `CHKX` 1 (candidate `X31_CHKX1`): the ply for a check with SEE >= 0 or a discovered check.
- `SE_NOSP` (off; candidate `X33_SENOSP`): no razoring and no reverse futility in the exclusion search of the singular extension.
- `QS_EVSEE` (off; candidate `X34_QSEVSEE`): quiescence in check skips evasions that lose material by SEE.
- `QS_EVQ` (on by default; ablation `X41_NOQSEVQ`): quiescence in check skips the quiet evasions once one evasion avoids a decided
  loss; the captures are all searched. Test build `-DEVQVERIFY` and `tests/t_evq.py` (also in `tools/ci_invariants.sh`, search part).
- `QS_MCP` (on by default; ablation `X42_NOQSMCP`): quiescence not in check searches a move picked after the first `QS_MCN` (2) only
  when it is a promotion, a recapture or a check. Test build `-DMCPVERIFY` and `tests/t_qsmcp.py` (also in `tools/ci_invariants.sh`,
  search part).
- Fixed, none of it in the default build (unchanged): with `CYCLE` 0 a null move left the move of an older node in its undo record, and
  `QS_MCP` took a late capture on that square for a recapture (`X36_NOCYCLE`, `X39_NOFOUR` search another tree now); with `PROBCUT` the
  children of a ProbCut capture read a stale count of double extensions; a `-DTUNE -DEV_R50=1` build divided by zero with T30 0;
  `ASP_W` 0 never ended a search and no longer assembles. `MCPVERIFY` now checks the null move against `chp`.
- `QS_EVQ` and `QS_MCP` together, 10+0.1: +4.0 ± 11.8 (960 games, SPRT [−3, +1]) and +5.7 ± 10.2 against the default with `QT_HIST`
  (1280 games, SPRT [0, 4]), both stopped before a decision; tactics at 1000 ms 799 → 806 of 1146, WAC 288 → 293. On by default for
  the tactics gain with no sign of a loss in games; 0 with `DEV8SEARCH`. The golden references and the instruction count were recorded
  again: the 60 positions at depth 8 take 1,246,411 nodes instead of 1,321,954.
- `IIR_HIT`, `IIR_TTD` (off, closed: with `IIR_D` 3 −5.0 ± 5.8 at 10+0.1): internal iterative reduction at a node without a TT entry instead
  of without a TT move, and also when the entry is more than `IIR_TTDO` (4) plies shallower than the node. Test build `-DTTDPOISON`
  (the depth of the TT hit is read only with a bound) and `tests/t_iirtt.py` (also in `tools/ci_invariants.sh`, search part).
- `QT_HIST` (on by default; ablation `X45_NOQTHIST`): the butterfly history is split by whether the from and the to square are
  attacked by the side not to move. SPRT [−3, +1] at 10+0.1, 1 thread, 64 MB: +8.6 ± 7.0 Elo in 2542 games (H1). 0 with `DEV8SEARCH`.
  The golden references and the instruction count were recorded again: the 60 positions at depth 8 take 1,321,954 nodes instead of
  1,268,747. Test build `-DQTVERIFY` and `tests/t_qthist.py` (also in `tools/ci_invariants.sh`, search part).
- `CORR_CC` 3 and `CORR_TOT` 64 (on by default; ablation `X47_NOCC`): continuation correction. One table per thread unit, [earlier
  move][last move] by (piece, to), laid out as the continuation history and indexed from its rows; bit 0 the pair of plies 2 and
  1, bit 1 the pair of plies 4 and 1. Its entries join the correction sum, now at most 64 cp instead of 32, and learn the error of
  the end of a node like the other tables; a pair with a null move or a ply before the root is left out. A make prefetches the
  entries of its child (without it the reads cost +3.6 % time on the same tree). SPRT [0, 4] at 10+0.1 (E41): +3.7 ± 3.4 Elo in
  11,080 games, stopped by hand at LLR +2.28. `CORR_CC` 0 and `CORR_TOT` 32 with `DEV8SEARCH`; a `CORR_CC` that is not given goes
  off without `EV_CORR` or `CONTHIST`. The golden references and the instruction count were recorded again: the 60 positions at
  depth 8 take 1,243,833 nodes instead of 1,246,411. Test build
  `-DCCVERIFY` (every entry against one rebuilt from the undo stack; every unit's table 0 after a clear) and `tests/t_ccorr.py`
  (also in `tools/ci_invariants.sh`, search part). With `CH_SHARED` a helper is marked in `chdirty` for its own table.
- **Double singular extension, upcoming repetitions, table replacement, shallower re-search after a fail high** (on by default; the
  ablations `X35_NOSEDBL` .. `X38_NOASPRD` turn one off, `X39_NOFOUR` all four): `SE_DBL` 20, two plies for a clearly singular TT move;
  `CYCLE`, a position that can be repeated with one move is worth at least a draw; `TT_KEEP`, the table keeps deep entries of older
  searches and always takes the new best move; `ASP_RD`, a shallower root search after a fail high. SPRT [0, 4] at 10+0.1, 1 thread,
  64 MB: the four against the default before them +17.6 ± 8.9 Elo in 1658 games (H1), `SE_DBL` alone +13.1 ± 7.5 in 2316 games (H1);
  against 1.3 +24.4 ± 10.7 in 1170 games (LLR +2.89 of +2.94). All four are 0 with `DEV8SEARCH`. The golden references were recorded
  again: the 60 positions at depth 8 take 1,268,747 nodes instead of 1,582,171.
- A forced mate takes more nodes than in 1.3: about 1.5 times on the mates of the tactic suites, nearly all of it from `CHKX` 2 (the four
  switches above add about 5 %).
- `EV_HASH` (on by default; ablation `S11_NOEVHASH`), speed only, the same search tree: a cache per thread unit keeps the evaluation of a
  position without the side to move (2^`EV_HBITS` = 2^15 entries, 256 KiB). It finds positions whose value the transposition table
  does not hold, and the child of a null move takes the value of its parent. −6.3 % instructions, −2.5 and −2.9 % time at
  depth 13 (two series of 50 and 45 alternating runs, middle half of the ratios 0.963 .. 0.986). Off with `TUNE`; the console command `eval` does not read it. Test
  build `-DEVHVERIFY` and `tests/t_evhash.py` (also in `tools/ci_invariants.sh`). The instruction count is recorded again.
- `EV_FILT` (on by default; ablation `S12_NOEVFILT`), speed only, the same search tree: the evaluation skips slider lookups whose result
  is known beforehand (pins and king blockers when no slider of the kind stands on a line of the king, king lines looked up a
  moment before) and two copy loops are unrolled. −2.6 % instructions, −1.9 % time at depth 13 (90 alternating runs, middle half
  of the ratios 0.974 .. 0.995). `tests/t_evspeed.py` covers it. The instruction count is recorded again.
- Speed only, the same search tree: the loops that take the lowest set bit of a bitboard (move generator, evaluation, pair sums,
  tablebase probe) use `tzcnt` instead of `bsf` (the source is never 0 there; a CPU without BMI1 runs it as `bsf`); the correction
  history update divides by `CORR_LIMIT` with a shift when it is a power of two (the default) instead of `idiv`; the `EV_SCMG` factor
  divides by 24 with a multiply.
  On a Ryzen: −2.0 % time at depth 12 (`tests/bench_ab.py`, 21 alternating runs, middle half of the ratios 0.978 .. 0.986).
- `REP_NULL` (off; candidate `X52_REPNULL`): the repetition scan of `isdraw` stops at a null move, as `has_cycle` does. The search of
  the default build is unchanged. `-DCYCVERIFY` checks the scan too (exit code 44, `tests/t_cycle.py`).
- FEN input: the en-passant square is kept only when a pawn can capture there (empty square, the enemy pawn behind it, an own pawn next to
  that one). Before, an impossible square could give a capture that does not exist, hide a real one, or miss a repetition of the position.
  A pawn on rank 1 or 8 is dropped; it could crash the evaluation. Other positions are searched as before (`tests/t_memsafety.py`).
- `CAPT_HIST` (off, closed: no gain in Elo, −2.8 ± 5.3 in 4780 games; candidate `X51_CAPTHIST`): capture history split by whether the side not to move attacks the destination. The bit
  uses the free bit 3 of the 0x88 square, so `captab` keeps its size; the attack set is the one of `QT_HIST`, fetched once per scoring.
  The default build is unchanged. Test build `-DCTVERIFY` (every threat bit against the mailbox) and `tests/t_capthist.py` (also in
  `tools/ci_invariants.sh`, search part).
- `ORD_CHK` (off, closed: no gain in Elo, −1.2 ± 5.9 in 3750 games; candidates `X48_QCHK8`, `X49_QCHK16`, `X50_QCHK8N`): a quiet move that gives direct check is ordered `ORD_CHK`
  higher, with `ORD_CHKSEE` (1) only when its SEE is at least −`ORD_CHKM` (36) cp. The check squares come from the enemy king square
  with the occupancy, once per scoring (`qc_cur`); a node in check gets none. The bonus joins the quiet score, so `ORD_QMAX`,
  `ORD_QBAND` and `ORD_UNDER` move by `ORD_CHK` and the move stays a quiet move for `LMR_HIST` and `CH_PRUNE`. The default build is
  unchanged. Test build `-DQCVERIFY` (every check square against the mailbox) and `tests/t_ordchk.py` (also in
  `tools/ci_invariants.sh`, search part).
- `PAWN_HIST` (off, closed: no gain in Elo, −6.7 ± 6.7 in 2796 games; candidate `X46_PAWNHIST`): quiet history by pawn structure. One table per thread unit, [bucket][piece][to] with
  2^`PH_BITS` (9) buckets from a hash of both pawn bitboards; its entry joins the ordering score of a quiet move (`ORD_QMAX` 80,000,
  `ORD_QBAND` 81,000, `ORD_UNDER` −90,000 with it) and gets the bonus and malus of the butterfly history wherever that one gets a quiet
  update. ucinewgame clears it; with `CH_SHARED` a helper is marked in `chdirty` for it. The default build is unchanged. Test build
  `-DPHVERIFY` and `tests/t_pawnhist.py` (also in `tools/ci_invariants.sh`, search part).
- Move ordering scores: the class values and bounds are named constants (`ORD_*`, `HIST_LIM`, the piece values `PV_*`), and the readers
  of a class take its bounds from them (`LMR_HIST`, `CH_PRUNE`, `LMR_BADCAP`, the staged picker, `ORDSTAT`). Assembler checks stop a build
  whose classes overlap, so a new term of the quiet score must raise `ORD_QMAX`. The release build and every switch, test build and
  candidate assemble to the same machine code as before, except `ORDSTAT`.
- `ORDSTAT` counted a good capture as another move when its capture history was more negative than its MVV-LVA score was positive
  (its score fell below 0x1000000); good captures now start at `ORD_GOODLO`.
- `LMR_BADCAP` with `SEE_BADLAST` 0 no longer assembles: it finds the bad captures behind the quiet moves, where only `SEE_BADLAST` 1
  puts them, and never acted.

### Evaluation

- Retuned tables (E44): material + PST, bishop pair, every term of `evp` and the pawn pairs `ppv`, next to the tables of E43, on 5.93 million positions
  with game results; 0.89 million of them come from 114,760 self-play games of the engine, the others from external sets. Against the tables before:
  +6.0 ± 8.4 Elo at 10+0.1 (2200 games, SPRT [0, 4] stopped by hand at LLR +0.88). `K_TUNE` is 3.076. The golden references and the instruction
  count are recorded again: the 60 positions at depth 8 take 1,278,115 nodes instead of 1,196,216. Tuning data extracted before stays valid.
- `pairs_pf` and `kzone_pf` (E43): a new fit of both tables together, half of the way from the tables before (`tuner/fit_tables.py both` and `mix`);
  both hold where a piece stands to a king, and until now each had been fitted alone. Against the tables before: +10.4 ± 8.3 Elo at 10+0.1 (a match
  of 2000 games) and +9.7 ± 8.4 at 15,000 nodes per move (4000 games). The golden references and the instruction count are
  recorded again: the 60 positions at depth 8 take 1,196,216 nodes instead of 1,206,491. `tuner/weights/` holds the new values, for `--pct 100`.
  Tuning data extracted before has to be extracted again.
- `EV_KZONE` (on by default; ablation `X54_NOKZONE`): king-zone piece values. Every piece gets a value by its type, its square and the
  zone of each king (12 zones), kept in `mgsc` / `egsc` by `domove`. Table `kzone_pf`, written by the new `tools/gen_kzone.py`. 10+0.1:
  SPRT [0, 4] H1 with +19.7 ± 9.5 in 1552 games, a second run +15.7 ± 11.3 in 1310, together +17.9 ± 7.3. The golden positions at depth
  8 take 1,206,491 nodes instead of 1,243,833; `-DEV_KZONE=0` is the former default byte for byte.
- Fixed: a king danger above 11585 (`EV_KS2`) did not fit the 16-bit middlegame half of the packed score and changed its sign, so the
  attacking side was scored as losing (many queens; `4Q3/r1Q1N1k1/8/2q5/4B2Q/6N1/3B4/2K2R1R w` gave −1192). The score is now converted
  before it is packed, and the new `KS2_DMAX` limits the danger. Same golden node count. `tests/t_ks2.py` has such positions and also
  checks the range of the packed score.

### Tools

- **`tools/spsa.py`:**
  - No idle workers: every worker process gets its next game pair as soon as it has finished one. Until now an iteration waited for its last pair, so
    with `--pairs 2` at most two workers had a game. Every pair has its own perturbation; `--pairs` only sets the schedule. `--workers` is one
    per logical processor by default (was 2).
  - The integer options are rounded with a random number that both sides of a pair share, so the mean of the values played is theta ± c. c may be as
    small as 0.5 (was refused below about 1), and c_k stays at 0.5 or more.
  - The engines stay alive from pair to pair (new ones after a failure, and for T88, which the shelter cache keeps).
  - `--win-cp` (400; the win adjudication of `match.py` stays at 700), `--opt` (UCI options for both sides), the games per hour and the time left.
  - Ctrl-C saves the state; the pairs that were running are played again with `--resume`. A state file that another program holds open under Windows
    no longer ends the run, and neither does a worker process that dies.
  - A state file of the earlier version needs `--win-cp 700` to resume.
  - c in `--param` is the size at the first iteration; the start of a run now prints it with the size at the last one. The advice was
    too small by a factor of 2 to 4: about 10 to 15 % of the value at the last iteration (`docs/README.md`, section 4, with the groups of the options).
- New `tune.bat` / `tools/tune_group.py`: runs one group of the `T<n>` options (`search`, `time`, `movestogo` by SPSA; `ply`, `qsee` by matches) from the
  defaults of the build. `tune.bat build` makes `zeval_tune.exe`.
- `spsa.py --resume` warns when the engine is another build than at the start of the run.
- `match.py` waits for results one second at a time: under Windows Ctrl-C does not end a wait without a time limit.
- **T92 .. T102:** new options of a `-DTUNE` build: double extension margin (`SE_DBL`), malus scales (`HIST_MAL`, `CH_MAL`, `CAP_MAL`), weights of the move order
  (`ORD_HW`, `CAP_MVW`), scale and limit of the correction sum (`CORR_SC`, `CORR_TOT`), bonus of a TT cutoff (`B2_TTB`), value of a reverse futility cutoff
  (`RFP_BB`), limit of the parent malus (`B2_TTN`). The defaults are the constants of before; the release build is the same.
- `tests/match.py`: the game clock uses `time.perf_counter()`; `time.time()` moves in steps of up to 15.6 ms under Windows before Python 3.13. The runner
  wakes up once per move, not for every info line.
- Engine start in the test scripts (`tests/_eng.py`, `tests/match.py`): the reader thread of an engine that had quit could read the pipe of the next one, which had
  got the same file number; the script then waited 60 s for `uciok`. `t_epd_play.py` and `t_endgames.py` showed it.
- New `tests/t_spsa.py` (also in `tools/ci_invariants.sh`).

### Tests

- New `tests/t_cpu.py` (CI job `cpu-compat`): the release build on CPUs without POPCNT, SSE4.1 or BMI1 under `qemu-x86_64`, and a static
  check of the instructions and the `tzcnt` flags of both executables and of a build with POPCNT and SSE4.1 switched off. It found that the
  engine needs SSE3 (`fisttp` in `init_lmr`); the requirements now say so.
- `tuner/micro_tests.py` R2 compared the number of kept positions of two runs that draw different plies (`resolve.py` draws them by file name);
  it now compares the number of searched ones.
- `match.py --state FILE` keeps the counts of the finished pairs: the same command goes on after a stop.
- New `tests/t_kzone.py`: `EV_KZONE` against `tuner/model.py`, and under `PAIRVERIFY` on every move class and every zone change of a
  king; nine faults must be caught (also in `tools/ci_invariants.sh`, eval part). `t_smp_audit.py` knows the table. New golden reference
  `golden_depth8_nokzone.json` (`-DEV_KZONE=0`, the former default).
- The self-test of `t_units.py` for the promotion letter had one position by chance; it now has its own.
- `tests/t_ordband.py` and the test build `-DBANDVERIFY`: every ordering score in the band of its class (exit 38), and the assembler
  checks of the bands (also in `tools/ci_invariants.sh`, search part).
- `tests/match.py --tc 40/10[+inc]`: a repeating control; go sends movestogo and the base time is added after every 40th move of a
  side. `tools/spsa.py` takes the same form; T91 is refused without it. `tests/t_tmclock.py --mtg K` is now a repeating control
  too (it sent the same movestogo every move and never added time), and `tests/t_tmcurve.py --mtg 1 [--mtgk K --uciopt T91=K]`
  checks the limits of a `TM_MTG` build.
- `tests/t_smp_audit.py` also reads the unit 0 code that runs on a helper thread: the tablebase probe the helper calls (with every
  function it reaches) may store only to the stack, `pool_loop` only to the stack and `pool_busy`. Two broken variants
  (a decoder that writes a variable of unit 0, a pool thread that clears `hstop`) must fail. A symbol with a negative offset
  (`smoves-4`) is now matched by name.
- `verify_smp.bat` compares all 31 helper units with the main thread (`--threads 32`) and measures time to depth at depth 24
  (`--ms 5000`): depth 16 took about 0.15 s, too short to measure.
- Test positions that missed their purpose are replaced. Four entries of the list of checks in `t_evpre.py` were not in check (now a
  pinned blocker, an en passant evasion, a king next to the enemy king and a promotion that captures the checker). The promotion with
  check of `t_chkx.py`, the discovered check by a knight of `t_ppverify.py` and the third mate of `t_smp_vote.py` had none. The fork of
  `t_tactics.py` had no fork; it now expects d4c2.
- `tests/t_div.py` also checks the shift of the correction history update and the multiply of the `EV_SCMG` factor.
- New `tests/t_cycle.py` (test build `-DCYCVERIFY`, exit code 29; five broken variants). Two impossible test positions (the side not to
  move in check) in `t_chkx.py` and `t_smp.py` are replaced.
- New `tests/t_chkx.py` (test build `-DCHKXVERIFY`, exit code 28; five broken variants).
- New `tests/t_flags.py`: every documented build flag, switch default and candidate is built and checked; CI runs it as the part `flags`
  of `tools/ci_invariants.sh`.
- `LMR_TB` and `LMR_TF` can be set with `-D` like the other constants: the source overwrote the value, and the release build had the
  factors as literals of its own. The same holds for the constants of the scale rules and special endings (`SC_*`, `EG2_*`, `E3_*`)
  and for the time factors, now `TM_STABF`, `TM_EFFF` and `TM_INSTF`. `t_flags.py` checks the guard of every search constant.
- `-DTUNE`: option `T88` (`KS2_EGS`) also scales the distance from the king to the nearest own pawn; that term kept the default.
  `t_flags.py` compares every option with a release build that has the same value.
- The candidate `E10_SHELTER` is built without `EV_KS2`: next to it `EV_SHELTER` has no effect.

### Tuner

- `autotune.py`: a set of positions counts as quiet only when the tempo that fits its results is at most 15 cp above the present one. A set
  that had passed a quiescence search, with the positions in check removed, looked quiet (0 % in check, 2 % inside an exchange), was not searched and would have
  given a tempo of 46 instead of 17; after `resolve.py` it gives 20. Not for labels of an evaluation. `tune.py` warns when the tempo grows by
  more than 15 cp, and the report of `autotune.py` says so.
- `autotune.py`: `resolve.py` goes on after an engine that failed twice; the number of such searches is in the report now, and more than 1 % of them stop the run.
- `resolve.py`: another choice of the end position. The line after the PV was played out with captures only: it did not see promotions, checks and
  mate, and a PV that ended in check cost the position. Now the quiescence search has queen promotions, evasions and mate and uses the evaluation of the
  engine; the end whose evaluation is nearer to the search score is kept, and one that stays far from it (`--max-gap` 0.1) is left out. 300,000 positions
  of a quiet set at depth 8: 279,857 are kept instead of 247,940, about 420 searches per second instead of 194 (two cores). Tunes on both sets: the new one has the
  lower loss on held-out positions (-0.4 % on the new ends; no difference on the old ones and on self-play games); −0.8 ± 9.4 Elo against each other (3340
  games, 8000 nodes). At depth 12: 90 % kept instead of 79 %, 12 % faster.
  `--qsearch` and `--keep-noisy` of `extract.py` use the same quiescence search.
- `resolve.py`: a run that was killed could leave lines of an unfinished game or half a line, and the next run added to them; they are removed now. A
  missing output with a `.done` file stops the run instead of leaving out the finished games. An engine that stops is started again. `--hash` is 4
  instead of 16 (cleared before every search). An output of the old rules is not continued. `micro_tests.py`: R4, R5 and R6 are new.
- `fit_tables.py both`: fits `pairs_pf` and `kzone_pf` together; where a piece stands to a king is in both. `fit_tables.py mix` goes a part of the way
  from the present tables to a fit. A new fit at `--pct 70`, as for a table that was not there before, is weaker than the present values and predicts
  worse (+2.11 % loss); half of the way with both tables is better on held-out labels and results (-0.72 %, -0.10 %), `pairs` alone is not. The fits of a
  single table are the same byte for byte, and the engine does not change.
- New `tuner/autotune.py`: from data to a measured candidate with one command, on Linux and Windows. It recognises and checks the data, measures
  whose view the labels are and whether the positions are quiet, keeps a test set apart, tunes with a sweep of priors, builds both engines for up to five
  candidates and plays them, up to an SPRT. It goes on after a stop. `promote` writes the patch for a new default. Tests: `tuner/at_tests.py`, in
  `tools/ci_invariants.sh --full` and on Windows in the full CI runs.
- `resolve.py --epd`: labelled positions that are not quiet as input. `apply_params.py` writes LF on Windows as well.
- `extract.py --phase-balance F` (off by default): keeps the share F of the positions, chosen so that the game phases come close to a fixed distribution
  with more middlegames. A first pass counts the phases, so the features of a dropped position are not computed; the draw is a hash of position and seed. No
  game result yet. Without the option the sets do not change. `micro_tests.py`: X13 and X14 are new.
- `gen_data.py --nodes N`: self-play with fixed nodes per move. It uses the new `tests/match.py --single`, one game per opening: with fixed nodes the two
  games of a pair are the same game (20 of 20 pairs at 25,000 nodes). It takes only random openings, because rounds that draw from a book repeat them
  (250 rounds of 2000 games from `noob_3moves`: 71 % of the openings), and it refuses a round whose file exists.
- `match.py` warns when it saves such pairs, and `extract.py` counts the games that repeat another one. The sets do not change. `micro_tests.py`: D1 and
  X12 are new.
- Labels: a decimal in any field was read as the label. `sf11=0.0` (a score) became a win for Black, `c1 0.23; c2 1.0;` became 0.23. Only fields
  that hold a result count now; `c2 1;` and `| 35 | 0` are read, several different bare decimals are no label.
- Broken positions: a line with two kings ended `extract.py` with a traceback; pawns on rank 1 or 8, castling rights without a rook, Chess960 castling
  letters and a king that can be taken went into the set. They are left out and counted in all scripts that read positions, and a file with more than 1 % of
  such lines gives a warning with examples. The sets of valid files are the same as before.
- `resolve.py` reads `.jsonl.gz`. A byte order mark (UTF-8, UTF-16) no longer costs the first line or the file. A zip, 7z, bz2, xz or zstd file stops the run.
- `tune.py --prior-sweep` says when the best prior is the largest of the list. `micro_tests.py`: X11 is new.
- `tune.py` and `fit_ks2.py` need much less memory: the new `tuner/counts.py` reads the counts of a feature set in blocks, on all cores, instead of
  holding them two times as float64. 1.3 million positions: 0.75 GB instead of 4.0 GB, 5.2 million: 1.5 GB. Same tables. `extract.py` no longer
  holds its arrays twice when it joins them. `micro_tests.py`: T12 is new.
- Every option of every script tested. `apply_params.py --revert` could put the original of another `--src` file into `src/eval.asm`, and it dropped changes
  made after the patch: each source now has an original of its own, and `--revert` refuses after a later change (`--force`).
- `fit_init.py`, `fit_scale.py`: a `--cache` name without `.npz` was written but never read.
- `resolve.py` refuses an engine whose evaluation is not that of `src/eval.asm`. `cand_report.py` refuses an unknown candidate; it was skipped without a word.
- `pp_report.py`, `cand_report.py`: `--max-n` is an upper limit; the random choice of games could exceed it.
- `selftest.py` ends with an error when the engine of `--engine` is missing; it said PASSED.
- Every script checks its files, folders and options before the work: a missing output folder ended `tune.py` and `extract.py` after it. `--help` shows the
  description everywhere.
- `tools/ci_invariants.sh --full`: also `micro_tests.py` (new: X10, C3, A3, G4, R3) and `pp_report.py --selftest`.
- `fit_init.py`, `fit_scale.py`: a `--cache` file is refused after a change of the source, the input files or the options. It was used with the old
  tables before, so constants fitted again after a retune belonged to the evaluation before it. The same for `extract.py --cache-dir` after a change of
  `extract.py` itself.
- `fit_special.py` uses the search of `intfit.py`: coordinate descent stopped on the ridge between `EG2_QR`, `EG2_QEDGE` and `EG2_QCLOSE`.
- `extract.py --drop-adjudicated` also drops games ended by the move cap. `extract.py`, `fit_init.py`, `fit_scale.py` and `eg_report.py` read `.gz` files;
  `fit_scale.py` reads every label that `extract.py` reads.
- `check_eval.py --asm FILE` takes the constants and the fixed tables of that file too (`model.use_asm`).
- `apply_params.py` keeps one note of a tune in `src/eval.asm`; `params.json` holds the switches of the tune, and `apply_params.py` names those that differ
  from the source. `tune.py --from-zero --prior-sweep` prints its warning.
- The hash of a feature set leaves out comments and docstrings. Sets with a hash of before have to be extracted again.
- `cand_report.py`: `closed:mix` (was `closed:eth`), `over` is part of the default list. `pairs_report.py` splits by the `game=` tag. `gen_data.py` stops
  when `tests/match.py` fails.
- `tuner/README.md` and the headers of the scripts are rewritten. `micro_tests.py`: M5, X9, A2 and C2 are new.
- New `tuner/fit_tables.py` (with `fit_tables.c`): fits the table of `EV_KZONE` or `EV_PAIRS`; it reproduced the first `kzone_pf`. `--selftest` also in
  `tools/ci_invariants.sh --full`. `tuner/weights/` holds the unrounded weights of both tables.
- New `tuner/engine_report.py`: compares the static evaluation of builds on labelled positions.
- `check_eval.py --asm` reads the piece-pair and king-zone tables of that file too, not only the tuned tables.
- New `tuner/cand_report.py`: offline check of evaluation candidates (closedness, candidate passers, a knight far from both kings, overloaded
  pieces, the groups of terms that are off by default) on top of the current evaluation, with a control and a bootstrap per source; the
  positive control (`group:ppairs`) and `--selftest` against the plain definitions. `extract.py --boards` stores all piece bitboards.
- `tune.py --optimizer newton` (new `tuner/newton.py`): L-BFGS that starts from the Gauss-Newton matrix of a sample of the positions, with
  the exact gradient of all. 1.04 million positions, prior 100: 6 iterations in 33 s; L-BFGS 975 s and Adam 297 s end above it.
- New `tuner/fit_ks2.py`: fits the constants of the king safety core with their exact gradient, alone or together with the tables
  (`--with`); `--selftest` (also in `tools/ci_invariants.sh --full`). `extract.py --ks2-inputs` stores what it reads.
- `fit_init.py`, `fit_scale.py`: the search over integer constants also moves all constants together (new `tuner/intfit.py`). Coordinate
  descent stopped on the ridge between `IN_BIAS` and `IN_PAWNS`: on 1.3 million positions it found a loss gain of 0.00024 where 0.00031
  is possible. The `EV_INIT` constants tested so far (E14) come from it. `--rounds` is gone.
- `extract.py --qsearch`: the resolved position has to pass the filters again. About one in six was a position in check.
- `extract.py` stores a hash of the constants and fixed tables behind the offsets, and `tune.py` refuses a feature set of another
  `src/eval.asm` (`TUNE_STALE_OK=1` loads it). Until now such a set was used without a word.
- `tune.py --lam` fits K to the blended target instead of the game results alone.
- `tune.py` no longer calls a lower validation loss an improvement of the engine. `micro_tests.py`: X6 .. X8, T9, T10 and C1 are new.
- `tune.py` names the switches of a feature set that differ from the defaults of the source, instead of printing the whole list. The hash
  of a feature set leaves out `K_TUNE`; a set that already holds a hash has to be extracted again.
- `tune.py` rounds the tables together instead of one by one (`round_best`, `newton.round_plane`): the most sensitive value first, every
  next one around the point that makes up best for the errors so far. Rounded alone, `pp_king_us_w` and `pp_king_us2_w` moved the
  evaluation by about 10 cp (RMS). A tune of all tables on 1.17 million positions, prior 100, `--norm-scale asm`: gain on the validation
  games 0.00066 instead of 0.00046 (0.00067 before the rounding), mean |eval| on target instead of 1.4 % above. `micro_tests.py`: T11.
- `apply_params.py` refuses a table entry beyond 3000 cp, and `tune.py` warns about `--optimizer newton` without a prior: on 5000 positions
  such a tune gave entries of 143,000 cp (refused before too, for its validation loss).

## 1.3 (2026-12-15)

Against 1.2: about +120 Elo; against 1.1: about +155 Elo; against 1.0: about +190 Elo.

### Evaluation

- **Piece-pair values** (`EV_PAIRS`, on by default; ablation `X29_NOPAIRS`): every pair of pieces except pawn-pawn gets a value by
  the two piece types, their colours and their relative position; the table (`pairs_pf`, 17,280 entries, `tools/gen_pairs.py`) is fitted
  to reference evaluations of 1.55 million positions (`CREDITS.md`) and used at 70 %. +46.5 ± 15.2 Elo at 10+0.1 (1000 games, old
  tables). The sum is updated lazily (`PAIRS_LAZY`, same tree; ablation `-DPAIRS_LAZY=0`). Off with `BB` 0. New test
  `tests/t_pairs.py` (test build `-DPAIRVERIFY`, eight faults `-DPAIRBREAK` that must be caught).
- **Evaluation tables retuned for `EV_PAIRS`** (`tuner/tune.py`, pair table as a fixed offset, 4.35 million positions): +20.6 ± 9.8 Elo
  at 10+0.1 (1810 games; SPRT [0, 4] stopped at LLR +2.91, just short of H1). The explicit threat terms gave way to the pair table,
  which already holds the geometry of an attacked piece. The tables are not tuned for `-DEV_PAIRS=0`.
- **Pawn-pair values** (`EV_PPAIRS`, E34, on by default; ablation `X30_NOPPAIRS`): every pair of own pawns and every own-enemy pawn
  pair is worth one of 942 slots (file difference, both ranks; `tuner/model.py`); kept in the pawn cache (`EV_PHASH` now follows the
  switch; ablation `S2_NOPHASH`). All tables tuned again with it: +40 Elo at 10+0.1 (SPRT [0, 4] against the build before). New test
  `tests/t_ppairs.py` (faults `-DPPBREAK=1..3`); `tuner/pp_report.py` (new) chose the layout.

### Tuner

- Feature extraction about 9 times faster: `model.asm_defines` reads the `%define`s of `src/eval.asm` once instead of for every
  position.
- `EV_PAIRS` is a fixed offset per position in the model (`model.pair_offset`); `extract.py`, `tune.py`, `fit_scale.py`,
  `fit_init.py`, `micro_tests.py` and `selftest.py` see the same evaluation as the engine. Feature sets extracted before must be
  extracted again. New: `extract.py --cache-dir`, `extract.py --pawns`, `pairs_report.py`.

### Search

- **Quiescence: SEE limit and stand pat from the table** (`QS_SEEM` 36, `QS_TTSP` 1, on by default; ablation `X28_noQS`): a capture
  whose SEE is at least −`QS_SEEM` is searched (before: at least 0); an undecided TT score of the node replaces the static eval as
  stand pat when its bound allows. +3.8 ± 6.5 Elo at 10+0.1 (3600 games, no decision); tactics 812 against 800 of 1146 at 1 s.
- **SEE pruning of quiet moves** (`SEE_PQ` 2, on by default; ablation `X26_noSEEPQ`): a quiet non-checking move is dropped when its
  SEE is below −`SEE_QA` · lmrDepth² (non-PV, not in check, after the first move, side to move has a piece besides pawns).
  +9.5 ± 11.0 Elo at 10+0.1 (1210 games, no decision); time to depth −6 .. −21 %.
- **Fewer makes, same tree (speed):**
  - `EVPRE` and `PPKING` (on by default; `S8_NOEVPRE` turns both off): legality decided before the make at nodes in check, and for
    quiet king steps. +7.1 ± 6.6 Elo at 10+0.1 (SPRT [−3, +1] H1); tests `tests/t_evpre.py` (`-DEVPREVERIFY`) and `t_ppverify.py`.
  - `PPFAST` (on by default; `S9_NOPPFAST`): `pp_ok` skips the slider lookups for pieces off the lines of either king; −0.9 %
    instructions.
- **`LMPSKIP`** (on by default; `S10_NOLMPSKIP`; it changes the tree): once the LMP count of a node is reached, the rest of the move
  list is passed once and every quiet move that `pp_ok` decides is dropped there. With `EVPRE` and `PPKING`: +11.7 ± 8.1 Elo at
  10+0.1 (SPRT [−3, +1] H1). Test builds `LMPSKIPVERIFY` and `MCNTVERIFY`, test `tests/t_lmpskip.py`.
- **More correction tables** (`CORR_X`, on by default, 3; `E37_NOCORRX` turns them off): next to the pawn table of `EV_CORR`, one
  table by the knights and bishops of both sides (bit 0) and one each by the other pieces of White and of Black (bit 1). The entries
  add up (at most `CORR_TOT` 32 cp) and learn the same error at the rate 2^−`CORR_RSX`. About +10 Elo: SPRT [−4, 2] at 10+0.1 H1 on
  two machines (+15.4 ± 11.2, 1086 games; +13.0 ± 10.3, 1152). The golden references were recorded again. Off with `BB` 0.
- **Pawn correction history** (`EV_CORR`, on by default, `CORR_RS` 3; `E17_NOCORR` turns it off, `E17_CORR5` learns four times slower):
  the difference between the search result and the static eval is learnt per pawn structure and added to the eval (at most `CORR_CAP` 16
  cp). About +10 Elo: SPRT [0, 4] at 10+0.1 H1 in two runs (+14.4 ± 8.0, 2034 games; +12.1 ± 7.2, 2534). Before it was made the default
  two faults of the old form were fixed: an index where a white and a black pawn four ranks apart cancelled, and a learning rate at
  which one update learnt the whole error (now 1/8 of it at depth 8). Off with `BB` 0.
- **`SEEKM`** (off; candidate `S7_SEEKM`): after an iteration with |score| ≥ `SEEKM_T` the next one does no razoring and no reverse
  futility, so a quiet mating move is found (`t_matedist` depth 6: 84.8 → 98.3 %). +0.3 ± 11.9 Elo (no decision). It was on by
  default for a short time with `ROOT_INFO`: −16.8 ± 13.4 Elo for both; to be retested alone.
- Golden references recorded again with each default change; their build flags are those of `tests/t_ttr50.py` (`GOLDEN`).

### UCI output

- **`ROOT_INFO`** (off; candidate `M2_ROOTINFO`): a root with a single move is searched (at most `ROOT1_MS` 500 ms under a clock)
  so the GUI shows a score and depth; a root without a legal move prints `info depth 0 score mate 0` or `cp 0`. Test
  `tests/t_rootinfo.py`.

### Continuous integration and release

- **CI** (`.github/workflows/ci.yml`): more tests in the first job; new jobs `invariants` (`tools/ci_invariants.sh`, every check that
  builds its own instrumented engine, run as parallel parts), `test-builds` and `windows`. A full run (release, weekly, manual) adds the
  long variants, the tuner self-test and the tablebase checks with real Syzygy files (`tools/ci_tables.sh`, `tools/get_syzygy.sh`).
- **Release** (`.github/workflows/release.yml`): the tag must be on `main`, the full CI runs first, the packaged engines are checked
  on Linux and Windows, and the release is published only when every job passed. Actions moved to Node 24.
- The Linux engine is linked with `-z noexecstack`: the objects carry no `.note.GNU-stack`, so the file had no `PT_GNU_STACK` and a
  kernel before 5.8 mapped every readable page of the process as executable. Code, data and the Windows exe are the same bytes.
  New `tools/check_binaries.py` (static ELF, stack not executable, no writable and executable segment; exe NX compatible, large
  address aware, imports only `KERNEL32.dll`); CI runs it on the built files, the release on the packaged ones, and the release
  runs the golden search on the packaged Linux engine.
- `build/build.sh` and `tools/build_candidates.sh` build in parallel (`BUILD_JOBS`, `JOBS`; the files are the same).
- Windows unit test builds: the start loops of the concurrency tests call `SwitchToThread` (32 units on 4 processors took minutes).
- `tests/t_smp.py` uses at most one thread per logical processor for its timing checks; `tests/_eng.py` looks up the default
  engine only when asked; `tests/t_ks2.py` stops at once on an engine that is not a `-DKS2VERIFY` build.

### Test and match tools

- New: `tests/prune_ab.py` (same tree, time to depth, pawn endings of a pruning change), `tests/t_matedist.py` (shortest mate found
  under depth, movetime and a clock), `tests/perf_profile.sh` (a perf profile of the search alone: counters per node, top-down levels,
  hash sizes and huge pages, hot functions).
- `tests/t_units.py` compares the whole info lines of three units with unit 0 (self-test `-DUNITPVBREAK`): a unit k ≥ 1 of the
  `-DUNITTEST` builds printed a wrong promotion letter (`h5h1n` for a rook move); fixed (`ob_move_pc`, test builds only).
- `tests/_eng.py`: a character that the console code page cannot show (a Windows pipe uses cp1252) is written as an escape; `t_syzygy.py`
  ended with `UnicodeEncodeError` on a directory name with non-ASCII letters in its path check (the CI Windows runner).
- `tools/lint_scripts.sh` checks that the sources, scripts and build files hold only ASCII; the Windows path check of
  `tests/t_syzygy.py` writes its non-ASCII directory name as an escape.
- `tests/match.py`: a move that ends the game by the rules is scored by the rules before any adjudication; the ply cap is 400.
- `tests/t_ttr50.py`: the kept-table check tests the rule itself (every mate either search reports fits the limit).
- `tests/t_pv.py` accepts move number 1 again within a depth (an aspiration re-search); several scripts stop with one `ERROR`
  line when the engine is missing and print no "no engine found" note when one is given.
- `tactics/tools/run_suite.py`: time to solution of a position whose last PV head was wrong; `tests/cand_matrix.py` reuses a match
  only when the hashes and settings match; `tests/t_epd_play.py` and `tests/t_endgames.py` count illegal moves and engine failures
  as failures; `tools/lint_scripts.sh` checks more scripts.

### Tuner fixes

- `apply_params.py` refreshes its backup `tuner/eval.asm.orig` when the source changed since its last patch (`--revert` could restore
  an outdated source).
- `fit_init.py`, `fit_scale.py`, `fit_special.py` and `eg_report.py` default to `model.K_TUNE` (2.876).
- `extract.py` stops with a message when the input gives no position.

## 1.2 (2026-12-07)

Against 1.1: about +35 Elo; against 1.0: about +70 Elo.

### Evaluation

- **King safety core** (`EV_KS2`, on by default; +10.1 ± 10.9 Elo at 10+0.1): one term for the safety of the king in place of the
  danger table of `EV_KDANGER` and of the king shield: attackers of the king ring and their weights, attacks next to the king, weak
  ring squares, safe checks per piece type and unsafe check squares, blockers of either colour, flank attack and defence, mobility
  difference, shelter / storm tables with castling (kept in a per-thread cache), and a quadratic danger. Every constant is a build
  constant (`KS2_*`); the defaults come from a logistic fit of the static evaluation on self-play and external games (checked on
  games not used for the fit). The conversion `KS2_MGS` / `KS2_EGS` is the option `T87` / `T88` of a `-DTUNE` build. Candidates
  `X20_NOKS2` (off) and `E27_KS2R` (the reference constants).
- **Tests:** `tests/t_ks2.py` recomputes every value of `EV_KS2` from the position (test build `-DKS2VERIFY`), also through the
  shelter cache; the reference is `tuner/ks2.py`. Golden references: `tests/golden_depth8.json` 2,250,145 → 2,303,077 nodes;
  `golden_depth8_noscmg.json`, `golden_depth8_nostaged.json`, `golden_depth8_ttfirst.json` and `golden_depth8_noklines.json` recorded
  again; the references of the older searches (`golden_depth8_zeval10.json`, `golden_depth8_sem2.json`, `golden_depth8_nosing.json`,
  `golden_depth8_nosing_nocont.json`) keep their files and take `-DEV_KS2=0` in their build flags.
- **Tuner:** `EV_KS2` enters the model as a fixed offset per position (`tuner/ks2.py`): `model.py` computes it, `extract.py` stores
  it in the feature set and `tune.py` adds it to the linear evaluation. `check_eval.py` is exact with `EV_KS2` on; feature sets
  extracted before this change must be extracted again.
- **Endgame class rules** (`EV_ENDG3`, off by default; candidate `E31_ENDG3`): scale factors for six 4- and 5-piece endings in the
  second scale rule set, checked before its class rules: KRP-KR, KBP-KB, KBP-KN, KP-KP, KR-KP and KNN-KP (header of `src/eval.asm`).
  The ten constants `E3_*` are fitted to tablebase verdicts. Against the tablebases the error of the static evaluation falls by 7 to
  69 % in these classes and does not change in the others. The switch is bit 30 of `evalcfg`; the default build is unchanged.
- **Tuner and tests:** `tuner/model.py` evaluates the new rules (`scale_class3`; the scale factor now takes the side to move), and
  `check_eval.py` is exact with `EV_ENDG3` on. `fit_init.py` and `fit_scale.py` pass the side to move; `fit_scale.py` keeps the `E3_*`
  factors fixed. `tests/t_eval.py` leaves positions of at most 5 men with at most one pawn per side out of the tempo check when
  `EV_ENDG3` is on (their factors depend on the side to move).

### Search

- **Syzygy tablebases** (`SYZYGY`, on by default in the bitboard build; ablation `A7_noSYZYGY`; with tables +9.3 ± 6.0 Elo from
  the starts of `tests/endgames.epd` at 10+0.1, SPRT [0, 4] accepted after 562 games; no loss seen on the normal book (SPRT
  [−3, 1] stopped at 500 games, LLR +0.45)): WDL and DTZ tables of 3 to 5 men (new source part `src/p8_tb.asm`; UCI options
  `SyzygyPath`, `SyzygyProbeDepth`, `Syzygy50MoveRule`, `SyzygyProbeLimit`; console commands `tbinfo`, `tbraw`, `tbrawz`,
  `tbprobe`, `tbdtz`). The files are mapped read-only when the path is set (the Windows layer gains the file calls); the decoder
  is shared by all threads and never reads outside a file. The search probes after captures and pawn moves (a win scores
  29799 − ply), and while a table can be probed the transposition table and the pruning treat that band as decided (a setting that
  changes that bound clears the transposition table); the root moves are ranked by DTZ and only the best rank is searched.
  Without tables the search is the one without the switch (the golden references are unchanged); the release build gains the
  four options and about 5 MB of decoder memory. Tests `tests/t_syzygy.py`, `t_tbsearch.py`, `t_tbroot.py`, `t_tbspeed.py`,
  `t_syzygy_off.py`, `t_evbound.py` (test build `EVBOUND`), test builds `TBPROF` and `TBVERIFY`, lint `tools/check_decb.py`;
  `sprt_candidate.bat` passes `SPRT_EXTRA` to `tests/match.py`.
- **Fifty-move rule in the TT** (`TT_R50`, on by default, off with `DEV8SEARCH`; ablation `X25_noTTR50`; +2.4 ± 11.8 Elo on the
  normal book after 1020 games, SPRT [−3, 1] stopped at LLR +0.37): a mate or tablebase score read from the transposition table
  is used only when the node's fifty-move counter leaves room for it (the entry may come from a path with a lower counter);
  otherwise the node is searched as after a miss. Every golden reference is identical with it on; with tables it removes false
  tablebase losses at high counters. New test `tests/t_ttr50.py` with the test build `TTR50VERIFY`.
- **History feedback** (`B2_TTH`, `B2_BEST`, `B2_PRM`, on by default; +25.5 ± 11.1 Elo at 10+0.1, SPRT [0, 4] accepted after 1080
  games): a TT cutoff rewards a quiet TT move and punishes an early quiet move of the parent; an exact node gives the best move the cutoff
  bonus and the other moves searched the malus; a cutoff punishes the parent's first quiet move. Without `CONTHIST` (and with `-DDEV8SEARCH`) the three are off. The gain
  shows at 10+0.1, not at 3+0.03.
- **Golden references:** `tests/golden_depth8.json` 2,217,779 → 2,250,145 nodes; `golden_depth8_noscmg.json`,
  `golden_depth8_nostaged.json`, `golden_depth8_ttfirst.json` and `golden_depth8_noklines.json` recorded again; the references of the
  older searches (`golden_depth8_zeval10.json`, `golden_depth8_sem2.json`, `golden_depth8_nosing.json`, `golden_depth8_evalfull0.json`)
  keep their files and take `-DB2_TTH=0 -DB2_BEST=0 -DB2_PRM=0` in their build flags. New candidate `X19_NOB2` (the three off).
- **Tunable:** `B2_TTM` and `B2_PRMS` are the options `T85` and `T86` of a `-DTUNE` build (`tools/spsa.py`).
- **Time management** (`X23_TMSPSA`; SPRT [0, 4] accepted at 10+0.1): from an SPSA of the eight time constants T12 .. T16 and
  T80 .. T82 at 10+0.1, the share of the game curve goes from 140 to 132 at the start (`TMC_F0`) and from 260 to 288 from ply 60 on
  (`TMC_F1`): less time in the opening, more in the middlegame and the ending, where most of the moves that lose a game are played.
  The weight of a score drop against the previous iteration goes from 12 to 10 per cp (`TM_FALLI`, new name of the constant T13;
  `TM_FALLS` names T12). New candidate `X24_TMOLD` (the old values). The other five constants stayed within the noise of the run.

### UCI output

- **Ponder move:** a root line of one move (the search ended inside an iteration, for instance during a fail high at the root) gets
  the reply that the transposition table holds, when that reply is legal and the game does not end there in a draw (repetition,
  fifty-move rule, insufficient material). It is the ponder move of `bestmove`, and the last `info ... pv` line shows it too.
- **Console:** the FEN of the `d` command carries the fullmove number of the position's FEN plus the moves played since.

### Fixes

- **Scale factor at eg = 0** (`EV_SCTIE`, default 1): the strong side of the endgame scale factor is the side the eg score favours.
  At exactly eg = 0 the code took Black, and with `EV_SCMG` Black's factor also scaled mg, so a position and its colour mirror could
  get different values (934 of 5.2 million positions, by up to 56 cp). The sign of mg now decides that case. Bench nodes and
  `tests/golden_depth8.json` are unchanged. `EV_SCTIE` 0 builds the old rule; the switch is bit 29 of `evalcfg`.
- **`EV_INIT` and the scale factor:** the correction can take eg to 0, and the strong side was taken from the corrected eg, so Black's
  factor could scale a position White was winning (a colour asymmetry of up to 144 cp). The strong side now
  comes from eg before the correction. `EV_INIT` is off by default; the default build is unchanged.
- **`tuner/model.py`, `tuner/fit_init.py`:** both pick the strong side as the engine does (eg before the `EV_INIT` correction, the
  `EV_SCTIE` rule at eg = 0). `fit_init.py` also left out the `EV_SCMG` factor of mg and was off by up to 275 cp at low phase; the
  `IN_*` constants of the source were fitted that way. Both now reproduce the engine exactly.
- **`tuner/tune.py`:** with a sweep over priors, every `_prior<P>.json` carried the loss and mean |eval| of the main run, so the safety
  check of `apply_params.py` read the wrong numbers. Each file now carries the numbers of its own run.
- **`tuner/fit_scale.py`:** it took the strong side from eg after the `EV_INIT` correction and Black at eg = 0, and computed the taper
  in floating point. It now evaluates exactly as the engine does (checked position by position), fits on a training share and reports the
  change of the held-out loss with a bootstrap interval (`--val`, default 0.2). Caches of the old version are refused.

### Test and match tools

- **`tests/t_uci.py`:** the expected engine name comes from `src/p1_data.asm`; the version was written into the test.
- **`candidates/FLAGS.txt`:** two numbers were used twice; `X5_NOTHREATS` and `X6_NOPINS` are now `X21_NOTHREATS` and `X22_NOPINS`.
- **New `tests/t_mirror.py`:** the colour-mirror check of the evaluation on large position sets: EPD files, the games of
  `match.py --save-games`, random endgames of 35 material sets. It finds the two scale-factor faults above, which the 1500 positions
  of `t_eval.py` miss. `tests/README.md` says when to run it.

### Tuner

- **`tuner/check_eval.py`:** `--fens` adds the positions of text files (for example the output of `tests/t_mirror.py --out`).

## 1.1 (2026-11-30)

Against 1.0: +35.6 Elo.

### Search

- **Search constants retuned by SPSA** (20 values, 23,000 games at 5+0.05): reverse futility 82 · d − 39 · improving (was 85 / 35),
  futility 95 + 92 · d (110 / 90), `NMP_EDIV` 182 (200), `LMR_HT` 7490 (8000), razoring 127 + 256 · d² (130 / 250), `DELTA_M` 180
  (200), `CH_PM` 2944 (3000), `SEE_CM` 21 (20), continuation bonus 145 / 1580 (150 / 1500), quiet history bonus 15 / 1668 (16 / 1600),
  capture history bonus 122 / 1182 (120 / 1200), LMR table 0.763 + 0.2149 · log2 d · log2 m (0.75 / 0.2135), `ASP_W` 16 (20).
  The literal constants of reverse futility, futility, the quiet history bonus and the LMR table are now defines (`RFP_M`, `RFP_IMP`,
  `FUT_B`, `FUT_M`, `HIST_BA`, `LMR_TB`, `LMR_TF`). +6.3 ± 11.7 Elo at 5+0.05 (1000 games), +5.4 ± 12.1 Elo (840 games of a non-regression SPRT [−3, 1], stopped at LLR +0.66) at 10+0.1; six more
  arasan2026 positions solved at 1 s and at 3 s, the other tactics suites unchanged. Every golden reference file is re-recorded
  (`tests/golden_depth8.json`: 2,364,472 → 2,215,970 nodes).
- **Staged move picking** (`STAGED`, default 1; implies `TTFIRST`): a node searches the TT move before any move is generated
  (`tt_pseudo` checks on the bitboards that the move is in the generator's list), then the good captures (generated alone), then the
  killers (checked with `tt_pseudo`), and generates the full list only for the quiet moves and the bad captures. The order of the score
  bands is kept, and the moves picked in the first stages are swapped to the front of the full list as `pick()` would have left them.
  A cutoff before the quiet moves costs no quiet generation and no history lookup: 6.2 % fewer instructions per node with a tree of the
  same size (900 positions at depth 11), +16.5 ± 9.2 Elo against the search without stages (2 × 1000 games, 3+0.03), same tactics solve
  rate. Candidates: `S5_NOSTAGED` turns it off, `S3_TTFIRST` keeps only the TT move stage (+1.7 ± 9.2 Elo).
- **Two speed-only changes of capture scoring** (`CAPIDX`, `QSSEE`, default 1): `score_moves` looks up the capture-history entry of a
  capture once instead of twice (`CAPIDX`), and quiescence skips the second `see_ge` for a capture that `score_moves` already found to
  lose (`QSSEE`). The search is unchanged (golden identical); together 0.9 % less time at the same nodes. Candidate `S4_NOSEEREUSE`
  turns both off.

- **Capture history** (`CAPHIST` 2, default):
  - A table `[piece][to square][victim]` per thread, cleared by `ucinewgame`.
  - A capture that causes a cutoff gets min(120 · depth, 1200) as a bonus. Every capture searched before the cutoff move gets the
    same amount as a malus, also when a quiet move cuts.
  - The history is added to the MVV-LVA score in the main search and in quiescence.
  - With `CAPHIST` 2 the good / bad split of captures follows the history: a capture is good when SEE ≥ −10 − history / 64.
  - Result: +9.4 ± 13.7 Elo in 1000 games at 3+0.03 against the 1.0 search.
- **New switches, off by default** (measured and not taken; status in [docs/README.md](docs/README.md)):
  - `NEG_EXT`: negative extension of a TT move that is neither singular nor a multi-cut.
  - `PROBCUT`: ProbCut at non-PV nodes from depth 5.
  - `CAP_LMR`: late captures with a low capture history searched one ply shallower.
  - `LMP_SF`, `PR_MAXD`, `RFP_MAXD`: an alternative late move count and the depth limits of the late-move and reverse futility pruning as switches.
- **`-DTUNE` builds:**
  - 23 more constants are UCI options (`T62` .. `T84`): singular margins, SEE pruning, history and continuation bonuses, capture history,
    the LMR table, aspiration window, pruning depth limits, late move count, IIR depth, the capture-ordering SEE limit and the time curve.
  - Values that broke the search are guarded: an aspiration window of 0, LMR table entries outside 0 .. 63, and time curve values below 1.
  - Negative option values are accepted.
  - A `-DTUNE` build at the default values searches exactly as the release build.

### Evaluation

- **Open lines against the enemy king** (`EV_KLINES`, default): on the king's file and its two neighbours, files without any pawn in
  front of the king, own pawns storming within three ranks of it, and own rooks and queens on files without a shelter pawn. Middlegame
  only. Result: +6.6 ± 14.0 Elo in 1000 games at 3+0.03; tactics results unchanged.
- **Scale factor on the mg part** (`EV_SCMG`, default 1, ablation `X17_NOSCMG`): the endgame scale factor multiplied only the eg part,
  and the phase counts pieces, so at low material a draw rule left part of the mg score standing (KR+B – KR has phase 5: 5/24 of it).
  The mg part now gets the factor `sf + (64 − sf) · ph / 24`. +8.2 ± 9.3 Elo in 2 × 1000 games at 3+0.03; tactics: 11 more positions
  of the hard set. On the tuner's data the drawn rook and queen endings gain most (KR+B – KR, KR+N – KR, KQ – KQ about half of their
  loss); the two data sets from games at depth 12, where KR+B – KR scores 0.74 for the side with the bishop, do not gain.
- **Retuned evaluation tables** (default): the piece-square tables and the evaluation terms were tuned on 4.8 million quiet positions
  (the engine's own self-play games and the external sets, prior 500) and rescaled to the mean |eval| of the previous tables. The
  pieces lose value against the pawns (piece-square averages: queen −14, rook −7, minors −4 cp), endgame mobility and king attack a
  little, and the open lines against the king gain. +9.7 ± 9.6 Elo in 2 × 1000 games at 3+0.03 (LOS 97.7 %). The weights of the king
  danger index (`KD_*`) were searched as integers with the danger table refitted: no better set, unchanged.
- **Three speed-only switches** (`EV_SFAST`, `EV_KLBITS`, `EV_BRSIGN`, default 1): the scale factor 64 of most positions is taken
  without calling `ev_scale` (`EV_SFAST`; the pawn threshold follows the constants of rule 6), the king-line terms are counted with
  bitboard operations (`EV_KLBITS`), and two sign choices lose their branches (`EV_BRSIGN`). Every evaluation value and the search are
  unchanged; together 1.5 % less time at the same nodes. Candidate `S6_NOEVSPEED` turns all three off.
- **Retuned values of switches that are off:**
  - `EV_IMBAL` (material imbalance) and `EV_INIT` (initiative) were tuned from zero.
  - Neither is the default: `EV_IMBAL` −23.2 ± 18.8, `EV_INIT` −1.5 ± 14.1.
- **`EV_OSCALE`** (test builds): scales the evaluation by N/1024.

### UCI output

- The info line printed after the helper threads have stopped now counts the nodes of every thread. Before, nodes and nps could drop
  in the last line.
- `nps` is computed from the same node count as `nodes`, as nodes · 1000 / max(time, 1).
- When the Lazy SMP vote picks a helper's move, its seldepth is shown together with its depth, score and line.

### Fixes

- **`EV_INIT`:** the "almost unwinnable" rule now also requires that no passed pawn is on the board.
- **`EV_IMBAL`:** two entries that repeated the bishop-pair term are fixed at 0.
- **50-move rule and checkmate** (`R50MATE`, default 1): a node at half-move clock 100 was a draw even when the side to move was
  checkmated, so a mate given on the 100th half-move was not seen (mate in 1 with the clock at 99, mate in 2 at 97). Such a node is now
  a draw only when the side to move is not checkmated. `R50MATE` 0 builds the old rule.
- **Razoring below a mate score** (`RAZOR_MATE`, default 1): with alpha already a mate score, eval + margin is
  always below alpha and the quiescence search cannot find a quiet mate, so razoring cut away a shorter mate than the one found. The
  switch skips razoring there, as reverse futility already does for a mate beta. 120 positions with a brute-force mate distance
  (mate ≤ 4, depth 20): the exact distance in 104 instead of 90, with 1.6 % fewer nodes. The golden references of the builds
  with razoring are re-recorded (`tests/golden_depth8.json`: 2,215,970 → 2,217,779 nodes; only positions with a mate score change).
- **Numbers in UCI commands:** a value past 2^31 − 1 wrapped (`go movetime 4294967296` was read as 0 and gave an instant move, a depth
  of 2^32 + 5 as 5). Such a value now saturates at 2^31 − 1. `tests/t_robust.py` checks it.
- **Pre-make pruning test** (`PREPRUNE`): it used a fixed depth limit and late move count. With `PR_MAXD` below 6 it pruned moves that the
  pruning after the move no longer covers. Both tests now share one definition; the default search is unchanged.
- **`tests/match.py`:**
  - Games ended by a threefold repetition or the 50-move rule that could only be claimed on the next move. Now they end only once it
    happened on the board.
  - A forced move answered without a score line was recorded with score 0. It now keeps the previous score.
- **`tuner/tune.py`:** `--seed` had no effect on the validation split; it now selects a different split.
- **`tools/spsa.py`:**
  - Negative values were clipped to 0, and the folder of `--out` was not created.
  - The start-up check refused parameters that are in use but act only in some positions or deeper searches (endgame scale, history
    bonus limits, rare thresholds), and named a switch that is off as the reason. A `-DTUNE` build now declares as options `T<n>` the
    slots its code uses; the check refuses only a parameter the build does not declare, and a search that does not change gives a note.
  - The check waited without limit for an engine that stopped answering; it now stops with an error.
- **`--help`:** fixed for `tuner/tune.py` and `tests/t_eval.py`; both stopped with an error.
- **Build:** `build/build.bat` can link with MSVC `link.exe`.
- **Tests:**
  - Tests, tactics runner and verify scripts find an engine built into `dist/`, so a fresh checkout works after building.
  - Several checks could not fail:
    - `t_uci` compared Hash sizes at a depth where every size gives the same tree;
    - `t_pv` ignored the expected mate distance;
    - `t_robust` accepted a missing answer;
    - `t_chshared` compared searches of different length.

### Test and match tools

- **`tests/match.py`:**
  - `--book auto|random|FILE` starts games from an EPD book. The default `auto` uses `tests/books/noob_3moves.epd` (added).
  - `--no-draw-adj` keeps win adjudication but plays drawn games to their end.
- **New `tests/cand_matrix.py`:** every candidate build against the default on several seeds, with a pooled summary and LOS. A stopped run
  continues where it stopped.
- **New and extended checks:**
  - `t_smp`: the node count of the info lines never goes down within a search, and Threads 1 after a 32-thread search matches a fresh process.
  - `t_pv`: nps against nodes and time, and the exact mate distance.
  - `t_perft`: the published perft totals of the six standard positions.
- **`t_ordering`** reports the capture-history counters.
- **Diagnostic builds:**
  - `-DHSTAT` (console command `hstat`): counters of continuation-history pruning and of the LMR history step.
  - `-DPCVERIFY` (`pcstat`): ProbCut without cutting, counting how often a would-be cut is refuted.
- **New `tools/build_testbuilds.sh` / `.bat`:** build the test builds used by `verify_smp.bat` and `verify_units.bat`.
- **New `tests/t_ttfirst.py`:** for `TTFIRST` alone (`STAGED` 0): a build that generates eagerly reproduces the search without stages,
  `tt_pseudo` agrees with the generator at every node (also for bit flips and random values), garbage TT moves, a reference
  `golden_depth8_ttfirst.json`; `--selftest` breaks the validator 12 ways.
- **New `tests/t_staged.py`:** for `STAGED`: the default golden, every move of a staged node picked exactly once (`-DSTAGEVERIFY`),
  garbage killers and TT moves (`-DSTGFUZZ`, `-DTTFUZZ`); `--selftest` breaks the stages 5 ways.
- **`ORDSTAT`** counts the position of a cutoff move over the whole node with `STAGED` (the list restarts with each stage).
- **New reference `tests/golden_depth8_nostaged.json`:** the search without stages (`-DSTAGED=0`), which the older references
  (`golden_depth8_zeval10.json` and the others) now need in their build flags.
- **`tests/t_smp_audit.py`** takes `-D` switches, to audit a build with a switch on.
- **New reference `tests/golden_depth8_noscmg.json`:** the default without `EV_SCMG`; the older references of the full evaluation
  (`golden_depth8_nostaged.json`, `golden_depth8_zeval10.json` and the others) now need `-DEV_SCMG=0` in their build flags too.
- **New `tests/t_scmg.py`:** for `EV_SCMG`: the model reproduces the engine with the switch, positions with full material keep their
  eval, `-DSFASTVERIFY` with the switch; `--selftest` breaks the factor 3 ways.
- **`tuner/check_eval.py --endgame N`:** N more random positions with zero to four pieces (pawn endings included), where the scale
  rules and the low phase act.
- **New `tuner/eg_report.py`:** the endgame groups (material) of labelled positions with their share, loss and best eval factor, or
  two engines side by side (`--ab`).
- **New `tests/t_evspeed.py`:** `EV_SFAST` / `EV_KLBITS` / `EV_BRSIGN` reproduce the golden and the eval of the code they replace on
  random and endgame positions (also with other constants of scale rule 6), and `-DSFASTVERIFY` checks every use of the fast path against
  `ev_scale`; `--selftest` breaks the switches 10 ways.
- **New `tests/t_seereuse.py`:** `CAPIDX` / `QSSEE` reproduce the golden, and every capture marked as losing is refused by `see_ge`
  (`-DQSSEEVERIFY`); `--selftest` breaks the mark 2 ways.
- **New `tests/t_tune.py`:** every read of the option table is marked, and a `-DTUNE` build declares its `T<n>` options with the current
  values.
- **`tests/match.py`:** an engine that fails the start-up handshake is stopped instead of left running.

### Tuner

- **New `tuner/resolve.py`:** training positions from the engine's own games.
  - Random positions are searched to a fixed depth, the principal variation is played on the board, and its end is resolved with the
    quiescence search and labelled with the game result.
  - The run can be stopped and continued.
- **`tuner/gen_data.py`:** `--tc` (clock games), `--book` and `--no-draw-adj`.
- **`tuner/extract.py`:** keeps the positions of one game in one validation group (the `game=` tag).
- **`tuner/tune.py`:** `--norm-scale` rescales a tuned evaluation to the mean |eval| of the current tables, so that a retune is measured
  without a change of scale.
- **`tuner/apply_params.py`:** warns when the mean |eval| moved by more than 2 %. The pawn rows 1 and 8 of the piece-square
  tables, which are never read, are written as 0.
- **New `tuner/fit_init.py`:** fits the initiative constants of `EV_INIT` to game results.
- **New `tuner/micro_tests.py`:** tests of the tuning pipeline against independent references.
- **`tools/spsa.py`:**
  - Parameter bounds.
  - The mean of the last iterations as the result.
  - A start-up check that the build uses every parameter.
  - Failed engines counted.
  - `--resume` checks its file.
  - `--book`.

### Defaults compared with 1.0

The default engine differs from 1.0 by `CAPHIST` 2, `EV_KLINES`, `STAGED`, `EV_SCMG`, `R50MATE`, `RAZOR_MATE`, the retuned evaluation
tables and the search constants retuned by SPSA (and by the speed-only `CAPIDX` / `QSSEE` and `EV_SFAST` / `EV_KLBITS` / `EV_BRSIGN`,
which search the same tree). The fixed-depth reference search (`tests/golden_depth8.json`, 60 positions at depth 8) changed from
2,484,151 to 2,217,779 nodes. Every reference file of `tests/t_golden.py` was recorded again. Against 1.0: +35.6 Elo.
