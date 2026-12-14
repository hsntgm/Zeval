# Changelog

Changes to the engine, the tests, the tuner and the tools. Documentation-only changes are not listed.

## Unreleased

### Evaluation

- **Piece-pair values** (`EV_PAIRS`, on by default; `-DEV_PAIRS=0` switches them off; `tools/gen_pairs.py`). Every pair of pieces except pawn-pawn is worth a value that depends
  on the two piece types, their colours and their exact relative position (file difference mirrored, rank difference from the owner's side). The
  table (`pairs_pf`, 17,280 `int16`) was fitted to reference evaluations of 1.55 million positions (source and credits: `CREDITS.md`), on top of this
  engine's evaluation, and is used at 70 %. `init_pairs` expands it into `pairtab` (144 × 256 packed dwords); the
  sum is kept in `mgsc` / `egsc`: `PREM` / `PADD` add and remove the pairs of a captured piece (`pair_sum`), a move changes them in one pass
  (`pair_move`), `recompute_all` builds them from scratch. Undo needs nothing (the scores come back from `ustack`).
  - Held-out positions (67,576): KL to the reference evaluation −14.7 % with the table (−7.4 % on a classical base evaluation). Results of Zeval's own
    self-play (690 games, 56,918 positions, the table never saw them): MSE −0.6 … −1.2 % at 50 % strength, by how the endgame part is weighted.
  - Games, build with `EV_PAIRS=1` against the build without it (the tables of before the retune below): fixed 20,000 nodes +81.7 ± 17.8 (1000 games,
    LLR +5.6); 40 ms per move +54.7 ± 20.2 (800 games, LLR +2.9); **10+0.1: +46.5 ± 15.2 (1000 games, +319 =495 −186)**, the eager build (before `PAIRS_LAZY`) with the old tables. The retune
    below (+20.6 ± 9.8 at 10+0.1) is a test of the tables with the pair table on.
  - Cost: the first version (nps 0.89× at fixed 200,000 nodes, 30 positions, 11 runs; one loop for the removal and one for the placement was 0.77×) is
    superseded by the speed work below. Mean |eval| +9.6 % with the old tables (60,000 positions); the retune below normalises it (−0.1 %).
  - Speed: the two pair loops convert the bit index to the 0x88 square with a 64-byte table (`sq88tab`), and `PAIRS_LAZY` (1, only with `EV_PAIRS`;
    ablation `-DPAIRS_LAZY=0`) updates the pair sum of a plain move or capture only when the position is evaluated or extended (`pair_flush`, called by
    `eval`, `domove`, `domove_null` and `verify_state`; `pend` is in the state block that helper units copy). Castling, en passant and promotions update at once.
    The values are the same integers added in another order, so the tree is the same: 210 positions at depth 8 (the 60 golden ones and 150 endgame
    positions) and 30 random games give identical nodes, scores and best moves with 0, 1 and 2 helper units as without; callgrind (8 positions, 895,223
    nodes): 4,288 -> 3,888 instructions per node (pair engine 3,590 without pairs). `t_perft` with `verify` (every `domove` against `recompute_all`),
    `check_eval`, `t_eval`, `t_mirror` and `t_units` pass.
  - `tests/t_pairs.py` (new): the lazy pair sum under a checker build (`-DPAIRVERIFY`: after every make, unmake, null move and at eval the position
    block with the pending sum added must equal `recompute_all`, exit code 22) on roots that end with each of 85 move classes, two position commands in a
    row, a game past the history limit, helper units and `Threads`; lazy against `-DPAIRS_LAZY=0` (eval, search); 8 deliberate faults (`-DPAIRBREAK`)
    must be stopped. `tbp_verify` adds a pending pair sum before its snapshot (with `EV_PAIRS` a probe after a capture stopped the `-DTBVERIFY` build).
  - `check_eval.py` 0 mismatches in 4,500 positions (the Python model computes the pairs from the definition, not from the engine's table),
    `t_eval.py` (mirror, incremental, tempo), `t_perft.py` with `verify` (every `domove` is compared with `recompute_all`) pass. With the
    switch off the code is the same and `t_golden.py` is identical (2,245,015 nodes, before the retune below).

- **Retuned evaluation tables for `EV_PAIRS=1`** (piece-square tables, material, tempo and all terms; `tuner/tune.py` with the pair table as the fixed
  offset, `--free pst,bp,full --prior 300 --norm-scale asm --k 3.1544`, applied with `apply_params.py`). Data: 4,347,684 positions (4,634,371 before
  duplicates): own self-play 0.90 M, the external quiet set 1.28 M, game sets of two other engines 0.97 M and the pair corpus with soft labels 1.49 M
  (`CREDITS.md`). Validation loss of the rounded tables 0.057134 → 0.056406 (−0.000729, game bootstrap 95 % [−0.000825, −0.000631]); prior 100 and 300
  give the same loss, 300 (less over-fit) is used. 1,245 of 1,611 parameters changed (mean |change| 9.6 cp); the mean piece values rose by the norm-scale
  factor 1.022 (the whole evaluation is scaled to the mean |eval| of the old tables). **+20.6 ± 9.8 Elo against the same build with the old tables (1810 games at 10+0.1, +399 =1119 −292, LLR +2.91 of the bound 2.94
  for [0, 4])**; mean |eval| −0.1 %, q95 +3 %, q99 +4 % (40,000 positions of the depth-12 sets); the search margins are not retuned.
  - Why the tables moved: the pair table already holds the geometry of an attacked piece (a knight a knight's move from the queen is worth +88 mg to its
    owner, a pawn that attacks the queen +96), which the explicit threat terms counted a second time. Tuning with the pair offset set to zero leaves them
    inside the noise (`thr_minor[4]` mg 31 → 31; with the offset 31 → −49, 18 sd; `threat_pawn` mg 14 → −55, 5.5 sd), and the old tables are then
    already the optimum (rounded loss change +0.00005, not different from zero; with the offset −0.0020). Control run on 196,381 positions of two
    depth-12 sets with the pair part on and off (`tuner/README.md`, section "Piece-pair values").
  - The tables are tuned for `EV_PAIRS=1`; a build with `-DEV_PAIRS=0` carries them without the pair part (not tuned for that, see `X29_NOPAIRS`).
  - `K` refitted on the tuned evaluation is 8.8 % lower (1.0 % without the pair part): the pair part adds a spread (rms 45 cp) that the labels reward only
    partly. 294 of the 420 evaluation terms do not occur in the data of this configuration (`EV_PINS` replaces `mob`, `EV_KS2` replaces `king` and
    `kdanger`, `EV_SHELTER`, `EV_IMBAL`, `EV_PAWNS2`, the `EV_P*` pieces and `EV_SPACE` are off): they changed only by the scale factor.
  - Golden references re-recorded (all 13 files; default 2,245,015 → 2,110,632 nodes). `check_eval` 0 mismatches in 1,500 positions (default build and
    `-DEV_PAIRS=1`), `t_eval`, `t_golden` and `tools/ci_invariants.sh` (parts `eval`, `search`, `smp`, and `tuner` with `--full`) pass; the release exe built from this tree is
    byte-identical to the one that was played.

- **`EV_PAIRS` is on by default** (`src/p1_data.asm`; `PAIRS_LAZY` follows it; `BB=0` still forces it off, the pair loops need the bitboards).
  The build is byte-identical (without the debug path) to the former `-DEV_PAIRS=1` build, and `-DEV_PAIRS=0` to the former default.
  Cost without the pair part: 3,590 → 3,888 instructions per node (+8 %, callgrind, 895,223 nodes; `tests/bench_ab.py` measures the nps); memory +144 KB
  `pairtab` (shared by the thread units), `init_pairs` at start-up. Depth-8 golden nodes 2,110,632 → 2,072,136.
  - Tests: `golden_depth8*.json` recorded again for the 11 bitboard variants (the two 0x88 ones are unchanged); `golden_depth8_nopairs.json` (new,
    `-DEV_PAIRS=0`) is the former default reference and keeps the build without pairs covered (`t_golden`, `t_syzygy_off --golden`, `t_ttr50`).
    `tools/ci_invariants.sh`: `same_pairs` compares the default with `-DPAIRS_LAZY=0`. `candidates/FLAGS.txt`: `E32_PAIRS` (the default now) is replaced by
    the ablation `X29_NOPAIRS`.

- **Pawn-pair values** (`EV_PPAIRS`, E34, off by default; `-DEV_PPAIRS=1`). Every pair of own pawns and every pair (own pawn, enemy pawn) is worth
  `ppv[slot]`, 942 slots (file difference 0 / 1 / 2 / 3+, the ranks of both pawns from the owner's side, the files folded by the left-right mirror;
  612 values act, an own-enemy pair being counted by both sides). A linear term of the model (`ppairs`, `tuner/model.py` `pp_slot_own` /
  `pp_slot_enemy`), tuned like the others; `ppv` holds 0 until a tune with the switch on fills it. `init_ppairs` expands `ppv` into `ppt`
  (2 × 64 × 64 packed dwords, 32 KB, shared by the thread units; the slots computed a second time in assembly); `ev_side` adds the pairs of
  each own pawn in the pawn part, so the pawn cache keeps the sum (`EV_PHASH` now defaults to `EV_PPAIRS`). `EV_CFG` bit 32 (`evalcfg` prints
  the 64-bit mask when a bit above 31 is set).
  - The layout comes from `tuner/pp_report.py`: on the E33 mix (2.0 million positions) validation loss −0.00055 (L2 1) / −0.00049 (L2 100)
    against −0.00028 for 196 slots of adjacent files, and nothing from refitting the four pawn-structure terms (−0.000002).
  - Checks: with random values `check_eval` 0 mismatches (with and without the pawn cache), `t_mirror` 0 asymmetric, `prune_ab same`
    without / with the cache / with a 16-entry cache the same tree; with the zero table the `-DEV_PPAIRS=1` build gives the golden tree. The
    default build (ELF and exe) is byte-identical.
  - `tests/t_ppairs.py` (new; `tools/ci_invariants.sh` part `eval`): random values in a copy of the source, the checks above, and three
    deliberate faults (`-DPPBREAK=1..3`) that `check_eval` must catch. `candidates/FLAGS.txt`: `E34_PPAIRS`.
  - Tuner: `ppv` is read by `model.load_tables` and written by `apply_params.py` (with the name of each slot); `model.EVP_TAB` = the
    entries of `evp`. `pp_report.py` takes its layout-2 slots from the model.

- **`EV_PPAIRS` is on by default, with retuned tables (E34).** All tables were tuned again with the switch on (the pawn-pair values a term of
  the tune, from 0; `EV_PAIRS` a fixed offset as before) on the 4.35 million positions of E33: K 2.876 fitted on the E33 tables, prior 100,
  `--norm-scale asm`. Validation loss −0.000736 (95 % [−0.000810, −0.000661]), against −0.000554 with only the pawn-pair values free. Bishop
  pair 15 / 68 → 17 / 69, tempo 18 → 17. SPRT [0, 4] against the E33 build: +40 Elo (10+0.1). The default build is the SPRT candidate byte for
  byte (exe `c6203b3b…`).
  - `EV_PHASH` follows the switch, so the pawn cache is on. Speed on the target machine (depth 15, 20 positions, 9 runs, same tree): the pawn
    cache alone −0.8 % time, with the pawn pairs 0.0 %, the pairs without the cache +9.3 %.
  - Golden references re-recorded (all 14 files; the PST changed, so the builds without the full evaluation too; default 2,072,136 →
    2,048,504 nodes). `check_eval` 0 mismatches (3,030 positions with endgames), `tests/t_ppairs.py` passed.
  - `tests/t_phash.py`: the default has the pawn cache now, so it compares the default with `-DEV_PHASH=0`, the attack maps and a 16-entry
    cache; `candidates/FLAGS.txt`: `S2_PHASH` (the default now) is replaced by the ablation `S2_NOPHASH`.
  - `tests/t_ppairs.py` reads the results of the scripts it runs from stdout only: in a checkout without a built default engine the note
    of `check_eval` on stderr was taken for its result (two false failures).
  - `tests/t_ttr50.py`: search depth 22 → 24; with the new tables the rook mate of one of its positions (mate in 12) is found at depth 23
    instead of 21.
  - `candidates/FLAGS.txt`: `E34_PPAIRS` (the default now) is replaced by the ablation `X30_NOPPAIRS`. `README.md`, `CREDITS.md`: the pawn-pair
    values. `tuner/README.md`: the E34 tune (no `--k`: K is fitted on the start evaluation).

### Tuner

- **Feature extraction about 9 times faster** (2,441 against 272 positions per second on one Linux core; the gain is larger on Windows, where
  each file read costs more): `model.asm_defines` reads the integer `%define`s of `src/eval.asm` once and again only when the file changes.
  The scale-factor, special-endgame and `EV_ENDG3` constants (`sc_consts`, `eg2_consts`, `e3_consts`) were read from the file for every
  position, 18 reads of the whole source each. The features are the same (2,000 positions compared field by field, every `%define` the same).
- **`pp_report.py`** (new, a report): is there a signal for pawn-pawn pair values, which the piece-pair table leaves out? Two layouts:
  196 slots (own / enemy partner, file difference 0 / 1, rank of the pawn, rank difference −3 .. +3) and 942 slots (every pawn pair:
  file difference 0 / 1 / 2 / 3+, both ranks, the files folded), fitted on top of the current evaluation and compared on the validation games with the pawn-structure terms refitted alone (game bootstrap, for each source file apart);
  `--selftest` checks the vectorised features against the plain definition. `extract.py --pawns` stores the pawn bitboards and the
  source file of each position it needs; without the option the output is unchanged.
- **`EV_PAIRS` in the model:** the piece-pair table is a fixed offset per position like `EV_KS2` (`model.pair_offset`, now vectorised;
  `pair_offset_ref` is the plain-loop definition). `eval_sums`, `fen_features` (the stored scale factor), `extract.py` (`pmg` / `peg`),
  `tune.py` (`Data.off`, `--norm-scale`, K), `fit_scale.py` and `fit_init.py` (their caches now record the switches) see the same evaluation as
  the engine. `model.load_cfg` reads `src/p1_data.asm` too (the default of `EV_PAIRS` lives there). `micro_tests.py` and `selftest.py` run
  the extraction with the engine's switches (before, a `-DEV_PAIRS=1` engine was tested against a feature set without pairs); new test
  `M4`. Feature sets extracted with `EV_PAIRS` on before this change must be extracted again. `extract.py --cache-dir` (chunk cache, resumable
  extraction) and `pairs_report.py` (does the pair table predict the results?).

### Search

- **Quiescence: SEE limit and stand pat from the table** (`QS_SEEM` 36 and `QS_TTSP` 1, on by default; ablation `X28_noQS`; 0 with
  `DEV8SEARCH`). Two parts of search batch 5 written again for the current quiescence search. `QS_SEEM`: a capture whose SEE is at
  least −`QS_SEEM` is searched (before: at least 0; T90 in a `-DTUNE` build); the `QSSEE` mark of `score_moves` follows the limit.
  `QS_TTSP`: the score of the node's TT entry, when it is not decided, replaces the static eval as the stand-pat value if its bound
  allows it; delta pruning keeps the static eval.
  - SPRT [0, 4] at 10+0.1 against the build without both: +3.8 ± 6.5 Elo (3600 games, LLR +0.64).
  - Tactics at 1 s, two runs: 812 against 800 and 812 against 801 of 1146 (the hard sets 521 against 509 and 510; standard profile
    501 against 487 and 500 against 488); at 500 ms 770 against 746 (the hard sets 485 against 461).
  - With `-DQS_SEEM=0 -DQS_TTSP=0` the build is byte-identical to the one before. Same tree with `QSSEE` and `CAPIDX` off, with
    `PREPRUNE` 0, with `SEE_PQD` 0 and in a `-DTUNE` build (depth 10, 60 positions); `QSSEEVERIFY`, `INCHKVERIFY` and `PPVERIFY`
    silent; a mark left at the old limit is caught by both checks. `t_tbsearch.py` with the tables, `t_uci`, `t_robust`, `t_pv`,
    `t_memsafety`, `t_stress`, `t_smp` pass.
  - Positions 41–60, CPU time to depth: depth 13 −10.5 % (nodes −11.0 %, 9 runs), depth 14 +1.5 % (nodes −0.9 %, 5 runs). Pawn
    endings: no loss when the check is run both ways.
  - Golden references re-recorded: `tests/golden_depth8.json` 2,215,530 → 2,245,015 nodes, and the `noscmg`, `nostaged`, `ttfirst`
    and `noklines` variants. The variants of the Zeval 1.0 search, `nosing_nocont` and `evalfull0` are built with
    `-DQS_SEEM=0 -DQS_TTSP=0` and keep their files; the `DEV8SEARCH` and 0x88 references are unchanged.
  - `t_seereuse.py --selftest`: the text of its first broken mark follows the new comment.
- **`tests/prune_ab.py pawn`**: the docstring and docs section 1.5 say to run the check both ways, because the deep reference
  favours a build that searches like it.
- **docs/README.md**, section 1.4: batch 2 points to `B2_TTH`, `B2_BEST`, `B2_PRM`, which replaced it; batch 5 to `QS_SEEM` and
  `QS_TTSP`. Section 4: the search work left (the search constants that no SPSA run has tuned; the two SPRTs stopped before a decision).

- **SEE pruning of quiet moves** (`SEE_PQ` 2, on by default; ablation `X26_noSEEPQ`): a quiet move that does not give check is
  dropped when its SEE is below −`SEE_QA` · lmrDepth² (`SEE_QA` 10, option T89 of a `-DTUNE` build), lmrDepth being the depth it would
  be searched at after the late move reduction; no depth limit. Non-PV nodes, not in check, after the first legal move. `SEE_QNPM`
  (default 1): only when the side to move has a piece besides pawns and king. `SEE_PQD` (speed only): the SEE test is made only for a
  move that LMP and futility keep. `DEV8SEARCH` keeps the reference search without it.
  - SPRT [0, 4] at 10+0.1 against the build without it: +9.5 ± 11.0 Elo (1210 games, LLR +0.95).
  - Same tree with and without pre-make pruning, with and without `SEE_PQD`, and with T89 at its default in a `-DTUNE` build (depth
    10, 60 positions; the 0x88 build at depth 9); `t_ppverify` 614/614; with `-DSEE_PQ=0` the release build is byte-identical to
    Zeval 1.2.
  - CPU time to depth on positions 41–60 of the golden set, which were not used to choose `SEE_QA` (median of 9 runs): depth 13
    −6.2 % .. −11.0 % over three sessions, depth 14 −21.5 % (nodes −11.1 %, −26.4 %). `SEE_PQ 1` on the same positions: nodes −10.6 %,
    CPU time ±0, its SEE calls cost what it saves.
  - Pawn endings (150 of `tests/endgames.epd`, depth 14 against the default at depth 22): the same move in 131 (default 132); without
    `SEE_QNPM` 118. `t_endgames.py` (20 per class): the same results as before.
  - Tactics at 1 s, one run each: 799 of 1146 with and without it, mean depth 19.66 against 19.29; standard profile 487 against 490
    of 646, quiet solution moves 70.3 % against 72.1 %.
  - `X27_SEEPQ1` measures `SEE_PQ 1`, whose row had no recorded result.
  - Golden references re-recorded: `tests/golden_depth8.json` 2,303,077 → 2,215,530 nodes, and the `noscmg`, `nostaged`, `ttfirst`
    and `noklines` variants. The variants of the Zeval 1.0 search (`zeval10`, `sem2`, `nosing`) and `nosing_nocont`, `evalfull0` are
    built with `-DSEE_PQ=0` and keep their files; the `DEV8SEARCH` and 0x88 references are unchanged.
- **`tools/spsa.py`**: the list of options that do nothing in the default `-DTUNE` build no longer names T87 / T88 (`EV_KS2` is on).
- **`tests/prune_ab.py`** (new, a report): A / B measurements of a pruning change. `same`: the same tree at a fixed depth (every
  iteration's score, nodes and move); `ttd`: CPU time to depth over interleaved runs, median, quartiles and per-run ratio, positions
  41–60 of the golden set by default; `pawn`: the pawn endings of `tests/endgames.epd` against a reference build at a greater depth.
  `tools/ci_invariants.sh` (search part) checks with `same` that `SEE_PQD` 0 and `PREPRUNE` 0 give the default tree (depth 10).
  docs/README.md section 1.5: the rules for search measurements.
- **`tests/t_pv.py`**: the currmove check accepts move number 1 again within one depth (an aspiration fail searches the depth
  again without an info line); the faster search reached such a re-search inside its 3 s window.
- **`SEEKM` (off by default, candidate `S7_SEEKM`):** after a completed iteration with |score| ≥ `SEEKM_T` (default `EV_KNOWNWIN` / 2
  = 5000: a mate, a tablebase win or a won class value of the special evaluations) the next iteration of the same thread does no
  razoring and no reverse futility. In a won position their static cutoffs return a plain score where the search would find the mate,
  so a quiet mating move was often not seen (a mate in 2 was missed even at depth 12 when the root score came from winning the last
  enemy piece). Each
  thread keeps its own flag (`S_SEEKM`, a slot of `sevals` that exists only with the switch); every search starts with it cleared.
  - `tests/t_matedist.py`, 300 positions, quiet key moves, shortest mate announced: depth 6 84.8 % → 98.3 % (no mate 13.5 % → 0.6 %),
    game clock 1 s 94.9 % → 98.3 %; forcing key moves 100 % from depth 4. Won endgames: nodes +5.7 % and +11.1 % (two sets of 250,
    depth 14 and 12); a root below the threshold searches the same tree. `t_golden.py` identical; without the switch the binary is
    the same.
  - SPRT [0, 4] at 10+0.1 against the build without it: +0.3 ± 11.9 Elo (1000 games, +159 =683 −158, LLR −0.18, no decision).
    It was on by default for a short time together with `ROOT_INFO`; both on against both off: −16.8 ± 13.4 Elo (620 games,
    10+0.1, SPRT [−3, +1] stopped at LLR −1.32). Both are off again and wait for a retest one at a time at 10+0.1.
- **`tests/t_matedist.py`** (new, a report, not a gate): random endgames with a forced mate in 1 or 2 moves, the reference (shortest
  mate and its first moves) from an exhaustive python-chess search; under `go depth`, `go movetime` and a game clock it counts the
  searches that announce the shortest mate with a correct first move, a longer mate or none, split into quiet and forcing key moves.
  Exit code 1 for an unsound answer (a mate too short, a mate for the side being mated, or a wrong first move).
- **`EVPRE` and `PPKING` (speed only, on by default; `S8_NOEVPRE` turns both off):** the same tree with fewer makes. A profile of the search (callgrind, 4 positions,
  258,554 nodes) showed 340,000 `domove` calls, of which 146,600 (43 %) were made and unmade without a child search: 116,700 were illegal moves
  (62,700 in the search, 54,000 in quiescence; nearly all at nodes in check, where the list holds every pseudo-legal move and only a few are legal) and
  29,900 were late quiet moves that LMP, futility or the continuation-history test dropped after the make.
  - `EVPRE`: at a node in check (search and quiescence) `ev_ok` (`src/p2b_bb.asm`) is asked before the make. It answers from the bitboards whether the move
    leaves the own king attacked: the target square (the own king, or the destination of a king step) is looked up for sliders with the occupancy after the
    move, then for knights, pawns and (king step) the enemy king; a piece taken by the move is gone. En passant and castling are not decided and are made.
    An illegal move skips the make and the unmake, exactly the way `.illegal` / `.ill` continue.
  - `PPKING`: `pp_ok` also decides a quiet king step (not castling): legality with the same lookups at the destination, and the check test (a discovered
    check by a slider that the king uncovers) of the other pieces. A late king step that LMP or futility drops is then dropped before the make.
  - Both are off without `PREPRUNE` (and so with `BB` 0).
  - Same tree: 60 positions at depth 11 (`prune_ab.py same`, three builds) and 12: nodes, scores and best moves identical; 150 positions of the
    tactics suites at depth 10: every info line identical in four builds; golden identical with the combined multi-unit build; with both
    switches 0 the release `.exe` is byte-identical to the one before (sha256 c6203b3b9a939b41…).
  - Instructions (callgrind, 4 positions, depth 10 .. 13): 839.35 M → 818.75 M with `EVPRE` (−2.5 %), 830.11 M with `PPKING` (−1.1 %), 809.44 M with both
    (−3.6 %); the made-and-unmade moves 146,600 → 12,700. A second set (5 positions, one in check, depth 11): 1.2916 G → 1.2218 G (−5.4 %).
  - Tactics suite (`tactics.sh ab`, all 7 suites, 1146 positions at 1000 ms): 774 against 771 solved (4 positions only with them, 1 only
    without, p = 0.38); mean nps 1.80 M against 1.72 M (+4.7 %), mean depth 18.7 against 18.6.
  - SPRT [−3, +1] at 10+0.1, both on against both off: H1 accepted; at 2830 games +7.1 ± 6.6 Elo (+462 =1964 −404, LLR +2.88). The
    tree is the same, so the gain is the speed.
  - `tests/t_evpre.py` (new): the test build `-DEVPRE=1 -DEVPREVERIFY` makes every move of a node in check anyway and compares (exit code 25: `ev_ok` says legal
    and the make illegal, or the other way round), 325 positions, 115 of them in check; the same node count and best move as `EVPRE=0`; `--selftest` breaks
    `ev_ok` seven ways and every one is caught. `tests/t_ppverify.py` self-tests the build with the king steps, five more broken variants (twelve, all caught).
    `tools/ci_invariants.sh` (part search) runs both and the same-tree check of the two switches.

- **`PPFAST` (speed only, on by default; `S9_NOPPFAST` turns it off):** `pp_ok` is called for 320,000 moves of the profile (258,554 nodes) and 95 % of them answer "legal,
  no check" (the move is then dropped before the make). It did two slider lookups for the legality of the own king and two for the check test every time. A piece that is
  on none of the lines of the own king cannot be pinned, and one that is on none of the lines of the enemy king (and, for a slider, cannot reach one of them from the
  destination) cannot give a check by itself or by uncovering a slider, so those lookups are skipped; the mask of the relevance bits of the lookup record is exactly
  the line without its end squares (nothing stands behind an end square), and a 64-entry table `qline` (the lines of a square on the empty board, built in `init_bb`)
  serves the direct check. Off without `PREPRUNE`.
  - Same tree: `tests/t_ppverify.py` against make / unmake on 514 positions (random 500 and the fixed ones): 0 failures; `--selftest` builds four broken filters and
    a broken `qline` (the 12 older variants are built with `-DPPFAST=0`) and catches all of them; nodes and best moves identical on 60 positions at depth 12 (6,948,451 nodes).
  - Instructions (callgrind, same 4 positions): 809.15 M → 801.77 M (−0.9 %); `pp_ok` 110 → 87 instructions per call.

- **`LMPSKIP` (on by default; `S10_NOLMPSKIP` turns it off; it changes the tree):** of the late quiet moves that the
  pruning drops before the make, 90 % are dropped because the late move count of LMP is reached; each cost a pick (a scan of the rest of
  the list), a trip round the move loop and a `pp_ok`. The count depends only on the depth and "improving", and the move count only
  grows, so once it is reached every later quiet move that `pp_ok` answers "illegal" or "legal, no check" is dropped.
  - The first time per node (the full list: stage 4, or a node without stages) the rest of the list is gone through once: such a move
    leaves the list now (legal: counted in `MCNT`; illegal: not counted); a move that is not quiet, gives check, is not decided
    (castling) or is the excluded move of an exclusion search keeps its place in the order. The same moves are dropped as before; the
    moves searched after that point see the whole count at once (more reduction), and equal scores may change their order.
  - Test builds: `LMPSKIPVERIFY` (the pass only predicts; when the node ends without a cutoff the moves the pruning dropped one by one
    must be the predicted ones, exit 26), `MCNTVERIFY` (with or without `LMPSKIP`: move count + legal moves skipped without counting =
    the legal moves of the list, illegal skipped = the rest, exit 27), and `STAGEVERIFY` now counts a dropped move as picked.
    `tests/t_lmpskip.py` (new) runs the three on the fixed, random and golden positions (0 failures; on 3 positions at depth 11 the
    prediction was compared at 10,483 nodes and the count at 14,765) and its `--selftest` breaks the pass ten ways, all caught.
    `tools/ci_invariants.sh` runs it and a smoke test under a clock.
  - Off (`-DLMPSKIP=0 -DPPFAST=0`): the binary of the earlier default (sha256 a7b0dac67c7bfa55…). On: 109 build combinations (every candidate of `FLAGS.txt`, every test
    build, `TUNE`, `SYZYGY`, `BB` 0) assemble as without it, and it turns itself off where it must (`STAGED` 0, `SEE_PQD` 0, `PREPRUNE`
    0, `PPVERIFY`, `ORDSTAT`).
  - On by default: golden references recorded again (`golden_depth8` 9 of 60 positions changed, 2,048,365 nodes; `nopairs` 13,
    `noscmg` 8; the same best moves; the others build without stages, where it is off). The same-tree checks of `SEE_PQD`,
    `PREPRUNE`, `EVPRE` / `PPKING` and `PPFAST` in `tools/ci_invariants.sh` run with `-DLMPSKIP=0` (and `EVPRE`, `PPFAST` also
    with it); `t_ppverify` builds its twelve older variants and `ci_invariants` one build with `-DPPFAST=0`; the count check of
    `t_lmpskip` part 3 runs with `-DLMPSKIP=0`. The kept-table check of `t_ttr50` asked that where the verdict differs from a fresh
    engine's the kept table found the mate; with `LMPSKIP` one mate at the fifty-move limit (KQK, counter 85) is found by the fresh
    search instead, so it now checks the rule itself: every mate either search reports fits the limit, and the split is printed.
  - Self-play, SPRT [−3, +1] at 10+0.1: with `EVPRE` and `PPKING` against the default before them (all three off), H1 accepted (at
    2026 games +11.7 ± 8.1 Elo, LLR +2.95); `EVPRE` and `PPKING` alone had given +7.1 ± 6.6.
  - Instructions per node −2.9 % and −3.6 % (two sets of 8 positions, depth 11). 60 positions at depth 10 / 11 / 12: median node ratio
    1.000 (sum +0.4 % / +0.4 % / +4.6 %, driven by three positions), the same best move in 60 / 58 / 58. Tactics suite, 1146
    positions at 1000 ms: 774 solved against 778 without it (24 / 20 positions solved by only one of the two, p = 0.65), mean nps 1.81 M
    against 1.80 M on the 2-core test machine: the lower instruction count shows little in the time.
    `t_matedist` and `t_endgames`: no change.

- **`EV_CORR` on by default (`CORR_RS` 3):** self-play SPRT [0, 4] at 10+0.1 against the default without it: H1 accepted at 2034
  games (+14.4 ± 8.0 Elo, LLR +2.98); two replications (another run on the same machine and one on a Haswell machine) pointed the
  same way while they ran (+17.9 ± 11.2 at 1010 games, +12.2 ± 14.9 at 570). The default build is byte for byte the tested candidate
  (Windows sha256 fef18a30…); `-DEV_CORR=0` gives the earlier default (11074e40…). Candidates `E17_NOCORR` (off) and `E17_CORR5`
  (`CORR_RS` 5) replace `E17_CORR` / `E17_CORR3`.
  - Golden references recorded again with their own flags: the 12 bitboard ones change (golden_depth8: 56 of 60 positions, 7 best
    moves, 2,074,239 nodes); the two 0x88 ones do not (`EV_CORR` needs the bitboards).
- **`EV_CORR`, two faults fixed (while it was still off; the entry above made it the default):** the pawn correction history, so
  that a retest measures the idea.
  - Index: the black pawn bitboard was rotated by 32 bits and combined with the white one, so a white and a black pawn four ranks apart on
    a file (e2 and e6, c3 and c7 ...) cancelled and different structures shared an entry (3.9 % of 14,311 structures from test positions
    and random play shared a 64-bit key). Black's bitboard is now multiplied by its own odd constant first: no shared key in the same set,
    and the 14-bit index is shared at the rate of a random hash (58.1 % against 58.3 % expected).
  - Scale: entries were in 1/8 cp and the update was (best − eval) · min(depth, 8), so one update at depth 8 learnt the whole error of that
    node for every position with the same pawns, up to 128 cp. Entries are now in 1/256 cp; the update is scaled by 2^(5 − `CORR_RS`)
    (`CORR_RS` 5, default: 1/32 of the error at depth 8; 0: the earlier rate) and the bound is `CORR_CAP` cp (16; at most 127). The
    correction is rounded to cp instead of truncated towards minus infinity.
  - `EV_CORR` is off with `BB` 0 (the index needs the pawn bitboards; such a build failed to assemble before).
  - Default build unchanged (same binary). With it on: 32 thread units search exactly like unit 0 (UNITTEST build, 20 positions at
    depth 9 in one game and with `ucinewgame` before each; `ucinewgame` clears the table of every unit); `t_smp`, `t_smp_audit`, `t_stress`
    and the switch smoke test (depth and clock) pass. Nodes at depth 10 on the 60 golden positions against off: +2.0 % (`CORR_RS` 5),
    +13.8 % (3), +9.0 % for the earlier form.

### UCI output

- **`ROOT_INFO` (off by default, candidate `M2_ROOTINFO`):** a root with a single move (one legal move, or one left by
  `go searchmoves` or the tablebase ranking) is searched instead of getting `bestmove` at once without an info line, so a GUI
  shows a real score and depth instead of its placeholder (for example `1`, depth 0): under a clock for at most `ROOT1_MS`
  (500) ms, with `go movetime` or a plain `go` for its whole time (time a later move could not use). A root without a legal move prints `info depth 0 score mate 0` (checkmate) or `info depth 0 score cp 0`
  (stalemate) before `bestmove 0000`. The bestmove and the search of every other root are unchanged; `go depth`, `go nodes`
  and `go infinite` search a single move as before. Default build unchanged (same binary).
  - Self-play at 60+0: neutral (a non-regression SPRT [−3, +1] stopped without a decision). It was on by default for a short time
    together with `SEEKM`; both on against both off at 10+0.1: −16.8 ± 13.4 Elo (620 games, SPRT [−3, +1] stopped at LLR −1.32).
    Off again: to be retested alone at 10+0.1, with a review of the time a single-move root takes under a short clock.
- **`tests/t_rootinfo.py`** (in `tools/ci_invariants.sh`, part search) checks both builds: the cap under a clock, the whole time of
  `go movetime`, `ROOT1_MS` 200, the depth-0 lines, and an unchanged golden search. `t_uci.py` accepts the single allowed `searchmoves`
  move searched for up to 0.5 s when the build prints info lines for it.

### Continuous integration and release

- **CI** (`.github/workflows/ci.yml`): the first job also runs `t_pv.py`, `t_memsafety.py`, `t_stress.py`, `t_ttage.py`,
  `t_hugepage.py`, `t_tmclock.py`, `t_mirror.py`, `t_div.py`, `tuner/check_eval.py` and `sprt.py --selftest`. New jobs: `invariants`
  (`tools/ci_invariants.sh`: every check that builds its own instrumented engine, among them all golden references), `test-builds`
  and `windows` (the Linux-built `zeval.exe` and test builds on a Windows runner: `verify.bat`, `verify_units.bat`,
  `verify_smp.bat`, `t_uci.py`, `t_memsafety.py`, `t_stress.py`). A full run (release, weekly, or manual) adds the long variants,
  the tuner self-test and the tablebase checks with real Syzygy files on Linux (`tools/ci_tables.sh`, also with `-DTBVERIFY`) and on
  Windows.
- **Release** (`.github/workflows/release.yml`): the tag must be on `main`; the full CI runs first; the packaged engines are
  checked on Linux (checksums, `uci`, a search) and on Windows (checksums, every candidate and test build starts, `verify.bat`,
  `verify_units.bat` and `verify_smp.bat` with the test kit); the release is published only when every job passed. A manual run
  rehearses all of it without publishing.
- **Actions on Node 24:** `checkout@v6`, `setup-python@v6`, `cache@v5`, `upload-artifact@v6`, `download-artifact@v7` (the runners no
  longer have Node 20; the v4 / v5 versions only ran because the runner forced them onto Node 24).
- **Parallel builds:** `build/build.sh` assembles the thread units in parallel (`BUILD_JOBS`, default the number of processors;
  the files are the same): a release build takes about half the time on two cores. The `invariants` job runs as parallel parts
  (`ci_invariants.sh --part`).
- **New tools:** `tools/ci_invariants.sh`, `tools/ci_tables.sh`, `tools/get_syzygy.sh` with the checksum list
  `tests/syzygy345.sha256`. `tools/build_candidates.sh` builds in parallel, each candidate in its own copy of the sources (`JOBS`,
  default the number of processors); the files are the same as those of a build in the checkout.
- **Unit test builds on Windows** (`-DUNITTEST`, `verify_units.bat`): the threads of the concurrency and TT race tests waited for their
  start signal in a plain spin loop. With more units than processors (32 units on the 4 of a CI runner) a spinning thread kept its
  whole time slice, and the threads still being started got the processor only every few seconds; the 32-unit runs took many
  minutes. They now call `SwitchToThread` in those loops. Only the Windows test builds change: the release files, the Linux test
  builds and `zeval_smptest.exe` are the same as before.
- **`tests/t_smp.py`:** the movetime check and the stop latency use at most one thread per logical processor (8 on a larger machine,
  as before); on a 4-processor CI runner 8 threads measured the operating system's scheduling, not the engine (362 ms for a 200 ms
  movetime, 203 ms for a stop).
- **`tests/_eng.py`:** the default engine is looked up only when a script asks for it (`from _eng import ENGINE`). `match.py` and
  `tools/spsa.py` take their engines as arguments; on Windows every worker process printed "no engine found" when the checkout had no
  `zeval.exe`.
- **`tests/t_ks2.py`:** an engine that is not a `-DKS2VERIFY` build now stops it at once with exit code 2; before, it waited forever.

### Test and match tools

- **Thread units of the test builds print their own moves right:** in the single-thread test builds (`-DUNITTEST`) a unit k ≥ 1
  printed the moves of its pv through `ob_move`, which decides the promotion letter from unit 0's board, so a piece moving to the
  last rank from a square where unit 0's root position has a pawn got a letter (`h5h1n` for a rook move `h5h1`). Such a unit now
  passes the piece from its own position (`ob_move_pc`, only in builds without Lazy SMP; the release build is unchanged, the
  helpers of Lazy SMP print nothing). `tests/t_units.py` compared only the first pv move; it now also compares the whole info lines
  of units 1, N/2 and N−1 with those of unit 0 (20 positions at depth 9), and a self-test build `-DUNITPVBREAK` (the old printing)
  must fail it. The old code failed the new check (unit 1, position 11).
- **`tests/match.py`:** a move that ends the game by the rules (mate, stalemate, insufficient material, repetition, fifty moves) is
  scored by the rules before any adjudication. Before, the sixth ply of a ±700 run was adjudicated as a win even when that ply was a
  stalemate or left insufficient material, and the ply cap scored a mate on its last ply as a draw. The cap is now 400 plies, as
  documented (it was 401). `tools/spsa.py` and `tuner/gen_data.py` play their games through it.
- **Default engine note:** `t_eval.py`, `t_mirror.py`, `t_stress.py`, `t_syzygy.py`, `t_tbroot.py`, `t_tbsearch.py`, `t_tbspeed.py`,
  `t_ttage.py`, `t_vs_stockfish.py`, `tuner/check_eval.py`, `tuner/selftest.py` and `tuner/micro_tests.py` read `_eng.ENGINE` only
  when no engine is given, so a run with an explicit engine prints no "no engine found" note in a checkout without a built default
  engine (the cause of the false `t_ppairs.py` failure).
- `t_pv.py`, `t_smp.py`, `t_timecontrol.py` and `t_uci.py` stop with one `ERROR` line and exit code 2 when the engine is missing
  (before: a traceback); `smp_scale.py` without arguments prints its usage.
- `tactics/tools/run_suite.py`: a solved position whose last PV head was wrong got a time to solution of 0 ms; it now gets the
  time of the final move.
- `tools/lint_scripts.sh` also checks `build/build.sh`, `tactics.sh` and `tools/build_testbuilds.bat`.
- `tests/cand_matrix.py` reuses a finished match only when its record (`<name>_<seed>.meta`: the hashes of the candidate and the base,
  `--tc`, `--games`) matches the current run. Before, a rebuilt candidate or base kept the results of the old binary under its new hash.
- `tests/t_epd_play.py`: an illegal move counted as a held draw; illegal moves and engine failures are now failures in both kinds of
  position, and an engine that dies no longer stops the whole run. The usage text described a win condition the script never used.
- `tests/t_endgames.py`: the won classes (KQK, KRK, KBNK) no longer draw positions where the bare king takes a piece at once (a draw that
  counted against the engine); an engine that dies counts as a failure instead of stopping the run.

### Tuner fixes

- `apply_params.py` refreshes its backup `tuner/eval.asm.orig` when the source changed since its last in-place patch (it keeps the
  SHA-256 of the file it wrote in `tuner/eval.asm.orig.written`). Before, the first backup was kept for good, and `--revert`
  after a later tune could restore an outdated source.
- `fit_init.py`, `fit_scale.py`, `fit_special.py` and `eg_report.py` take `model.K_TUNE` (2.876, the K of the E34 tables) as their
  default `--k`, instead of 3.1544, the K of the tables before E33. `pairs_report.py` prints it for comparison.
- `extract.py` stops with a message when the input gives no position (before: an `IndexError`); its usage text says that
  `--min-pieces` also filters EPD input.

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
