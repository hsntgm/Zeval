# Changelog

Changes to the engine, the tests, the tuner and the tools. Documentation-only changes are not listed.

## Unreleased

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

- **Syzygy tablebases, part 1** (`SYZYGY`, off by default; in development): the build switch, the UCI options `SyzygyPath`,
  `SyzygyProbeDepth`, `Syzygy50MoveRule` and `SyzygyProbeLimit`, and the table files of 3 to 5 men: found in the directories of
  `SyzygyPath`, checked (size, magic number) and mapped read-only when the option is set (new source part `src/p8_tb.asm`, added to
  every build and test script that joins the parts). The Windows layer gains open, close, fstat, file mapping and madvise on top of
  kernel32. Console command `tbinfo`; new test `tests/t_syzygy.py`. The default build is unchanged; with no path set the search is
  unchanged too.
- **Syzygy tablebases, part 2:** the decoder of the WDL tables without pawns: the decoder data are read from the file header when
  the file is mapped (checked against the file size; a damaged table is reported and gives no value), the index of a position, the
  Huffman blocks and the symbol pairs. Console command `tbraw`. `tests/t_syzygy.py --raw` compares it with python-chess (1.68 million
  positions, no difference); `--fuzz` reads damaged files (2,000 files, no crash).
- **Syzygy tablebases, part 3:** the WDL tables with pawns (a table per file of the leading pawn, the leading pawns and the second
  pawn group coded on their own). All 145 classes of 3 to 5 men are decoded: `tbraw` equals python-chess on 2.9 million positions;
  `--fuzz` now damages pawn tables too.
- **Syzygy tablebases, part 4:** the DTZ decoder: one side to move per table, the value maps (8 or 16 bits), distances stored in
  moves or plies. Console command `tbrawz <wdl>`; `tests/t_syzygy.py --dtz` compares it with python-chess (1.16 million probes, no
  difference), `--fuzz` damages DTZ files too. The reference states that `SYZYGY` needs `BB` 1 and that the files stay mapped
  until `SyzygyPath` changes.
- **Syzygy tablebases, part 5:** the probes of a position, in every thread unit (the decoder is shared): WDL with the captures and
  en passant resolved first (a winning capture decides; with only captures legal the table is not read), DTZ with the moves that
  reset the fifty-move counter and a one-ply search where the table holds the other side to move. Console commands `tbprobe`
  and `tbdtz`; `tests/t_syzygy.py --probe` compares them with python-chess's `probe_wdl` / `probe_dtz` (1.0 million positions
  and the special cases: no difference). The search does not probe yet.
- **Syzygy tablebases, part 6:** the decided bound. The tablebase build will score a tablebase win just below the mates
  (`MATEB` − 1 − ply), so the transposition table (scores stored relative to the node), the null move, ProbCut, razoring, reverse
  futility, the pruning guards and the vote of the thread units now treat every \|score\| ≥ `MATEB` − `MAXPLY` − 1 as decided when
  a table can be probed; the null move is not tried against a decided beta. Without a table the bound stays `MATEB`, so the search
  is the same. The default build is byte-identical. New tests: `tests/t_syzygy_off.py` (the switch changes nothing else: 54 flag
  sets byte-identical, golden references identical with the switch on, with and without tables), `tests/t_evbound.py` with the test
  build `EVBOUND` (no evaluation of 28 evaluation flag sets reaches the band; the largest is 19018) and the lint
  `tools/check_decb.py`.
- **Syzygy tablebases, part 7:** the probe in the search. A position of at most `SyzygyProbeLimit` men (and not more than the
  largest tables found) right after a capture or a pawn move, without castling rights, not at the root and not in an exclusion
  search is probed before the internal iterative reduction; with as many men as the limit only from depth `SyzygyProbeDepth` on
  (at every depth when the limit is above the tables found). A win scores 29799 − ply, a loss the negative, a draw 0; with
  `Syzygy50MoveRule` a cursed win +2 and a blessed loss −2. Exact scores, wins at or above beta and losses at or below alpha are
  stored (depth + 6) and returned; at a PV node a win below beta raises alpha, a loss above alpha caps the result. The main thread
  looks at the clock after every probe; `info ... tbhits` counts the hits of all threads; `tbinfo` prints the probe limits. Without
  tables and with `SyzygyProbeLimit` 0 the search is the same; the default build is byte-identical. New test
  `tests/t_tbsearch.py` (python-chess: no false win or loss score, every winning capture into the tables found, cursed wins drawn
  under the fifty-move rule).
- **Syzygy tablebases, part 8:** the root. A root of at most `SyzygyProbeLimit` men (and not more than the largest tables found)
  without castling rights has its legal moves ranked by DTZ (by WDL when a DTZ table is missing): sure wins rank equal, a win that
  the fifty-move rule or a repetition nears ranks by its distance, a loss that the rule may still save ranks above a sure loss.
  Only the moves of the best rank are searched, by every thread; the score printed while no mate is found is the rank's (29799 for
  a win, 1 .. 49 for a win the rule nears, 0, and the negatives); after a ranking by DTZ the search probes nothing. Without tables
  and with `SyzygyProbeLimit` 0 the search is the same; the default build is byte-identical. New test `tests/t_tbroot.py` (the
  ranking against python-chess's DTZ, and games from won positions that all end in a mate).
- **Syzygy tablebases, part 9:** speed and the candidate. A probe no longer makes every legal move to find out whether one does
  not reset the fifty-move counter: one such move is enough (moves per probe 12 → 2.4, same results). The main thread looks at
  the clock only after a slow probe (100,000 rdtsc cycles or more: a page read from the disk), not after every probe (about 450
  cycles each). New test build `TBPROF` (console command `tbprof`) and report `tests/t_tbspeed.py`: positions of 6 and 7 men
  reach a fixed depth in 0.3 to 0.8 of the time without probes. Candidate `A7_SYZYGY`; `sprt_candidate.bat` passes the
  environment variable `SPRT_EXTRA` to `tests/match.py` (e.g. `--optA SyzygyPath=C:\syzygy`). `tests/t_tbsearch.py`: a 1 MB hash
  and `go movetime`; `tests/t_tbroot.py`: tables of 4 men only. `tests/t_syzygy_off.py` leaves the tablebase build itself out of
  the flag sets. The default build is byte-identical.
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
