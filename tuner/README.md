# Evaluation tuner

These scripts tune the parameters of Zeval's static evaluation (`src/eval.asm`) on labelled chess positions. The method is
Texel tuning: logistic regression of game results on the evaluation. The search code is not touched; a tuned
evaluation becomes part of the engine only after it is written into `src/eval.asm`, rebuilt and accepted by an SPRT.

## Contents

- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Files](#files)
- [Step 0: check the tooling](#step-0-check-the-tooling)
- [Step 1: training data](#step-1-training-data)
- [Step 2: extract features](#step-2-extract-features)
- [Step 3: tune](#step-3-tune)
- [Step 4: apply and build](#step-4-apply-and-build)
- [Step 5: test in games](#step-5-test-in-games)
- [Reading the tuner output](#reading-the-tuner-output)
- [Evaluation switches](#evaluation-switches)
- [Constants outside the linear model](#constants-outside-the-linear-model)
- [Adding an evaluation term](#adding-an-evaluation-term)
- [Troubleshooting](#troubleshooting)
- [Piece-pair and king-zone values (`EV_PAIRS`, `EV_KZONE`)](#piece-pair-and-king-zone-values-ev_pairs-ev_kzone)
- [Fitting the big tables](#fitting-the-big-tables)
- [Pawn-pair values (`EV_PPAIRS`)](#pawn-pair-values-ev_ppairs)
- [Candidate check (`cand_report.py`)](#candidate-check-cand_reportpy)

## How it works

Most of the evaluation is linear in its parameters. For every position it is a tapered sum of:

- piece-square values with material merged in (6 piece types x 64 squares),
- the bishop pair,
- the terms of the full evaluation (mobility, pawn structure, passed pawns, threats, ... : the table `evp` of `src/eval.asm`, and
  the pawn-pair values in its table `ppv`),
- and tempo.

Three parts are not tuned here and enter as a fixed offset per position: the king safety core (`EV_KS2`), the piece-pair values
(`EV_PAIRS`) and the king-zone values (`EV_KZONE`).

Every parameter but tempo has a middlegame and an endgame value: 2 x 1747 + 1 = 3495 numbers. `model.py` is an independent Python
implementation of the same evaluation. It turns each position once into sparse feature counts (White minus Black), so the
tuner never has to run the engine.

The tuner fits

```
p    = sigmoid(K * eval / 400)            (White's view)
loss = mean (result - p)^2                (result 1 / 0.5 / 0, or any fraction)
```

`K` is fitted once on the starting parameters and then kept fixed. That keeps the scale of the evaluation near the old one, not
exactly on it: `--norm-scale asm` (step 3) does the rest. The loss is minimised with Adam (the default), L-BFGS or a second-order
method (`--optimizer newton`, the one used below). Several safeguards are there for small, self-generated data sets:

- the positions of one game are never split between training and validation,
- Adam and L-BFGS stop early on the validation loss (not with 50 free parameters or fewer: those runs go on to the end),
- an L2 prior pulls every parameter towards its starting value,
- the loss is also evaluated with the rounded integer values the engine will actually use.

The engine stores integers. Rounded one by one, values with large counts (`pp_king_us_w` is multiplied by the king distance and a weight
of the rank) would move the evaluation by many cp, so `tune.py` rounds them together: the most sensitive value first, and every next one
around the point that makes up best for the errors so far (`newton.round_plane`).

A lower loss only means that the evaluation predicts results better. Whether it plays better is decided by an SPRT
match (step 5).

## Requirements

- Python 3.8 or newer with `numpy`, `scipy` and `python-chess`: `pip install numpy scipy chess`
- A Zeval build (see the main README). For `selftest.py --build`, Linux with `nasm` and `ld`.
- Memory: a feature set takes about 300 MB per million positions on disk; `tune.py` needs about 3 GB of RAM per million.

Run every command from the root of the checkout. On Windows, use `python` and backslashes (`tuner\tune.py`), and
`zeval.exe` or `dist\zeval.exe` as the engine. `check_eval.py`, `micro_tests.py` and `selftest.py` find the engine like
the tests do: `ENGINE`, then `zeval` in the current folder, in the root, then in `dist/`. The others take `--engine` where they
need one. Every script lists all of its options with `--help`.

Generated files go into `tuner/data/`, which git ignores (only the two `tables_*.epd.gz` are in the repository).

## Files

| Script | Purpose |
|---|---|
| `model.py` | The evaluation as a linear model: position to features, a bit-exact integer copy of the engine's evaluation, the reader for `src/eval.asm`. |
| `ks2.py` | The king safety core (`EV_KS2`) in python-chess: the fixed offset per position that `model.py` adds; also the reference of `tests/t_ks2.py`. |
| `check_eval.py` | Compares `model.py` with the engine's `eval` command on random positions (`--endgame N`: and N random endgame positions; `--fens F`: and the positions of text files, for example the output of `tests/t_mirror.py --out`). Must report 0 mismatches. |
| `micro_tests.py` | Tests of the whole pipeline against independent references (python-chess, closed forms). |
| `selftest.py` | Gradient check, recovery of a planted evaluation on synthetic data, apply and rebuild. |
| `gen_data.py` | Self-play games for training data (rounds of `tests/match.py`, every engine move saved). |
| `resolve.py` | Turns self-play games into training positions: positions searched to a fixed depth, PV played out, labelled with the game result. |
| `extract.py` | Game files and labelled position files to a feature set (`.npz`); `--pawns` also stores the pawn bitboards and the source file of each position for `pp_report.py`; `--boards` stores all 12 piece bitboards as well (for `cand_report.py`); `--ks2-inputs` the inputs of the king safety core (for `fit_ks2.py`). |
| `tune.py` | The tuner. |
| `newton.py`, `intfit.py` | The minimisers: second order for `tune.py --optimizer newton` and `fit_ks2.py`, and the rounding of the tables; integer constants for `fit_scale.py` and `fit_init.py`. |
| `apply_params.py` | Writes tuned values into `src/eval.asm`, with a safety gate and `--revert`. |
| `fit_scale.py`, `fit_special.py`, `fit_init.py`, `fit_ks2.py` | Fit the constants that are not linear parameters (endgame scale rules, special endgames, initiative, king safety core). |
| `fit_tables.py`, `fit_tables.c` | Fit the table of `EV_KZONE` or `EV_PAIRS` (section "Fitting the big tables"); `--selftest` needs no data. Needs a C compiler. |
| `engine_report.py` | Compares the static evaluation of builds on labelled positions, against the labels and the game results. |
| `labelled.py` | Reads the labelled positions of these two. |
| `weights/` | The unrounded weights of `pairs_pf` and `kzone_pf` (float64, centipawns, 100 %). |
| `eg_report.py` | Endgame groups (material) of labelled positions: share, loss, the eval factor that fits the results best; `--ab` compares two engines. |
| `pairs_report.py` | Do the piece-pair and king-zone tables (`EV_PAIRS`, `EV_KZONE`, together) predict the results: loss with and without them, own games and external sets apart, game bootstrap, alpha scan. |
| `pp_report.py` | Offline check of pawn-pawn pair values, which the piece-pair table leaves out (section "Pawn-pair values"); layout 2 is the term `EV_PPAIRS`; `--selftest` needs no data. |
| `cand_report.py` | Offline check of evaluation candidates on top of the current evaluation: closedness, candidate passers, a knight far from both kings, overloaded pieces, and the groups of terms that are off by default (section "Candidate check"); `--selftest` needs no data. |

## Step 0: check the tooling

Run these once on a new checkout and again after any change to the evaluation or the scripts:

```sh
python3 tuner/check_eval.py              # "0 mismatches"                         (a few seconds)
python3 tuner/micro_tests.py             # "37 of 37 passed"                      (about 2 minutes)
python3 tuner/selftest.py --build        # "SELFTEST PASSED"; omit --build on Windows (about 4 minutes)
```

If `check_eval.py` reports mismatches, the model and the engine disagree, and nothing the tuner produces can be trusted.

## Step 1: training data

The tuner needs positions labelled with a game result (or another number from 0 to 1). There are three sources, and they can be mixed.

### A. Self-play games

```sh
python3 tuner/gen_data.py --engine dist/zeval --rounds 10 --games 2000 --movetime 50 --workers 8 --seed0 401
```

- Writes `tuner/data/sp_<seed>.jsonl`, one file per round. Every round uses a new seed, so new openings.
- Each game gives about 80 usable positions. 12,000 to 15,000 games give about one million.
- Set `--workers` to the number of physical cores. Each engine runs with one thread.
- Ctrl-C is safe: finished rounds stay on disk. To continue, start again with a higher `--seed0`.
- Games are adjudicated by default, so part of the labels comes from the engine's own score. `--no-adj` plays every game to
  its end (slower). `--no-draw-adj` keeps win adjudication but plays drawn positions out.

These files go straight into step 2.

### B. Positions the engine reaches in its own search

This is the usual way to get good training data from your own games. Games are played on a clock. A few positions per
game are searched to a fixed depth, the principal variation is played on the board, and the position at its end is
labelled with the game result.

```sh
python3 tuner/gen_data.py --engine dist/zeval --tc 2+0.02 --book auto --no-draw-adj \
        --rounds 50 --games 2000 --workers 8 --seed0 20001 --out tuner/data/own
python3 tuner/resolve.py --engine dist/zeval tuner/data/own --out tuner/data/own.epd --depth 12 --per-game 10 --workers 8
```

- `--book auto` starts the games from `tests/books/noob_3moves.epd`. A game at 2+0.02 takes about 6 to 7 seconds.
- `resolve.py` keeps about 95 % of the positions it searches, so the data set is roughly games x `--per-game` positions.
  It handles about 6 positions per second per worker at depth 12.
- A PV that ends inside an exchange is completed with the engine's capture-only quiescence search, so the labelled
  positions are quiet.
- `resolve.py` can be stopped and started again with the same arguments. It continues where it stopped.
- The output is one position per line, `FEN [result] game=FILE:LINE`. The `game=` tag keeps the positions of one game
  together for the validation split.

### C. External labelled positions

`extract.py` reads labelled position files, one position per line:

```
<FEN> [1.0]                   result in brackets: [1.0] [0.5] [0.0], or any fraction
<FEN> c9 "1-0";               result as an EPD opcode: "1-0", "1/2-1/2", "0-1"
```

By default, results are read from White's point of view. Add `--stm-wdl` to `extract.py` when they are from the side to
move. A set that is not quiet needs `--qsearch` (and `--filter-in-check`); a resolved position that is in
check, has too few pieces or ends the game is left out. Several files with different settings can be
listed in a CSV file for `--sources` (`path,wdl_from_side_to_move(0/1),limit`).

Self-play data teaches the engine its own blind spots. External data, with labels from other engines or real games,
balances it. A 50 / 50 mix is a good first try.

**Keep data seeds and test seeds apart.** Never test a tuned engine on the openings it was tuned on. `tests/match.py`
draws a fresh seed when `--seed` is not given.

## Step 2: extract features

```sh
python3 tuner/extract.py tuner/data/d.npz tuner/data/sp_*.jsonl --per-game 25      # self-play games (A)
python3 tuner/extract.py tuner/data/own.npz tuner/data/own.epd                     # resolved positions (B)
python3 tuner/extract.py tuner/data/mix.npz tuner/data/own.epd external.epd        # a mix
```

- Game data is filtered to quiet positions: the side to move is not in check, the move played was neither a capture nor
  a check, and the score is not a mate score.
- Positions with fewer than `--min-pieces` (6) pieces and positions handled by a special endgame evaluation are left out.
  Duplicates are merged and their labels averaged (the merged position counts once).
- `--per-game N` keeps at most N random positions per game, which gives less correlated data.
- `--drop-adjudicated` keeps only games that reached a real end.
- The last line reports the positions, duplicates merged and games. The `stats` line counts what was dropped. Many
  `bad` lines mean a label format that was not recognised.
- Lines without a `game=` tag count as a game of their own, so positions of one game can land on both sides of the validation split.

A feature set belongs to the evaluation it was extracted with. Extract again after any change to the terms, the switches, the
constants or the fixed tables of the evaluation (what `tune.py` checks: section "Evaluation switches").

## Step 3: tune

Tune in two stages.

**Stage 1: bishop pair and tempo only (low risk).**

```sh
python3 tuner/tune.py tuner/data/d.npz --out tuner/data/p_stage1.json --free bp,tempo --optimizer newton --bootstrap 50
```

- The line `sanity: correlation(...)` must be clearly positive, typically +0.4 to +0.6. A negative value means
  the labels are from the wrong side: use `--stm-wdl` in step 2.
- `--bootstrap 50` refits on 50 resamples of the games and prints mean +- sd for every value. A change smaller than
  about 2 sd is noise: get more data before you apply it.
- Without `--optimizer newton` this stage runs all 3000 epochs of Adam: on 1.3 million positions it had not finished after 19 minutes,
  against 8 seconds (both without the bootstrap).

**Stage 2: all parameters.**

```sh
python3 tuner/tune.py tuner/data/d.npz --out tuner/data/p_all.json \
        --prior-sweep 20,60,200,600,2000,6000 --norm-scale asm --optimizer newton
```

- Leave `--k` out: K is fitted on the start evaluation. A `K` that is too large makes the free values shrink the evaluation, and
  with `--k` the refit of `--lam` does not happen.

- **`--prior-sweep`** tries several prior strengths. Each prior is a number of pseudo-observations pulling a parameter
  towards its starting value. For every prior, the tuner prints the validation loss and a bootstrap interval over the
  validation games. The best prior goes to `p_all.json`, and every prior to `p_all_prior<P>.json`.
  - The "suggestion" line names the largest prior that cannot be told apart from the best one. That one overfits less.
  - With little data (under about 100,000 positions), only large priors (2000 to 6000) help.
  - For runs with a few thousand games, use `--val 0.1` to `0.2`.
- **`--norm-scale asm`** rescales the result so that the average |eval| over the training positions stays that of the
  current tables. The search compares the evaluation with absolute centipawn margins (futility, razoring, null move,
  ...). A tuned evaluation that is a few percent larger or smaller loses Elo for that reason alone, and the SPRT would
  measure the scale shift instead of the tuning. Leave it out only if you plan to retune the search margins afterwards. The factor
  is applied before the values are rounded; the line `mean|eval| of the rounded ENGINE tables` shows the scale of the result.
- **`--free`** selects which parameters move; all others keep their values. You can give:
  - `all`, `pst`, one piece table (`p`, `n`, `b`, `r`, `q`, `k`), `bp`, `tempo` or `full`;
  - a term group: `mob`, `mob_pins`, `pawns`, `passed`, `rooks`, `king`, `pieces`, `threats`, `kdanger`, `passed2`,
    `pawns2`, `shelter`, `pieces2`, `imbalance`, `space`, `klines`, `ppairs`;
  - one term by its name in `model.TERMS`;
  - several of these, comma separated.

  `full` is every term of the full evaluation, `all` is `pst,bp,full,tempo`. Terms that the build does not use have no features and
  keep their values: in the default build `mob` (`mob_pins` replaces it), `king` and `kdanger` (`EV_KS2` replaces them), `pawns2`,
  `shelter`, `pieces2`, `imbalance` and `space`. A newly added term is usually tuned alone first, with everything else fixed.
- **Other options:**
  - `--optimizer newton` reaches the minimum in 5 to 10 passes over the data (1.04 million positions, prior 100, two cores: 33 s; Adam
    297 s and L-BFGS 975 s, both still above it). It has no early stopping, so it needs a prior (`tune.py` warns without one).
  - `--from-zero` starts the free parameters at 0; it needs `--k`.
  - `--lam 0.3` blends the engine's own search score into the target; K is fitted to the blend. It needs game data from source A.
  - `--seed` chooses the validation split.

## Step 4: apply and build

```sh
python3 tuner/apply_params.py tuner/data/p_all.json        # patches src/eval.asm; the original is saved as tuner/eval.asm.orig
sh build/build.sh                                          # Windows: build\build.bat
cp dist/zeval zeval_tuned                                  # keep the tuned build; rebuild the baseline later with --revert
python3 tuner/check_eval.py --engine zeval_tuned           # 0 mismatches: the tables were written and built correctly
python3 tests/t_eval.py --engine zeval_tuned               # symmetry, incremental evaluation, tempo
```

`apply_params.py` refuses to write, and exits with code 1, when any of these is true:

- the file has no baseline from `tune.py`;
- the rounded values have a worse validation loss than the current tables;
- the average |eval| collapsed or exploded (outside 0.5x to 2x);
- a table entry is larger than 3000 cp.

`--force` overrides the gate. The gate only stops broken output; it says nothing about strength.

`--out-dir DIR` writes `DIR/eval.asm` and leaves `src/` alone. `--revert` restores the saved original. An in-place patch saves
the source as `tuner/eval.asm.orig` unless the source is exactly the file the last in-place patch wrote (its SHA-256 is kept in
`tuner/eval.asm.orig.written`): a second patch on top of the first keeps the original, and a source that changed since (edited,
updated by git) becomes the new original.

The evaluation changed, so `tests/t_golden.py` will now report differences. That is expected. Only when the tuned values become the
default:

- record every `tests/golden_depth8*.json` again, each with the build whose flags `tests/t_golden.py` lists for it (all of them read
  the piece-square tables): `python3 tests/t_golden.py --make ENGINE tests/golden_depth8.json`, and so on; then check them with
  `python3 tests/t_syzygy_off.py --golden` (every one but the two `0x88` files);
- `sh tools/ir_node.sh --record` (the instruction count of `tests/ir_node.ref`);
- set `K_TUNE` in `tuner/model.py` to the K of the tune.

## Step 5: test in games

```sh
python3 tuner/apply_params.py --revert && sh build/build.sh       # dist/zeval = the baseline again
python3 tests/match.py zeval_tuned dist/zeval --tc 10+0.1 --workers 8 --games 20000 --elo0 0 --elo1 4
```

- `--games` is the upper limit. The default is 400, far too few for the SPRT to decide.
- Run the match twice, each time with a new seed (leave `--seed` out), with one thread per engine and a time control of
  at least 10+0.1.
- A lower loss is no prediction of the match. On the evaluation after E34, a refit of all tables on 1.04 million positions of one external
  set, prior 100, `--norm-scale asm`, lowered the held-out loss by 0.00058 (clearly outside its interval) and lost 37.0 ± 17.1 Elo (1000
  games, 15,000 nodes a move); a refit to the static evaluation of another engine lowered that loss by 0.00035 and lost 29.3 ± 16.6.
  With `EV_KZONE` and the tables rounded together the same data gave 0.00066 and −40.1 ± 17.3 (1000 games); half of that change gave 0.00054 and
  −13.6 ± 11.6 (2000). Half a step still lost, so the next try should change the data, not the step.
- If it passes, apply the values again and make them the default.
- If it fails, change the data or the prior and try again. A failed tune is more often a data or weighting problem than
  a bad term.

## Reading the tuner output

| Line | What to look for |
|---|---|
| `sanity: correlation(...)` | Clearly positive. Negative means the labels are from the wrong side. |
| `start / tuned, float / tuned, rounded (ENGINE)` | Training and validation loss. The validation loss of the rounded values must go down. If the training loss falls and the validation loss does not, there is too little data or the prior is too small. The rounded loss should be close to the float one. |
| `rounding: training loss ...` | The loss with every value rounded alone and with the errors made up for, and how far values moved for it (`ROUND_PRIOR` holds them near the float value). |
| `EV_PAIRS + EV_KZONE offset` | The fixed tables in this feature set, and the start loss with and without them. A missing name means the set was extracted without that table. |
| `validation loss change of the ROUNDED tables` | A 95 % interval over the validation games. An interval that contains 0 means the change is noise. |
| `eval scale` / `mean\|eval\|` | How much the overall scale of the evaluation moved. Judge scale by this line, not by `K`: K also rises when the evaluation simply predicts better. |
| `largest changes` | An absurd jump (a pawn square +60, say) means the prior is too small. |
| `coverage` | Parameters that never or rarely occur in the data. They only feel the prior. |

## Evaluation switches

Many terms sit behind build switches in `src/eval.asm` (`EV_PAIRS` and `EV_KZONE`: `src/p1_data.asm`); their bits are listed in
`FLAG_BITS` in `model.py`. The tuner
must use the switches of the build the values are meant for:

- `check_eval.py` reads them from the engine (`evalcfg`), so there is nothing to set.
- `extract.py --switches EV_X=1,EV_Y=1` sets them for a data set. The default is the defaults of the source. The
  feature set stores them and `tune.py` uses them; it prints a note when they differ from the defaults of the source, and goes on.
- Build the engine with the same flags: `NASMFLAGS="-DEV_X=1 -DEV_Y=1" sh build/build.sh`.

The `evp` table always holds the values of every term (the pawn-pair values of `EV_PPAIRS` are in their own table `ppv`, in the source
always, assembled only with the switch). A switched-off term simply has no features and keeps its values.

The parts of the evaluation that are not linear, or not tuned here:

- **Lazy evaluation and initiative (`EV_LAZY`, `EV_INIT`, `EV_GRAIN`).** Generate data and tune with them off.
  They are off by default. `EV_TUNEMODE=1` forces them off, but `EV_KS2` too: that is another evaluation, so do not make data for the
  default build with it.
- **The endgame scale factor.** It enters the model as a fixed weight per position. The strong side is the one that eg favours, so
  the stored factor is that of the tables at the extraction (`EV_KZONE` alone changed it in 0.6 % of the positions).
- **The piece-pair and king-zone values (`EV_PAIRS`, `EV_KZONE`, on by default).** Fixed offsets per position, like the next one
  (section "Piece-pair and king-zone values").
- **The king safety core (`EV_KS2`, on by default).** Its score is not linear in the tables, so it enters the model as a fixed
  offset per position (`ks2.py`, mg and eg): `extract.py` stores it in the feature set and `tune.py` adds it to the linear
  evaluation. Its constants (`KS2_*`) are not tuned here (`fit_ks2.py` fits them). The stored offset uses the mobility values of `src/eval.asm` (an input of
  the danger) and does not follow them during a tune; `model.int_eval` (and so `check_eval.py`) recomputes it exactly for other
  tables.
- **Special endgame evaluations (`EV_ENDG`).** These positions are excluded.

**Old feature sets.** The offsets and the scale factor belong to the source at the time of the extraction.

- The feature set holds a hash of `src/eval.asm` without the tuned tables, of `model.py` without `K_TUNE` and of `ks2.py`. `tune.py` refuses a set with
  another hash (`TUNE_STALE_OK=1` loads it anyway). After an applied tune the set still loads, with
  the scale factors of the tables before it.
- A set without the hash (extracted before it existed) loads without this check.
- A set extracted with other switches loads with those switches. One from before `EV_KZONE` was the default is therefore tuned for an
  evaluation without it: look for the note, and extract the set again.

## Constants outside the linear model

Some constants are not linear parameters. `tune.py` cannot fit them, so they have their own fitting scripts. Each one uses the
tuner's loss, keeps the tables fixed (`fit_ks2.py --with` moves them too) and writes the fitted constants as JSON. K is
`model.K_TUNE` unless `--k` is given; `fit_ks2.py` fits it on its data.

```sh
python3 tuner/fit_scale.py   --engine dist/zeval --data a.epd b.epd --n 400000 --tb <syzygy dir> --out scale.json   # SC_*:  endgame scale rules (--val: held-out share)
python3 tuner/fit_special.py --tb <syzygy dir> --out special.json                                               # EG2_*: KQ-KR, KR-KB, KR-KN
python3 tuner/fit_init.py    --engine dist/zeval --data a.epd b.epd --out init.json                             # IN_*:  initiative
python3 tuner/extract.py     k.npz a.epd b.epd --ks2-inputs && python3 tuner/fit_ks2.py k.npz --out ks2.json     # KS2_*: king safety core
```

- `fit_scale.py` and `fit_init.py` move one constant at a time and then all together: some constants are correlated (`IN_BIAS` and
  `IN_PAWNS`), and single steps stop on the ridge between them.
- `fit_ks2.py` uses the exact gradient, rounds the constants, measures their loss on the held-out games and prints the `NASMFLAGS` of a
  test build. `--with pst,bp,full` fits the tables next to them; `--k-phase` is for labels made from another evaluation.
- No script writes these constants into the source. Test them in a build with flags (`NASMFLAGS="-DEV_INIT=1 -DIN_BIAS=.."`; `EV_INIT`
  is off by default, the other terms are on), and change the `%define` lines of `src/eval.asm` when they become the default.
- `fit_scale.py` reads only the labels 1, 0.5 and 0; lines with another fraction are skipped.
- `--tb` (`fit_scale.py`, `fit_special.py`) needs Syzygy WDL tables.
- `--cache FILE` (`fit_scale.py`, `fit_init.py`) stores the reduced data, so a refit takes seconds.
- A good order is: fit the constants, retune the tables, then refit the constants on the new tables.

The search margins and other build constants are tuned with SPSA on a `-DTUNE` build (`tools/spsa.py`), not with this
tuner.

## Adding an evaluation term

0. Look for a signal in the data first: a fit of the candidate features on top of the current evaluation, as `pp_report.py` does for
   pawn pairs and `cand_report.py` for the candidates it knows. Without a validation gain the term is not written.
1. In `src/eval.asm`, give the term an index after the existing ones (`%define EV_...`) and raise `EV_N`. Add its
   entries to `evp` at the same position, and count the feature in `ev_side`, or in `ev_sideb` for a term that needs the
   attack maps of both sides. The black side uses the mirrored board, so nothing is written twice.
2. In `tuner/model.py`, add the term to `TERMS` at the same position with the same number of entries, that is before `ppairs`, the
   last entry, which lives in its own table `ppv` (`EVP_TAB` = `EV_N` of the source). Count it in `side_terms` (or `side_terms_b`)
   by the same definition. A term with a switch of its own also needs a bit in `EV_CFG` (`src/eval.asm`) and its name at the same
   place in `FLAG_BITS`.
3. Rebuild. `check_eval.py` must report 0 mismatches and `tests/t_eval.py` must pass before any tuning.
4. Re-extract the data, tune the new term alone (`--free <term>`), then retune everything, apply, and run an SPRT.

A term that is a product of two features cannot be tuned directly. Express it as a table indexed by a count, the way
`kdanger` does.

## Troubleshooting

| Problem | Fix |
|---|---|
| `check_eval.py` reports mismatches | The model and the engine disagree, for example a changed term or a build with other switches. Fix this before anything else. |
| `validation split is empty` | Too little data. Use more games, or `--val 0.2`. |
| `WARNING: the eval hardly correlates` | The labels are from the wrong side (`--stm-wdl`) or the input is broken. |
| `apply_params.py` refuses | The tuned values do not beat the current tables on validation. Use more data or a larger prior. |
| An old `.npz` or `params.json` fails to load or apply | It was made for another set of terms (`EV_N`). Extract again and retune. |
| `... changed since the extraction ... extract it again` | The constants, the fixed tables or the model are not those of the feature set. |
| `extracted with other switches` although no switch was meant | The defaults of the source changed since. Extract again. |
| Out of memory | `tune.py` needs about 3 GB per million positions. Use `--limit` / `--per-game` in `extract.py`, or a subset. |

## Piece-pair and king-zone values (`EV_PAIRS`, `EV_KZONE`)

| | `EV_PAIRS` | `EV_KZONE` |
|---|---|---|
| Value | every pair of pieces except pawn-pawn, by the types, the colours and the relative position | every piece for each of the two kings, by the zone of that king, the type and the square |
| Table in `src/eval.asm` | `pairs_pf` | `kzone_pf` |
| Written by | `tools/gen_pairs.py` | `tools/gen_kzone.py` |
| In the model | `model.pair_offset` (`pair_offset_ref`: the plain-loop definition) | `model.kzone_offset` |
| Test | `tests/t_pairs.py` | `tests/t_kzone.py` |
| Tables of `src/eval.asm` tuned with it | yes (E33, E34) | not yet |

Both are on in the default build. They are fitted apart (next section), and `tune.py` does not change them:
they are fixed offsets in `mgsc` / `egsc`, and the tuner tunes the other parameters on an evaluation that contains them. `eval_sums`,
`int_eval`, `fit_scale.py`, `fit_init.py` and `check_eval.py` see the same evaluation as the engine; `apply_params.py` never touches
the two tables. `-DEV_KZONE=0` and `--switches EV_KZONE=0` leave one out (`EV_PAIRS` the same way); the build and
the feature set must have the same switches.

- `extract.py` stores the sum of both offsets as `pmg` / `peg`.
  `--cache-dir DIR` caches the features per chunk of 20000 lines, so an interrupted extraction resumes.
- `tune.Data.off` = the `EV_KS2` offset + this sum, so `scores()` and `--norm-scale asm` include all three. K is fitted on
  the start eval unless `--k` is given; `fit_scale.py`, `fit_init.py`, `fit_special.py` and `eg_report.py` default to `model.K_TUNE`
  (the K of the last retune; update it after the next one).
- `fit_scale.py` / `fit_init.py` take the switches from `--engine`; their `--cache` files record the switches and refuse others.
- `pairs_report.py DATA.npz` prints the loss with and without the stored sum, for own games and external sets. The Texel loss is not
  the judge of such a table: on result data the pair table fits best at a fraction of its strength although it wins Elo in games.
- A retune with the pair offset moves the threat terms (`thr_minor`, `thr_rook`, `threat_pawn`) a long way: the pair table already holds
  the geometry of an attacked piece, so this is the double count being undone, not over-fit. The refitted K falls too (the pairs add
  spread that the labels reward only partly): judge the scale by mean |eval|.

## Fitting the big tables

`fit_tables.py` fits `kzone_pf` or `pairs_pf` (about 18,000 values each) with the rest of the evaluation fixed. That many values need
dense labels, an expected score for every position; game results alone are too noisy.

```sh
sh tests/build1.sh /tmp/base -DEV_KZONE=0                                       # the engine without the table
python3 tuner/fit_tables.py kzone --engine /tmp/base --data tuner/data/tables_main.epd.gz \
        --test tuner/data/tables_test.epd.gz --out tuner/weights/kzone.f64      # about 1 minute
python3 tools/gen_kzone.py tuner/weights/kzone.f64 --pct 70 --write src/eval.asm
```

For the piece pairs: `-DEV_PAIRS=0`, `pairs`, `tools/gen_pairs.py tuner/weights/pairs.f64 1` (about 3 minutes, 2 GB).

**Data** (`tuner/data/`; source: `THIRD_PARTY_NOTICES.md`). Format: `FEN [label] game=NAME result=R set=val`, see `labelled.py`.

| File | Positions | Used by the fit of | SHA-256 |
|---|---|---|---|
| `tables_main.epd.gz` | 1,400,000 | `kzone_pf`, `pairs_pf` | `4c6cdbfdd86f0601109857a1ae5a76d4ee3b040b7d2ffbbb459a4832f89b42b5` |
| `tables_test.epd.gz` | 154,629 | `pairs_pf` | `c48b3624916e8112fc831dff17d86a0d37e24c5a7934eb96aaf0d6f76936cddc` |

**Shipped tables**

| | `kzone_pf` | `pairs_pf` |
|---|---|---|
| Fit | the commands above, on the tables of E34 | before this script, on the tables of E25; a new fit gives a similar table, not the same |
| Loss: training / validation / test | 0.033163 / 0.032391 / 0.035377 | |
| Strength | 70 % | 70 % |

**Tried for `kzone_pf`:** `--l2` 1e-9 and 3e-9 (worse than 3e-10; smaller values not tried), 20 and 32 zones (no gain), half of the data
(a fifth less gain on the test file), separate tables with and without an enemy queen (a fifth more gain; not built), strength 100 % (`docs/README.md`, E42).

**Order of a refit**, one part at a time: `fit_tables.py`, then `fit_ks2.py` and the other constants, then `tune.py`. Check each step with
`engine_report.py` on positions that no fit has used, then with a match at fixed nodes, then with the SPRT. Drop a step that is worse in
the label or in the result line.

```sh
python3 tuner/engine_report.py --engines dist/zeval /tmp/new --data tuner/data/tables_test.epd.gz
```

## Pawn-pair values (`EV_PPAIRS`)

The piece-pair table has no pawn-pawn pairs. `pp_report.py` measures, before any engine code, whether a pawn-pair table would add to
the current evaluation: it fits two layouts (layout 1: 196 slots of adjacent files; layout 2: 942 slots, every pawn pair by file
difference 0 / 1 / 2 / 3+ and both ranks, the files folded) on top of the evaluation and compares them on the validation games with
the four pawn-structure terms refitted alone (game bootstrap, per source file).

```sh
python3 tuner/extract.py tuner/data/pp.npz --sources tuner/data/pp.csv --pawns --cache-dir tuner/data/cache_pp
python3 tuner/pp_report.py tuner/data/pp.npz --out tuner/data/pp.json        # --layout 1 / 2 / both, --l2 to regularise more
python3 tuner/pp_report.py --selftest                                         # the vectorised features against the plain definition
```

A gain whose interval excludes 0 is a reason to write the term (section "Adding an evaluation term"). Layout 2 became the term
`EV_PPAIRS` (E34): `ppairs`, the last entry of `TERMS`, counts the slots of every pair of own pawns and every pair (own pawn, enemy
pawn) for each side in its own frame (`pp_slot_own` / `pp_slot_enemy`); an own-enemy pair is counted by both sides, so the 36 slots
whose two views fall together are always 0 (`PP_NULL`). The values are in `ppv` of `src/eval.asm` (`apply_params.py` writes it). The
switch is on by default; the tables of the source come from the E34 tune:

```sh
python3 tuner/extract.py tuner/data/mix45pp.npz --sources tuner/data/mix45.csv --cache-dir tuner/data/cache_pp1
python3 tuner/tune.py tuner/data/mix45pp.npz --out tuner/data/pE34.json --free pst,bp,full --prior-sweep 100,300 --optimizer lbfgs --norm-scale asm
python3 tuner/apply_params.py tuner/data/pE34.json                                     # in place; then build, check_eval.py, tests/t_ppairs.py
```

This is the record of that tune; a new one uses `--optimizer newton`. The tables are tuned for `EV_PPAIRS=1`; the ablation `X30_NOPPAIRS` evaluates them without the pairs.

## Candidate check (`cand_report.py`)

Like `pp_report.py`, for terms that are not in the evaluation yet or are off by default: the current evaluation (with `EV_KS2`, `EV_PAIRS` and
`EV_KZONE`) is a fixed offset, `K` is fixed,
the columns of a candidate are fitted on the training games alone, and the report is the change of the loss on the validation games (negative =
better) with a paired bootstrap over games, for all positions and for each source file. Next to the candidate it fits a control, the nearest
columns the model has already (piece counts, the passed-pawn and pawn-structure terms, the threat terms), and the number to read is the gain
beyond the control.

```sh
python3 tuner/extract.py tuner/data/cand.npz --sources tuner/data/cand.csv --boards --switches EV_PBISH=1,EV_PMINOR=1,EV_PROOK=1,EV_PQUEEN=1,EV_IMBAL=1,EV_SPACE=1,EV_PAWNS2=1
python3 tuner/cand_report.py tuner/data/cand.npz --out cand.json                  # every candidate; --cand closed:eth,cand,group:imbal for some
python3 tuner/cand_report.py --selftest                                           # the vectorised features against the plain definitions
```

| `--cand` | Features | Control |
|---|---|---|
| `closed:eth`, `closed:cnt`, `closed:ram`, `closed:open` | the counts of N and R (`--pieces NBRQ`: more) by a class 0 .. 8: `eth` = clamp((pawns + 3 * rammed pawns of White - 4 * open files) / 3, 0, 8), `cnt` = pawns / 2, `ram` = rammed pawns, `open` = open files | the piece counts |
| `cand` | a pawn that becomes passed after one step and the trades (no stopper beyond the pawns it captures and the pawns that capture its push square, at least as many own pawns beside it as enemy pawns capture the push square), by rank 2 .. 6 and by own supporters >= enemy capture threats | the passed-pawn and pawn-structure terms |
| `over` | N, B, R, Q attacked exactly once and defended exactly once, by piece type | the threat terms |
| `siberia` | a knight 4 or more king steps from both kings, by 4 / 5 / 6 / 7 | none |
| `group:NAME` | the columns of `pbish`, `pminor`, `prook`, `pqueen`, `imbal`, `space`, `pawns2` (the extraction needs their switches on; their start values leave the baseline) | piece counts (`imbal`: P N B R Q), `pawns2`: the pawn-structure terms |
| `group:ppairs` | a positive control: the pawn-pair values taken out of the baseline and fitted from zero | none |
| `all` | every candidate above together | the controls above together |

Read the sources apart: result data and soft labels are different targets, and a gain that only one kind of source shows is not a gain of the
evaluation. The Texel loss is a screen: for scale, the pawn pairs of E34 gained 0.00054 in `pp_report.py` and +40 Elo in games, the retune E33
0.00073 and +20 Elo.
