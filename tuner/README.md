# Evaluation tuner

Python scripts that tune the static evaluation in `src/eval.asm` on labelled positions (Texel tuning: logistic regression of game results on
the evaluation). They write tables of integers; a match decides whether a set of tables is better.

```
games, positions -> extract.py -> d.npz -> tune.py -> params.json -> apply_params.py -> src/eval.asm -> build -> check_eval.py -> match
```

- [Setup](#setup)
- [Autotune](#autotune): all of it with one command
- [Tuning the tables](#tuning-the-tables): [data](#1-data), [extract](#2-extract), [tune](#3-tune), [apply](#4-apply-and-build),
  [match](#5-match), [new default](#6-new-default)
- [What tunes what](#what-tunes-what)
- [Constants](#constants)
- [Piece-pair and king-zone tables](#piece-pair-and-king-zone-tables)
- [Switches and old feature sets](#switches-and-old-feature-sets)
- [Adding an evaluation term](#adding-an-evaluation-term)
- [Reports](#reports)
- [Troubleshooting](#troubleshooting)
- [Files](#files)

## Setup

- Python 3.8 or newer: `pip install numpy scipy chess`. A build of the engine: `sh build/build.sh` (Windows: `build\build.bat`).
- Run everything from the root of the checkout. An engine is given with its path: `dist/zeval`, `./zeval_tuned`. Windows: `python`, backslashes, `.exe`.
- A feature set needs about 300 MB on disk per million positions. `tune.py` and `fit_ks2.py` read it in blocks: 5.2 million positions took 1.5 GB of RAM
  in `tune.py`. `extract.py` needs about 0.7 GB per million. Do not write a set again while it is in use.
- `--help` lists the options of a script. Output goes to `tuner/data/`, which git ignores (only `tables_*.epd.gz` are in the repository).

Check the tools on a new checkout and after every change of the evaluation or the scripts:

```sh
python3 tuner/check_eval.py           # must say "0 mismatches": the model in Python equals the engine
python3 tuner/micro_tests.py          # "55 of 55 passed", 4 minutes
python3 tuner/selftest.py --build     # "SELFTEST PASSED", 2 minutes; --build needs Linux, nasm and ld
```

With a mismatch in `check_eval.py` nothing the tuner produces is valid.

## Autotune

`autotune.py` does the steps of the next section by itself, on Linux and Windows. Put the data into `tuner/data/in/`, or name it:

```sh
python3 tuner/autotune.py                          # everything in tuner/data/in/
python3 tuner/autotune.py set.zip games.pgn own/   # or these files and folders
python3 tuner/autotune.py --plan-only              # only read and measure the data, print the plan
python3 tuner/autotune.py --add-selfplay 20000     # also games of the present engine, at 2+0.02 or with --selfplay-nodes 25000
python3 tuner/autotune.py status
```

- Needs `nasm` and LLVM besides the Python packages (`sudo apt install nasm lld llvm`; `winget install NASM.NASM LLVM.LLVM`). Both engines are built on either system.
- Data: positions with a result (every form below, also with `pgn=`, and `plain` text), PGN, games of `match.py`; plain or in gz, bz2, xz, zst, zip, tar, 7z.
  The format comes from the content. A file that is not clear is not used, with the reason; every file is listed in the report.
- Whose view the labels are is measured on positions with Black to move. If that is not clear the run stops and asks for `--label-pov`.
- Labels of an evaluation are at most 40 % of a set and never alone (`--allow-soft`); with them the tempo is not tuned.
- Quiet means: hardly any position in check or inside an exchange, and a tempo that fits the results no more than 15 cp above the present one. A
  set can pass a quiescence search and still be full of threats: the side to move has something to win or to save, and that goes into the tempo (one
  such set gave 46 instead of 17, and 20 after `resolve.py`).
- Positions that are not quiet, and games, go through `resolve.py`: depth and number follow from the measured speed and `--search-hours` (8).
- A game that repeats another one is used once. 10 % of the games are the test set. No tune, prior or K sees them.
- `--phase-balance F` balances the phases of the training set only.
- Candidates: the best prior, a half and a quarter of the way to it, the largest prior that is no worse, the second best. With a million positions
  of 100,000 games also the `KS2_*` constants, with `--syzygy DIR` the `SC_*` constants, each as a candidate of its own.
- A candidate that is worse on the test set is dropped. The others play 2000 games at 15,000 nodes, the best two 4000 more, then an SPRT [0, 4] at 10+0.1, two
  SPRTs at most.

The same command goes on where it stopped, after Ctrl+C, `--max-hours H`, a crash or a restart. Other data, options or source start a new run; `--fresh` too.
A run is a folder `tuner/data/runs/ID/` with its own copy of the source: the checkout stays as it is and can be edited meanwhile. In `out/`:

| File | |
|---|---|
| `report.md` | verdict, Elo, all candidates, what the data was, notes |
| `zeval_ID_VERDICT`, `.exe` | the best candidate for Linux and Windows |
| `eval.patch`, `params.json` | its `src/eval.asm`, its tables |

`ACCEPTED`: the SPRT passed. `REJECTED`: it lost, which is the usual end of a tune. `INCONCLUSIVE`: no decision yet. `UNVERIFIED`: no SPRT (`--profile quick`: only the
first games; `build`: no games). `autotune.py promote ID` (Linux) writes the patch of an accepted run with the golden references recorded again.

`at_tests.py` tests the parts (2 minutes), with `--smoke` a whole small run, with `--full` also one that is killed again and again.

## Tuning the tables

### 1. Data

Three sources; `extract.py` can mix them. Do not test a tuned engine on the seeds or openings of its data.

**A. Self-play games**, about 80 quiet positions each:

```sh
python3 tuner/gen_data.py --engine dist/zeval --rounds 10 --games 2000 --movetime 50 --workers 8 --seed0 401
```

One file `tuner/data/sp_<seed>.jsonl` per round; `--workers` = physical cores. After Ctrl-C go on with a higher `--seed0`. Games are adjudicated
by the engine's own score; `--no-draw-adj` or `--no-adj` avoids labels that come from it.

With a fixed number of nodes per move the data does not depend on the speed or the load of the machine:

```sh
python3 tuner/gen_data.py --engine dist/zeval --nodes 25000 --no-draw-adj --rounds 10 --games 2000 --workers 8 --seed0 40001
```

The same start position then gives the same game again. So `--nodes` plays every opening once instead of with both colours, takes only random openings (a
book repeats them from round to round) and refuses a round whose file exists: go on with a higher `--seed0`. A game takes about 8 KB.

**B. Positions from the engine's own search.** Some positions of each game are searched, the PV is played out, and its quiet end gets the game
result as label:

```sh
python3 tuner/gen_data.py --engine dist/zeval --tc 2+0.02 --book auto --no-draw-adj --rounds 50 --games 2000 --workers 8 --seed0 20001 --out tuner/data/own
python3 tuner/resolve.py --engine dist/zeval tuner/data/own --out tuner/data/own.epd --depth 12 --per-game 10 --workers 8
```

The label belongs to the searched position, and the score of the search is the static evaluation at the end of the PV. So this end stands for the
position in the tune, as long as its evaluation and the score agree:

- The PV stops where the quiescence search of the engine begins. `resolve.py` plays captures, queen promotions and evasions on from there with the static
  evaluation of the engine, and keeps the one of the two ends whose evaluation is nearer to the score.
- `--max-gap` (0.1): an end whose expected result (0 to 1, with `K_TUNE`) is farther from that of the score is left out. The line `done:` counts them.
- The search must be that of the engine to be tuned. The PV of a stronger engine ends where this engine would not go: on 11,149 positions the loss at the end
  of such a PV was 4 to 9 % higher, and 13 to 24 % of the ends were farther than 0.1 from the engine's own score (own PV: 2 to 4 %).
- With `--epd` it takes labelled positions that are not quiet: one search per line, the label stays.

Started again with the same arguments it goes on where it stopped; `--workers` may change. The engine must be built from this source, because `extract.py`
takes the evaluation from `src/eval.asm`. An output of another version of the rules is not continued.

**C. Position files**, plain or `.gz`, one position per line. The label is White's expected score; `--stm-wdl` if it is that of the side to move.

```
FEN [0.62] game=NAME       any number from 0 to 1; game= keeps the positions of one game together (optional)
FEN c9 "1-0";              also "0-1" and "1/2-1/2"
FEN | 35 | 1.0             score and result: the last field counts
FEN c1 0.23; c2 1.0;       also c9, c0, result=, wdl=, pgn=
```

A number in another field (`ce`, `sf11=`, `c1`) is a score, not a label. `pgn=` files usually have the result of the side to move: `--stm-wdl`.

The positions must be quiet. If they are not: `resolve.py --epd` (above), or without a search `--qsearch --filter-in-check`.

### 2. Extract

```sh
python3 tuner/extract.py tuner/data/d.npz tuner/data/sp_*.jsonl tuner/data/own.epd --per-game 25
```

- Left out: fewer than `--min-pieces` (6) pieces, special endgames, and in games the positions in check or where a capture or a check was played.
- A position that occurs more than once is kept once, with the mean of its labels.
- Files with different settings: `--sources LIST.csv`, lines `path,stm_wdl(0/1),limit`.
- The line `stats` counts what was dropped: `bad` = no label, `bad_fen` = a broken position (Chess960 castling letters too). Above 1 % of a file it is a
  `WARNING`, with an example line for each reason.
- `N of M games repeat another game`: the same start and moves, as in both games of a pair of `tests/match.py --nodes`. Such games add nothing.
- Without `game=` every line of a position file counts as its own game, and positions of one game can end up in training and validation.

**Phase balance.** Most quiet positions of games are openings and endgames. `--phase-balance F` (off by default) keeps the share F of the positions, chosen so
that the phases come close to a fixed distribution with its top at phase 16:

```sh
python3 tuner/extract.py tuner/data/b.npz tuner/data/sp_*.jsonl --phase-balance 0.25 --per-game 10
```

- It draws first and applies `--per-game` to what is left, over all files together. The other way round few positions remain. The features of a dropped
  position are not computed. With `--qsearch` or `--keep-noisy` the phase is that before the exchange.
- The table at the end shows the shares before and after, and the target. A smaller F comes closer to it. 600 self-play games, middle phases 8 to 19: 32 % before,
  64 % with 0.25.
- It has no game result yet. Compare it with a set of the same games and the same size without it: `--per-game` sets the size. The losses of two such sets
  are not comparable.
- `--norm-scale asm` keeps the mean |eval| of the balanced positions, not that of a game. Compare both builds on positions that are not balanced:
  `engine_report.py --engines dist/zeval ./zeval_tuned --data tuner/data/tables_test.epd.gz` prints their mean |eval|.

### 3. Tune

First bishop pair and tempo, to see whether the data is sound:

```sh
python3 tuner/tune.py tuner/data/d.npz --out tuner/data/p1.json --free bp,tempo --optimizer newton --bootstrap 50
```

`sanity: correlation` should be +0.4 to +0.8, higher for a set with many decided positions. If it is negative, the labels belong to the side to move. A change
below 2 sd is noise. A tempo that grows by more than 15 cp means that the positions are not quiet: `resolve.py --epd` first.

Then all tables:

```sh
python3 tuner/tune.py tuner/data/d.npz --out tuner/data/p.json --optimizer newton --prior-sweep 100,300,1000 --norm-scale asm
```

| Option | Meaning |
|---|---|
| `--optimizer newton` | the minimum in 5 to 10 passes over the data; needs a prior. `adam` (the default) and `lbfgs` stop early on the validation loss and take many times longer |
| `--prior-sweep` | strength of the pull towards the present values, in observations. The best one on the validation games goes to `p.json`, each one to `p_prior<P>.json`. The `suggestion` line names the largest one that is not worse. With less than 100,000 positions: 2000 and more |
| `--norm-scale asm` | keeps the mean \|eval\| of the present tables. The margins of the search are tuned for this scale |
| `--free` | what moves (default `all`): `pst`, `p` `n` `b` `r` `q` `k`, `bp`, `tempo`, `full` (every term), a group or a term of `model.py` (`TERM_GROUPS`, `TERMS`), comma separated. Terms that the build does not use stay as they are |
| `--val` | share of the games for validation (0.05); 0.1 to 0.2 for a few thousand games |
| `--lam 0.3` | blends the search score into the label; source A only |

K is fitted on the present evaluation; do not give `--k`. Lines to read in the output:

| Line | Meaning |
|---|---|
| `tuned, rounded (ENGINE)` | the loss of the integers the engine gets; the validation column must be below `start` |
| `validation loss change of the ROUNDED tables` | with a 95 % interval over the games; with 0 inside it the change is noise |
| `mean\|eval\| of the rounded ENGINE tables` | should be on target |
| `largest changes` | a jump of a common value (a pawn square +60) means the prior is too small |

### 4. Apply and build

```sh
python3 tuner/apply_params.py tuner/data/p.json && sh build/build.sh && cp dist/zeval zeval_tuned
python3 tuner/check_eval.py --engine ./zeval_tuned
python3 tests/t_eval.py --engine ./zeval_tuned
python3 tuner/apply_params.py --revert && sh build/build.sh        # dist/zeval = the present tables again
```

`apply_params.py` refuses tables with a higher validation loss, a mean |eval| outside 0.5 to 2 times the present one or an entry beyond 3000 cp;
`--force` writes them anyway. It changes `src/eval.asm` in place; `--revert` restores it, unless the file changed since. `tests/t_golden.py` reports differences now, as it should.

### 5. Match

```sh
python3 tests/match.py ./zeval_tuned dist/zeval --tc 10+0.1 --workers 8 --games 20000 --elo0 0 --elo1 4
```

`--games` is only the upper limit (default 400, too few for an SPRT). A lower loss does not mean more Elo (`docs/README.md`, section 2.5). If the match
is lost, change the data first.

### 6. New default

1. `apply_params.py` again, build, `check_eval.py`, `tests/t_eval.py`.
2. Set `K_TUNE` in `tuner/model.py` to the K of the tune.
3. Record every `tests/golden_depth8*.json` again, each with the build that `tests/t_golden.py` lists for it
   (`python3 tests/t_golden.py --make ENGINE FILE`). Check: `python3 tests/t_syzygy_off.py --golden`, all but the two `0x88` files.
4. `sh tools/ir_node.sh --record`.

## What tunes what

| Part of the evaluation | Values in `src/eval.asm` | Script |
|---|---|---|
| material + PST, bishop pair, tempo, all terms, pawn pairs (`EV_PPAIRS`) | `pst_mg`, `pst_eg`, `BP_*`, `TEMPO`, `evp`, `ppv` | `tune.py` |
| king safety core (`EV_KS2`) | `KS2_*` | `fit_ks2.py` |
| piece pairs (`EV_PAIRS`), king zones (`EV_KZONE`) | `pairs_pf`, `kzone_pf` | `fit_tables.py` |
| endgame scale factor (`EV_SCALE2`) | `SC_*` | `fit_scale.py` |
| special endgames (`EV_ENDG2`) | `EG2_*` | `fit_special.py` |
| initiative (`EV_INIT`, off) | `IN_*` | `fit_init.py` |
| search margins | T-numbers of a `-DTUNE` build | `tools/spsa.py` |

`tune.py` moves 2 x 1747 + 1 values: mg and eg of every table entry, and the tempo. For it `EV_KS2`, `EV_PAIRS` and `EV_KZONE` are a fixed score per
position and the scale factor is a fixed weight, both taken from the source at the extraction.

Order when several parts change: big tables, constants, `tune.py`; extract again after each step. Check a step with `engine_report.py` on positions that
no fit has used, then with a match.

## Constants

```sh
python3 tuner/extract.py tuner/data/k.npz a.epd --ks2-inputs && python3 tuner/fit_ks2.py tuner/data/k.npz --out ks2.json
python3 tuner/fit_scale.py   --engine dist/zeval --data a.epd b.epd --tb SYZYGY_DIR --out scale.json
python3 tuner/fit_special.py --tb SYZYGY_DIR --out special.json
python3 tuner/fit_init.py    --engine dist/zeval --data a.epd b.epd --out init.json
```

- They print the loss before and after and write JSON; nothing changes the source. Test the values with flags,
  `NASMFLAGS="-DKS2_WN=52 -DKS2_WB=60" sh build/build.sh` (`fit_ks2.py` prints the line; `EV_INIT` also needs `-DEV_INIT=1`), and edit the
  `%define` lines when they become the default.
- The Syzygy WDL tables: `tools/get_syzygy.sh DIR` (3 to 5 men). With 3 and 4 men only, `fit_special.py` runs, and `fit_scale.py` with a shorter `--classes`.
- K is `K_TUNE` of `model.py`; `fit_ks2.py` fits its own.
- `fit_ks2.py --k-phase`: for labels that are not game results. `--with pst,bp,full`: moves the tables next to the constants.
- `--cache FILE` (`fit_scale.py`, `fit_init.py`) keeps the reduced positions for the next run.

## Piece-pair and king-zone tables

`pairs_pf` gives every pair of pieces (not pawn-pawn) a value by types, colours and relative position; `kzone_pf` every piece a value by type,
square and the zone of each king. Each has about 18,000 values, too many for game results: the labels are expected scores from a search or an
evaluation. `tuner/weights/` holds the unrounded values of the shipped tables:

```sh
python3 tools/gen_pairs.py tuner/weights/pairs.f64 1 --pct 100 --write src/eval.asm
python3 tools/gen_kzone.py tuner/weights/kzone.f64 --pct 100 --write src/eval.asm
```

**A new fit.** `fit_tables.py` needs a C compiler and an engine without the tables. Both tables hold where a piece stands to a king, so they are
fitted together (3 minutes, 1.6 GB):

```sh
mkdir fit half; NASMFLAGS="-DEV_PAIRS=0 -DEV_KZONE=0" sh build/build.sh && cp dist/zeval zeval_notables && sh build/build.sh
python3 tuner/fit_tables.py both --engine ./zeval_notables --data tuner/data/tables_main.epd.gz --test tuner/data/tables_test.epd.gz --out fit
python3 tuner/fit_tables.py mix fit --step 50 --out half
python3 tools/gen_pairs.py half/pairs.f64 1 --pct 100 --write src/eval.asm && python3 tools/gen_kzone.py half/kzone.f64 --pct 100 --write src/eval.asm
```

`mix` goes a part of the way from the tables of `src/eval.asm` to the fit: the other terms are tuned next to the present values. When the tables become
the default, copy the two files of `half` to `tuner/weights/`. The shipped tables are this at 50 % from the tables before them. Those were two fits
at 70 %, `kzone_pf` on top of an older `pairs_pf`. Change of the loss from the tables before (`engine_report.py`):

| | labels of `tables_test` | results of `tables_test` | results of 339,486 other positions |
|---|---|---|---|
| both, `--pct 70` without `mix` | +2.11 % | +0.54 % | -0.08 % |
| both, `--step 25` | -0.39 % | -0.04 % | -0.23 % |
| **both, `--step 50`** | -0.72 % | -0.10 % | -0.40 % |
| both, `--step 75` | -0.75 % | -0.06 % | -0.49 % |
| both, all the way | -0.63 % | -0.01 % | -0.59 % |
| `pairs` alone, all the way | +0.09 % | +0.24 % | -0.18 % |

A single table: `fit_tables.py kzone` or `pairs` with an engine without that table. For a table that the evaluation did not have before there is nothing to
mix; `kzone_pf` was first used at `--pct 70` (+22.7 Elo at 15,000 nodes, +15.1 at 100 %). Tried without gain for it: `--l2` 1e-9 and 3e-9, 20 and 32
zones. Tests: `tests/t_pairs.py`, `tests/t_kzone.py`.

Data, source in `THIRD_PARTY_NOTICES.md`, format in `labelled.py`: `tables_main.epd.gz` 1,400,000 positions, SHA-256
`4c6cdbfdd86f0601109857a1ae5a76d4ee3b040b7d2ffbbb459a4832f89b42b5`; `tables_test.epd.gz` 154,629 positions,
`c48b3624916e8112fc831dff17d86a0d37e24c5a7934eb96aaf0d6f76936cddc`. Their labels are not game results and have no tempo in them: not for `tune.py`.

## Switches and old feature sets

- The data must be extracted with the switches of the build the values are for: `extract.py --switches EV_X=1` and `NASMFLAGS="-DEV_X=1"`. The default is
  that of the source. Scripts with `--engine` ask the engine.
- A set with other switches than the source loads with its own; `tune.py` prints a `NOTE` with the differences, `apply_params.py` too.
- `tune.py` refuses a set when the constants, the fixed tables or the model code changed since the extraction (`TUNE_STALE_OK=1` loads it). New values from
  `tune.py`, `K_TUNE` and comments do not count.
- `EV_LAZY`, `EV_INIT` and `EV_GRAIN` must be off for a tune (they are). `EV_TUNEMODE=1` turns `EV_KS2` off too: not for data of the default build.

## Adding an evaluation term

1. Look for a signal first (`cand_report.py`, `pp_report.py`).
2. `src/eval.asm`: an index after the last one (`%define EV_...`), `EV_N` raised, the values in `evp`, the count in `ev_side`, or in `ev_sideb` if it needs the
   attack maps of both sides. A switch needs a bit in `EV_CFG`.
3. `tuner/model.py`: the term in `TERMS` at the same place (before `ppairs`), the same count in `side_terms` or `side_terms_b`, the switch in `FLAG_BITS`.
4. Build. `check_eval.py` with 0 mismatches and `tests/t_eval.py`.
5. Extract, tune the term alone (`--free NAME`), then everything, then the match.

A term must be a count times a value. A product of two features becomes a table indexed by a count, as `kdanger`.

## Reports

| Command | Question |
|---|---|
| `engine_report.py --engines A B --data FILE` | which build predicts the labels and results better |
| `eg_report.py --engine A FILE [--ab B]` | which endgames the evaluation misjudges |
| `pairs_report.py d.npz` | loss with and without `EV_PAIRS` + `EV_KZONE`, and at other strengths |
| `cand_report.py c.npz` | would a candidate or a term that is off add anything. Extract with `--boards` and `--switches EV_PBISH=1,EV_PMINOR=1,EV_PROOK=1,EV_PQUEEN=1,EV_IMBAL=1,EV_SPACE=1,EV_PAWNS2=1` |
| `pp_report.py p.npz` | the same for tables of pawn pairs. Extract with `--pawns` |

The number to read in the last two is the gain beyond the control, and its interval. The pawn pairs (E34) gained 0.00054 there and about 40 Elo.

## Troubleshooting

| Message | What to do |
|---|---|
| `check_eval.py`: mismatches | the model and the engine differ: a changed term, or an engine that was not built from this source |
| `... is a zip archive` | unpack it; only gzip is read directly |
| `the eval hardly correlates with the labels` | `--stm-wdl`, or the input is broken |
| `validation split is empty` | more games or a larger `--val` |
| `... changed since the extraction`, `extracted without the ... offset` | extract again |
| `NOTE: ... other switches than the defaults` and no switch was meant | the defaults changed: extract again |
| `another set of terms` | the evaluation has other terms than the file: extract and tune again |
| `SAFETY GATE refuses` | more data or a larger prior |
| out of memory | `extract.py` without `--compress` (a packed set is not read in blocks), then `--limit` or `--per-game` |
| `... was changed, moved or removed while it was in use` | the feature set was written again during the run: start again |

## Files

| File | Purpose |
|---|---|
| `model.py`, `ks2.py` | the evaluation in Python: features, integer copy, reader of `src/eval.asm`; king safety core |
| `extract.py`, `tune.py`, `apply_params.py` | the pipeline |
| `autotune.py` | the pipeline from the data to the SPRT |
| `at_ingest.py`, `at_inspect.py`, `at_mix.py`, `at_build.py`, `at_promote.py` | its parts: reading, plan, candidates, build of both engines, new default |
| `gen_data.py`, `resolve.py` | training data |
| `counts.py` | reads the counts of a feature set in blocks |
| `newton.py`, `intfit.py` | minimiser and rounding of the tables; integer search for constants |
| `fit_ks2.py`, `fit_scale.py`, `fit_special.py`, `fit_init.py` | constants |
| `fit_tables.py`, `fit_tables.c`, `labelled.py`, `weights/` | big tables: fit, reader of the positions, unrounded weights |
| `engine_report.py`, `eg_report.py`, `pairs_report.py`, `cand_report.py`, `pp_report.py` | reports |
| `check_eval.py`, `micro_tests.py`, `selftest.py`, `at_tests.py` | tests |
