# Third-party data

The engine source is the work of its authors and is licensed under the GNU General Public License v3 (`LICENSE`); two tables of the
evaluation are derived from third-party data (below). The repository also contains test positions, an opening book and tuning data from
other sources. They are used by the test and tuner scripts only; the release binaries contain none of them. This file lists them with their source
and license.

| Files | Source | License |
|---|---|---|
| `tactics/suites_epd/arasan2026.epd`, `bt2630.epd`, `ecmgcp.epd`, `iq4.epd`, `lapuce2.epd`, `wacnew.epd`; `tests/wac.epd` (= `wacnew.epd`) | Test suites of the Arasan chess engine, Jon Dart ([jdart1/arasan-chess](https://github.com/jdart1/arasan-chess), directory `tests`) | MIT, notice below |
| `tactics/suites_epd/bratko-kopec.epd`, `hard-mates-blass-uri.epd`, `kaufman.epd`, `nolot.epd`, `silent-but-deadly.epd` | Chess-EPDs collection, Chris Whittington ([ChrisWhittington/Chess-EPDs](https://github.com/ChrisWhittington/Chess-EPDs)) | Public domain, as stated by the collection |
| `tests/books/noob_3moves.epd` | Book collection of the Stockfish project ([official-stockfish/books](https://github.com/official-stockfish/books)), unchanged | CC0 1.0 |
| `tuner/data/tables_main.epd.gz`, `tuner/data/tables_test.epd.gz` | Position corpus of WhiteBox, JackYBT ([JackYBT/whitebox](https://github.com/JackYBT/whitebox), commit `6531964`, directory `later/data`), converted (section "Tuning data") | GPLv3 |

**Derived data in the engine:** the piece-pair table `pairs_pf` and the king-zone table `kzone_pf` of `src/eval.asm` (`EV_PAIRS`,
`EV_KZONE`, part of the release binaries; unrounded in `tuner/weights/`) are fitted to the position corpus of WhiteBox (GPLv3), whose
reference values are the static evaluations of Stockfish 19 (GPLv3). Both are the mean of the tables before and a fit of the two together
with this repository's own `tuner/fit_tables.py`; the `pairs_pf` before was fitted with the program of WhiteBox, the `kzone_pf` before
with `tuner/fit_tables.py`. The tables carry only the fitted numbers, and no code of either project is in the repository.
Both are under the same license as this engine (`CREDITS.md`).

Derived files: `tactics/suites/*.jsonl` are the suites above in a cleaned form, and `tactics/reference/*.jsonl` record results on
their positions. `tests/endgames.epd` is a sample of 1,750 positions (FEN only, without labels) drawn by `tests/make_endgames.py` from
the tuning data sets named in `CREDITS.md`.

## Tuning data

`tables_main.epd.gz` holds the 1,400,000 positions of `gemini/corpus_v7`, `tables_test.epd.gz` 154,629 positions of `pairs/dag1` (rows
without a valid evaluation left out). The positions, evaluations, game results and validation games are those of the corpus; only the
format was changed:

- the label is the static evaluation of Stockfish 19 (`v`, the mean of both sides to move, White's view) as the expected score of White, 0 to 1:
  `1 / (1 + exp(-(0.0033 - 0.0013 * phase) * v))`, with the game phase 0 to 1 of this engine;
- `game` is the number of the game, `result` its result, `set=val` marks a validation position.

```
2r3k1/1b2rpp1/1p1b1q1p/pP1PpP2/2Pp4/P2Q1B1P/3B2P1/2R1R1K1 w - - [0.3869957] game=15714 result=0.5 set=val
```

## Arasan test suites

The six files of the first row are copied from the Arasan source archive. `arasan2026.epd` differs from the current upstream file only
in the source comment (`c0`) of one position. Their license:

```
Copyright 1994-2026 by Jon Dart

 Permission is hereby granted, free of charge, to any person obtaining
 a copy of this software and associated documentation files (the
 "Software"), to deal in the Software without restriction, including
 without limitation the rights to use, copy, modify, merge, publish,
 distribute, sublicense, and/or sell copies of the Software, and to
 permit persons to whom the Software is furnished to do so, subject to
 the following conditions:

 The above copyright notice and this permission notice shall be
 included in all copies or substantial portions of the Software.

 THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
 EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
 MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
 NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS
 BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN
 ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
 CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 SOFTWARE.
```
