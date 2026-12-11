# Third-party data

The engine source is the work of its authors and is licensed under the GNU General Public License v3 (`LICENSE`); one table of the
evaluation is derived from third-party data (below). The repository also contains test positions and an opening book from other
sources. They are used by the test scripts only; the release binaries contain none of them. This file lists them with their source
and license.

| Files | Source | License |
|---|---|---|
| `tactics/suites_epd/arasan2026.epd`, `bt2630.epd`, `ecmgcp.epd`, `iq4.epd`, `lapuce2.epd`, `wacnew.epd`; `tests/wac.epd` (= `wacnew.epd`) | Test suites of the Arasan chess engine, Jon Dart ([jdart1/arasan-chess](https://github.com/jdart1/arasan-chess), directory `tests`) | MIT, notice below |
| `tactics/suites_epd/bratko-kopec.epd`, `hard-mates-blass-uri.epd`, `kaufman.epd`, `nolot.epd`, `silent-but-deadly.epd` | Chess-EPDs collection, Chris Whittington ([ChrisWhittington/Chess-EPDs](https://github.com/ChrisWhittington/Chess-EPDs)) | Public domain, as stated by the collection |
| `tests/books/noob_3moves.epd` | Book collection of the Stockfish project ([official-stockfish/books](https://github.com/official-stockfish/books)), unchanged | CC0 1.0 |

**Derived data in the engine:** the piece-pair table `pairs_pf` of `src/eval.asm` (`EV_PAIRS`, part of the release binaries) is the
rounded result of a fit made with WhiteBox (JackYBT, [github.com/JackYBT/whitebox](https://github.com/JackYBT/whitebox), GPLv3) on its
position corpus, whose reference values are the static evaluations of Stockfish 19 (GPLv3). No code, corpus or evaluation of either
is in the repository; the table carries only the fitted numbers. Both are under the same license as this engine (`CREDITS.md`).

Derived files: `tactics/suites/*.jsonl` are the suites above in a cleaned form, and `tactics/reference/*.jsonl` record results on
their positions. `tests/endgames.epd` is a sample of 1,750 positions (FEN only, without labels) drawn by `tests/make_endgames.py` from
the tuning data sets named in `CREDITS.md`.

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
