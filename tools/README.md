# Tools

Helpers for building, releasing, maintaining and tuning Zeval. None of them is needed to build or use the engine.
The test scripts are in [`tests/`](../tests/README.md) and the evaluation tuner is in [`tuner/`](../tuner/README.md).

| Tool | Purpose | Needs |
|---|---|---|
| `build_testbuilds.sh` / `.bat` | Builds the Windows test builds used by `verify_smp.bat` and `verify_units.bat`. | the build toolchain |
| `build_lpmock.sh` | Builds `zeval_lpmock.exe` and `lpmock.dll`, the test pair of `tests/t_largepage.py`. | `nasm`, `lld-link`, `llvm-dlltool` |
| `build_candidates.sh` | Rebuilds the candidate builds listed in `candidates/FLAGS.txt`. | the build toolchain |
| `ci_invariants.sh` | The checks that build their own instrumented engines: the second CI job, and a local run before a push. | `nasm`, `ld`, `python-chess`, `numpy` |
| `ir_node.sh` | Instructions per node of a depth-8 search of three positions (callgrind), against the reference `tests/ir_node.ref`: the same number on every machine, so a change that makes the search slower or the code bigger shows without a timing. A warning by default (`IR_STRICT=1`: exit code 1); `--record` writes the reference again after a change of the default. | `valgrind` |
| `ci_tables.sh` | The tablebase checks with real Syzygy files, with the release build and a `-DTBVERIFY` build. | the build toolchain, `python-chess`, the tables |
| `get_syzygy.sh` | Downloads the Syzygy tables of 3 to 5 men and checks them against `tests/syzygy345.sha256`. | `curl`, `sha256sum` |
| `package_release.sh` | Builds and packages a release. | the build toolchain, `zip` |
| `check_binaries.py` | The layout of the two engine binaries: the ELF is static with a non-executable stack, the exe is NX compatible, large address aware, imports only `KERNEL32.dll` and no function that loads a DLL, no segment or section is both writable and executable. | `python3` |
| `check_version.sh` | Checks that every place carrying the version number agrees. | `sh` |
| `lint_scripts.sh` | Syntax, line endings, file modes and ASCII-only content of all scripts and sources. | `python3`, `sh` |
| `gen_magics.c` | Generates the magic bitboard tables (`src/p2b_bb_data.inc`). | a C compiler |
| `gen_kpk.py` | Generates or checks the king + pawn vs king bitbase in `src/eval.asm`. | `python3` |
| `gen_pairs.py` | Writes the piece-pair table (`pairs_pf`, `EV_PAIRS`) of `src/eval.asm` from fitted weights. | `python3`, `numpy` |
| `gen_kzone.py` | Writes the king-zone piece table (`kzone_pf`, `EV_KZONE`) of `src/eval.asm` from fitted weights. | `python3`, `numpy` |
| `spsa.py` | SPSA tuning of the search and evaluation constants of a `-DTUNE` build. | `python3`, `python-chess` |
| `tune_group.py` | One group of the `T<n>` options with the settings that suit it, by SPSA or matches; `tune.bat` runs it under Windows. | `python3`, `python-chess` |
| `check_decb.py` | Checks that every comparison with `MATEB` in the sources is marked: `; DECB` (the decided bound, `TB_DECB` in the tablebase build) or `; MATEB:mate` (a true mate). | `python3` |
| `tb_calibrate.py` | Measures the static evaluation against Syzygy tablebase verdicts, class by class. | `python3`, `python-chess`, Syzygy WDL files |

"The build toolchain" is what `build/build.sh` needs: Linux with `nasm`, `ld`, `lld-link`, `llvm-dlltool` and `llvm-rc`.
The shell scripts can be started from any folder. Run the Python tools and `gen_magics` from the root of the checkout.

## Building

### build_testbuilds.sh / build_testbuilds.bat

```sh
sh tools/build_testbuilds.sh          # Linux
tools\build_testbuilds.bat            # Windows, from an "x64 Native Tools Command Prompt" with nasm on PATH
```

Builds four instrumented Windows engines into `testbuild/`:

| File | Flags | Used by |
|---|---|---|
| `zeval_smptest.exe` | `-DSMPTEST -DNOTT -DSMP_ASPSTEP=0` | `verify_smp.bat` |
| `zeval_ut.exe` | `-DUNITTEST` | `verify_units.bat` |
| `zeval_ut_nott.exe` | `-DUNITTEST -DNOTT` | `verify_units.bat` |
| `zeval_ut_plain.exe` | `-DUNITTEST -DTTPLAIN` | `verify_units.bat` (comparison only) |

`build_testbuilds.sh` also runs `build_lpmock.sh testbuild` (`zeval_lpmock.exe`, `lpmock.dll`; the `.bat` does not).

These are test builds, not the release engine. An existing `dist/` is moved aside and put back at the end, also after an
error or Ctrl+C.

### build_candidates.sh

```sh
sh tools/build_candidates.sh              # JOBS=n: builds at the same time (default: the number of processors)
```

Rebuilds every candidate listed in `candidates/FLAGS.txt` as `candidates/zeval_<NAME>.exe`. Each line has the form
`NAME: -D...`: the default build with one change. These builds are the input of `sprt_candidate.bat` and
`sprt_all.bat`.

- Each build takes up to a couple of minutes; every build runs in its own copy of `src/` and `build/`, `JOBS` of them at a time
  (each with `BUILD_JOBS` = the processors left per candidate, see `build/build.sh`).
- A failed build stops the script with exit code 1 and shows the end of its build log.
- A candidate is replaced only after its build succeeded.
- The checkout's `dist/` and `zeval.asm` are not touched.
- When the `SHA256SUMS.txt` of a release is in the root of the checkout, every build is compared with it. The build is reproducible, so the
  same toolchain gives the same file. A difference usually means another toolchain version, not a defect.

To add a candidate, add a line to `candidates/FLAGS.txt` and run the script. A candidate that needs engine options or other
match arguments gets them from the environment variable `SPRT_EXTRA`, which `sprt_candidate.bat` passes to `tests/match.py`
(`A7_noSYZYGY`: the default plays with the tables, `set SPRT_EXTRA=--optB SyzygyPath=C:\syzygy`).

## Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request (documentation-only changes excepted). Its jobs:

| Job | What runs |
|---|---|
| `build-and-test` | Both executables and the layout of their binaries (`tools/check_binaries.py`); the golden search, instructions per node (`ir_node.sh`, limit 1 %), the generated tables (`gen_kpk.py`, `gen_magics.c`), the marks of `check_decb.py`; perft, UCI, robustness, info lines, memory safety, stress, time controls, a real clock, tactics; the evaluation checks (`t_eval.py`, `t_mirror.py`, `t_div.py`, `tuner/check_eval.py`); Lazy SMP and the helper-code audit; tactics wiring, SPRT arithmetic, script lint |
| `test-builds` | The Windows test builds of `tools/build_testbuilds.sh` |
| `invariants` | `tools/ci_invariants.sh`, as parallel jobs (`--part smp`, `search`, `eval`, `flags`, `selftest`; `tuner` in full runs): every check that builds its own instrumented engine, the self-tests of these checks (broken engines they must catch), every documented build flag and candidate (`tests/t_flags.py`), all golden references and the same-tree checks of the speed-only switches |
| `windows` | The Linux-built `zeval.exe` and test builds on a Windows runner: `verify.bat`, `verify_units.bat`, `verify_smp.bat`, `t_uci.py`, `t_ponder.py`, `t_memsafety.py`, `t_stress.py`, `t_largepage.py` (also with real large pages, in an account that gets the right) |
| `tables` | Full runs only: `tools/ci_tables.sh` with the tables of `tools/get_syzygy.sh` (kept in the Actions cache) |

A full run (the release workflow, the weekly run, or a manual run with `full`) adds the long variants of `ci_invariants.sh`, the
tests of the tuner, the `tables` job and the tablebase checks of the Windows job. The same checks run by hand:

```sh
sh tools/ci_invariants.sh [--full] [--part P]       # about 75 minutes on two cores for all parts
sh tools/get_syzygy.sh /path/to/syzygy              # 939 MB, once; kept files are only checked
sh tools/ci_tables.sh /path/to/syzygy [--full]
```

## Releasing

### check_version.sh

```sh
sh tools/check_version.sh 1.3
```

Checks that the UCI `id name`, the console banner, the Windows version resource (`build/zeval.rc`) and the manifest all
carry the given `MAJOR.MINOR` version.

- Every place that differs is listed as `WRONG`.
- Exit code: 0 when everything agrees, 1 when a place differs, 2 for wrong usage.

### package_release.sh

```sh
sh tools/package_release.sh 1.3 [OUTDIR]          # OUTDIR default: release/
```

| Output | Content |
|---|---|
| `zeval-VERSION-windows-x64.zip` | `zeval.exe`, README, LICENSE, CREDITS |
| `zeval-VERSION-linux-x64.tar.gz` | `zeval`, README, LICENSE, CREDITS |
| `zeval-VERSION-testkit-windows.zip` | the test builds and candidate builds, to be unpacked into a checkout of the same tag |
| `SHA256SUMS.txt` | checksums of the archives and of both engine binaries |

- The version must match the engine's identity: the script runs `check_version.sh` first.
- A full run builds the release engine, the four test builds and every candidate (in parallel, see `build_candidates.sh`).
  It takes about 15 to 30 minutes.
- The release workflow (`.github/workflows/release.yml`) runs when a version tag on `main` is pushed: it checks the tag, runs the
  full CI and this script, checks the packaged engines on Linux and Windows, and only then publishes the release. A manual run
  rehearses every step but the publication.

### lint_scripts.sh

```sh
sh tools/lint_scripts.sh            # report
sh tools/lint_scripts.sh --fix      # repair line endings and file modes, then run it again: it must print CLEAN
```

A static check that runs no engine. It checks three things:

- **Syntax.** Every Python script must parse, and every shell script must pass `sh -n`.
- **Line endings.** Python and shell scripts must use LF. `.bat` files must use CRLF, because cmd.exe can misread labels
  in a batch file with LF endings.
- **File modes.** Every file under `tests/`, `tools/`, `tactics/`, `tuner/` and `candidates/` must be readable by
  everyone.

`--fix` repairs line endings and file modes. Syntax errors are only reported.

- Exit code 0 means clean, 1 means a problem remains.
- Line endings and file modes do not survive a text patch, so run the check before packaging. CI also runs it on every
  push.

## Generated tables

### gen_magics.c

```sh
cc -O2 -o gen_magics tools/gen_magics.c
./gen_magics | cmp - src/p2b_bb_data.inc          # check: no output = identical
./gen_magics > src/p2b_bb_data.inc                # regenerate
```

Generates the fancy magic bitboard tables of the bitboard build: per square a mask, a magic number, an offset into one
shared attack table and a shift. The search for magics uses a fixed seed, so the output is byte for byte the shipped
file. GCC or Clang is required. On Windows, stdout is switched to binary mode so that `>` does not write CRLF.

Run it only when the magic scheme or the record layout changes, or to check the shipped file.

### gen_pairs.py

```sh
python3 tools/gen_pairs.py tuner/weights/pairs.f64 1 --pct 100 --write src/eval.asm
```

Replaces the block between `;;PAIRS-BEGIN` and `;;PAIRS-END` in `src/eval.asm` (`pairs_pf`) with fitted weights (float64),
divided by the second argument (units of the fit per centipawn; 1 for the files of `tuner/weights/`), scaled by `--pct` and rounded.
The command above writes the shipped table. Without `--write` the block is printed.

### gen_kzone.py

```sh
python3 tools/gen_kzone.py tuner/weights/kzone.f64 --pct 100 --write src/eval.asm
```

Replaces the block between `;;KZONE-BEGIN` and `;;KZONE-END` in `src/eval.asm` (`kzone_pf`) with fitted weights (float64,
centipawns), scaled by `--pct` and rounded. The command above writes the shipped table. Without `--write` the block is printed.

### gen_kpk.py

```sh
python3 tools/gen_kpk.py --check       # compare with src/eval.asm: exit code 0 = identical
python3 tools/gen_kpk.py               # print the table (the lines between kpk_bb: and kpk_bb_end: in src/eval.asm)
```

Builds the king + pawn vs king bitbase by retrograde analysis: one bit per position, set when the pawn side wins. The
endgame evaluation uses it. The index layout is described at the top of the script.

## Tuning and calibration

### spsa.py

SPSA tuning of the numeric `T<n>` options of a `-DTUNE` build. These options cover:

- the search margins,
- the evaluation constants,
- the endgame scale constants,
- the history and move ordering constants,
- the time curve.

The full list is `tune_def` in `src/p5_main.asm`. The piece-square tables and evaluation weights are tuned with the
[tuner](../tuner/README.md), not with SPSA.

```sh
sh tests/build1.sh zeval_tune -DTUNE                         # a single-thread -DTUNE build (Linux)
python3 tools/spsa.py zeval_tune --param T0=68,20,30,200 --param T4=94,25,0,250 \
        --iters 5000 --pairs 2 --tc 5+0.05 --out spsa.json
```

- **`--param Tn=start,c[,min,max]`** gives the start value, the perturbation size and optional bounds. `c` is the size at the first
  iteration (at least 0.5) and falls to c / iters^0.101 at the last one, which should be about 10 to 15 % of the value: for 10,000
  iterations give 2.5 times that. The run prints both. With smaller steps the difference between the two sides drowns in the noise of the games. The options are integers: both sides of a pair are rounded with one
  random number, so constants of a few units (T62, T63, T74 .. T77) can be tuned too.
- **Start-up check.** Before any games, the script verifies that the build uses every parameter: a `-DTUNE` build declares
  as options `T<n>` only the slots its code uses, so a parameter whose switch is off is refused. A depth-9 search of four positions
  is then run with `start - c` and `start + c`; when it does not change, the script prints a note and goes on, because many
  parameters act only in some positions (endgames, rare thresholds) or in deeper searches. `--no-check` skips the check.
- **Workers.** Each of the `--workers` processes (default: one per logical processor) plays one game pair after the other, every pair with
  its own perturbation, and never waits for the others. `--pairs` sets only the schedule (an iteration is `--pairs` pairs).
- **Games** use the openings and rules of `tests/match.py`; `--book`, `--epd` and `--no-adj` work as there. A game is won at a score of
  `--win-cp` 400 for 6 plies (`match.py`: 700). `--opt "Hash=16"` sets UCI options for both sides.
- **Which mode to use:**
  - Use `--no-adj` for evaluation constants, so that adjudication by the engine's own score does not bias them.
  - Use `--tc` for time-management parameters; they are refused with `--movetime`.
- **Results** are saved to `--out` every 30 seconds, at the end and on Ctrl-C. `--resume` (with the same arguments) continues a stopped run;
  the pairs that were running are played again. It warns when the engine is another build.
- **The result** includes the mean over the last iterations (`--avg-last`), which is less noisy than the final point.

Tune the constants that act together in one run, each with a clear effect at the time control of the run; section 4 of
[docs/README.md](../docs/README.md) lists the groups. A few thousand games only move them coarsely; real runs use tens
of thousands. Verify every result with an SPRT, for example
`python3 tests/match.py zeval_tune zeval_tune --optA "T0=84;T4=112"`.

### tune_group.py / tune.bat

Runs `spsa.py` or `tests/match.py` for one group of options. Under Windows:

```bat
tune.bat                                    list the groups
tune.bat build                              build zeval_tune.exe ("x64 Native Tools Command Prompt", nasm on PATH)
tune.bat build "-DTM_EFFORT=2"              the same with a switch set (in quotes)
tune.bat search --workers 10                start
tune.bat search --workers 12 --resume       go on after Ctrl+C, also with another number of workers
tune.bat ply --only T2,T6                   matches of these options only
tune.bat search --only T93-T101             SPSA of a part of the group, with a result file of its own
tune.bat time --show                        print the command without running it
```

Linux: `sh tests/build1.sh zeval_tune -DTUNE`, then `python3 tools/tune_group.py GROUP ...`.

| Group | Options | Run |
|---|---|---|
| `search` | the 37 continuous search constants | SPSA, 5+0.05, 10,000 iterations (40,000 games) |
| `time` | T12 .. T16, T80 .. T84 (a build with `TM_EFFORT` 2: T103, T104 instead of T15) | SPSA, 10+0.1, 5,000 iterations (20,000 games) |
| `movestogo` | T91 | SPSA, 40 moves in 10 s, 2,000 iterations (8,000 games) |
| `ply` | T2, T6, T61, T62, T63, T74, T75, T77, T79, T102 | matches at 10+0.1: one below and one above the default, SPRT [0, 4], at most 20,000 games each |
| `qsee` | T90 | matches at 10+0.1: 15 and 100 against the default |
| `eval` | T40 .. T57, T87, T88 | no games: names the [tuner](../tuner/README.md) |

- **Start values** are the defaults of the build, so build it again after a change of the source. The steps and bounds are in `GROUPS` of the
  script; `--start FILE` takes the start values from the result of an earlier run instead; `tests/t_spsa.py` checks that every option is in one group.
- **Results** go to `results/`. An SPSA run does not overwrite the file of an earlier one: move it away or give `--out`. A match goes on from its
  state file with the same command; another build or time control has a file of its own.
- **Workers:** by default `search` leaves two logical processors free, the groups at 10+0.1 use half of them.
- Other arguments go to `spsa.py` or `match.py` and win over the settings of the group.

### tb_calibrate.py

```sh
python3 tools/tb_calibrate.py --tb /path/to/syzygy --engine dist/zeval [--engine other_build] \
        [--classes KRvKB,KRvKN,KRPvKR] [--n 400] [--seed 1] [--nodes 0]
```

Draws random quiet positions of each material class and labels them with the Syzygy WDL tables. Cursed wins and blessed
losses count as draws, because the engine plays under the fifty-move rule. For each class it reports how well the static
evaluation separates decisive from drawn positions:

- the AUC,
- the share of decisive positions with the right sign,
- the |eval| of drawn positions.

`--nodes N` adds a shallow search score. The same seed gives the same positions for every engine, so two builds can be
compared side by side. `--dry-run` runs without tablebases and prints only the engine's score distribution.

The positions are random, not taken from games. Read the result as "does the evaluation understand this class", not as
a strength figure. The files needed (3 to 5 pieces) take about 1 GB.
