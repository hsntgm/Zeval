# Search and evaluation reference

This document maps every build switch and every tunable constant of the search and the evaluation. For each one it gives the default
value and the current test status. The source is the authority: the switches are defined and described in the headers of
`src/p1_data.asm` (search) and `src/eval.asm` (evaluation).

## Conventions

**Build switches** are assembler defines that select code at build time:

```sh
NASMFLAGS="-DSING=0 -DEV_SPACE=1" sh build/build.sh       # Linux
set NASMFLAGS=-DSING=0 -DEV_SPACE=1 & build\build.bat     # Windows
```

**Tunable constants** are immediates in the release build. A `-DTUNE` build reads them from the UCI options `T0` .. `T104`, which is
what `tools/spsa.py` and `tests/match.py --optA "T0=90"` use. Its `uci` answer declares only the options its code uses: a constant behind a
switch that is off is not offered. In the tables below, the `T` column gives the option index.

**Status values:**

| Status | Meaning |
|---|---|
| Default | On in the release build. |
| Retest | Off. The evidence is weak or comes only from very short time controls; it needs an SPRT at a long time control. |
| Borderline | Off. The results are close to zero; it is a candidate for a package test or a retune. |
| Low priority | Off. No proof either way: only a 300-game screen, or a long run close to zero. |
| Closed | Off. Clearly negative, or no signal in the data. Do not retest without a new idea. |
| Speed | Does not change the search tree; it is measured with `tests/bench_ab.py` or `tests/prune_ab.py ttd`, not in games. |
| Diagnostic | For analysis and test builds only. |

**Results** are self-play Elo against the default build of the time, with Threads 1 unless noted. They are written as
`Elo ± 95 % interval (games, time control)`, where `20 ms` means 20 ms per move. Results from 200 games at 20 ms are
screening only. A result needs about 1,000 games to resolve ±14 Elo, and changes of a few Elo need several thousand games.

**Candidate builds** in `candidates/FLAGS.txt` change one thing against the default, and `sprt_candidate.bat NAME` tests them:

| Prefix | Meaning |
|---|---|
| `A` | search ablations |
| `X` | ablations or parameter changes |
| `E` | evaluation candidates (`E0` = material and PST only) |
| `M` | multi-thread |
| `S` | speed |

Evaluation candidates keep a fixed number, `E1` .. `E44`. The next free number is `E45`.

---

## 1. Search

### 1.1 Core (always on)

| Component | Implementation | Constants |
|---|---|---|
| Iterative deepening | Main thread drives iterations; Lazy SMP helpers search the same root | Threads 1 .. 64 |
| Aspiration windows | From depth 5; the step doubles after each fail, full window once it exceeds 400 cp; after a fail high the root searches one ply shallower, after a fail low beta moves to the middle of the window | `ASP_W` 13 cp (T73), `ASP_RD` 1 |
| Principal variation search | Null-window search of the later moves, re-search on fail-high | |
| Transposition table | Lock-free (key XOR data), 16-byte entries in 2-entry buckets, 6-bit age, depth / age replacement; an entry of the same position more than 3 plies deeper stays, whatever its age, and takes the new best move; also probed in quiescence | Hash 32 MB default, `TT_KEEP` 1 |
| Static eval in the TT | Stored with the entry and reused on a hit (`EVCACHE`) | |
| Mate distance pruning | At every node except the root | |
| Check extension | A node in check is searched one ply deeper: the root, and after a check at a parent depth > 9 | `CHKX` 2, `CHKX_D` 9 |
| Internal iterative reduction | Without a TT move: depth − 1 from depth `IIR_D` | `IIR_D` 4 (T77) |
| Quiescence search | Captures and promotions with SEE ≥ −36; after the first 2 moves only promotions, recaptures and checks; in check the evasions, the quiet ones only until one evasion avoids a decided loss; stand pat, the TT score when its bound allows it | `QS_SEEM` 36 (T90), `QS_TTSP`, `QS_MCP` (`QS_MCN` 2), `QS_EVQ` |
| Delta pruning | Skip a capture when static eval + victim (+800 for a promotion) + margin ≤ alpha | `DELTA_M` 246 (T58) |
| Late move pruning | Late quiet moves of non-PV nodes; move count (d² + `LMP_B`) ± a quarter, depending on improving | `LMP_B` 4 (T76), up to depth `PR_MAXD` 6 (T74) |
| Futility pruning | eval + 94 + 98 · d ≤ alpha, on the LMR-reduced depth | `FUT_B` 94 (T4), `FUT_M` 98 (T5) |
| SEE pruning | Non-PV, not in check: a capture with SEE < −20 · d² (d ≤ 6); a quiet move that gives no check with SEE < −9 · lmrDepth² (lmrDepth = the depth after the late move reduction, no depth limit), not when the side to move has only pawns | `SEE_CM` 20 (T64), `SEE_QA` 9 (T89) |
| Reverse futility pruning | Non-PV, not in check: eval − (68 · d − 39 · improving) ≥ beta | `RFP_M` 68 (T0), `RFP_IMP` 39 (T1), up to depth `RFP_MAXD` 6 (T75) |
| Null move pruning | Non-PV, not in check, depth ≥ 3, eval ≥ beta, non-pawn material; R = `NMP_RB` + d/4 + min(599, eval − beta)/`NMP_EDIV` | `NMP_RB` 3 (T2), `NMP_EDIV` 145 (T3) |
| Late move reductions | Table R = 0.788 + log2(d) · log2(m) · 0.194, from move `LMR_MINM` 4; modified by the LMR switches below | `LMR_TB` 788 (T71), `LMR_TF` 1940 (T72) |
| Move ordering | TT move, queen promotions, good captures (MVV-LVA + capture history), 2 killers, quiet moves (butterfly history + continuation history), under-promotions, bad captures (scores: the table below); generated in stages, each only when the stage before it ends without a cutoff | `STAGED` 1 |
| Quiet history | Butterfly table [side][from attacked][to attacked][from][to] (`QT_HIST`; attacked by the side not to move); bonus min(18 · d², 1389), gravity, ±16000 | `HIST_BA` 18 (T67), `HIST_BMAX` 1389 (T68) |
| Draw detection | Repetition, fifty-move rule (also in quiescence), insufficient material; a checkmate on the 100th half-move still counts as mate; the en passant square is part of the position only when a capture there is legal; a node below alpha 0 that can repeat an earlier position with one move is searched with alpha 0 | `R50MATE` 1 (0 = every node at half-move clock 100 is a draw), `CYCLE` 1 |


**Move ordering scores** (`score_moves`; the constants and their assembler checks are in `src/p1_data.asm`, the defaults `CONTHIST` 1,
`CAPHIST` 2, `SEE_BADLAST` 1; MVV-LVA = victim · `CAP_MVW` (16) − attacker with the piece values of section 1.3, 700 .. 14,400):

| Class | Score | Constant |
|---|---|---|
| TT move | 0x40000000 | `ORD_TT` |
| Queen promotion without a capture | 0x1100000 | `ORD_QPROMO` |
| Good capture (a queen promotion that captures, en passant included) | 0x1000000 + MVV-LVA + capture history (±8000) | `ORD_GOOD`; `ORD_GOODLO` .. `ORD_GOODHI` |
| Killers | 0x800000, 0x7FFFFF | `ORD_KILL1`, `ORD_KILL2` |
| Quiet move | 2 · butterfly history + continuation rows of plies 1 and 2, within ±64,000 (`PAWN_HIST` 1: + the pawn history entry, ±80,000; `CONTHIST` 0: butterfly history, ±16,000); + `ORD_CHK` for a direct check, which raises the bound by `ORD_CHK` | `ORD_QMAX` |
| Under-promotion, with or without a capture | −70,000 (`PAWN_HIST` 1: −90,000; `CONTHIST` 0: −50,000); − `ORD_CHK` | `ORD_UNDER` |
| Bad capture | −0x40000 + MVV-LVA + capture history, at most −239,744 (`SEE_BADLAST` 0: 0x200000 + ..., between the quiet moves and the killers) | `ORD_BAD`; `ORD_BADLO` .. `ORD_BADHI` |

Readers of the classes: `LMR_HIST` takes a score with |score| < `ORD_QBAND` (65,000; `PAWN_HIST` 1: 81,000; `CONTHIST` 0: 20,000; each + `ORD_CHK`) for a quiet move ordered by its
history, and `CH_PRUNE` a quiet score above it for a killer or the TT move; `LMR_BADCAP` and `ORDSTAT` count a score of at most `ORD_BADLIM`
(−200,000) as a bad capture (only `SEE_BADLAST` 1 puts them there; `LMR_BADCAP` needs it), `ORDSTAT` a score from `ORD_GOODLO` as a good capture;
the staged picker keeps the scores of `ORD_KILL1` and above in stage 2. A build whose classes overlap stops with an assembler error, so a new
term of the quiet score raises `ORD_QMAX`; `BANDVERIFY` (section 3) checks every score against its class in the search.

### 1.2 Search switches

**Pruning and node-level decisions**

| Switch | Default | What it does | Status | Evidence |
|---|---|---|---|---|
| `RAZOR` | 1 | Razoring at depth ≤ 3: eval + `RAZOR_B` + `RAZOR_M` · d² < alpha → qsearch result | Default | +23.2 ± 29.5 alone (300, 30 ms); pruning group +20.9 ± 36 (200, 30 ms) |
| `RAZOR_SQ` | 1 | Razor margin grows with d² (0 = linear in d) | Default | quadratic +23.2 ± 29.5, linear +33.7 ± 27.1 (300 each, 30 ms), neither significant |
| `RAZOR_MATE` | 1 | No razoring when alpha is a mate score (the mirror of the beta guard of reverse futility) | Default | 120 positions with a brute-force mate distance (mate ≤ 4, depth 20): exact distance 90 → 104, 1.6 % fewer nodes; tactics suites: same solutions, a shorter mate in 12 of 94 mate scores, a longer one in 1; golden identical except the 2 positions that already score a mate |
| `SEEKM` | 0 | After a completed iteration with \|score\| ≥ `SEEKM_T` (5000: a mate, a tablebase win or a won class value of the special evaluations) the next iteration of that thread does no razoring and no reverse futility, so a quiet mating move is not cut off; a root below the threshold searches the same tree | Retest | candidate `S7_SEEKM`. Alone: +0.3 ± 11.9 (1000 games, 10+0.1, no decision); on together with `ROOT_INFO`: −16.8 ± 13.4 (620 games), so both are off, to be retested one at a time. `tests/t_matedist.py`, shortest mate at depth 6: 84.8 % → 98.3 % |
| `RFP_EXT` | 1 | Reverse futility only without a TT move or with a capture or queen promotion TT move; returns (`RFP_BB` · beta + (1024 − `RFP_BB`) · eval) / 1024 | Default | same group |
| `FUT_LMRD` | 1 | Futility pruning on the LMR-reduced depth | Default | same group |
| `NMP_TTG` | 1 | No null move when the TT already proves score < beta | Default | same group |
| `TTCUT_COND` | 1 | A TT cutoff needs cutNode == (ttScore ≥ beta) or depth > 4 | Default | same group |
| `EVAL_TT` | 1 | Eval used by pruning = TT score when its bound allows it | Default | +56.1 ± 35 alone (200, 30 ms) |
| `NMP_CUT` | 1 | Null move only at expected cut nodes | Default | +10.4 ± 35 alone (200, 30 ms) |
| `SEE_PC` | 1 | Prune captures with SEE < −`SEE_CM` · d² (non-PV, not in check, depth ≤ `SEE_MAXD` 6) | Default | the SEE group against no SEE: +41.7 ± 31 (310, 40 ms) |
| `SEE_QS` | 1 | Quiescence skips captures with SEE < −`QS_SEEM` (not in check) | Default | SEE group (with the limit 0) |
| `CH_PRUNE` | 1 | Prune late quiet moves with continuation history < −`CH_PM` · d at depth ≤ `CH_PD` | Default | part of continuation history; ablation `X6_CHNOPRUNE` |
| `TT_R50` | 1 | A decided score from the TT (a mate; with `SYZYGY` a tablebase score) is used only when the node's fifty-move counter leaves room for it: halfm + plies to the mate ≤ 100 (99 without `R50MATE`), halfm + plies to the tablebase position ≤ 100; otherwise no cutoff and no TT score, as on a miss (the TT move still orders). In the search and the quiescence search; off with `DEV8SEARCH`. Ablation `X25_noTTR50` | Default | +2.4 ± 11.8 (1020, 10+0.1, normal book, SPRT [−3, 1] stopped at LLR +0.37); every golden reference identical with it on (no change below that counter); with tables, no false tablebase loss at high counters (2 of 39 decided scores wrong without it, by a search to the end of the counter); `tests/t_ttr50.py` |
| `TT_KEEP` | 1 | 1: `tt_store` on an entry of the same position: an exact score always replaces it, another score unless the entry is more than 3 plies deeper, whatever its age; a deeper entry takes the new best move and the age of the search. 0: an entry of an older search is always replaced, a deeper one stays unchanged. 0 with `DEV8SEARCH` | Default | with `CYCLE` over `SE_DBL` 20: +2.2 ± 11.0 (1110, 10+0.1, stopped by hand); ablation `X37_NOTTKEEP`; candidate: +7.8 ± 11.4 (2000, 25,000 nodes); acts when the table is full |
| `ASP_RD` | 1 | 1: the root search after a fail high is one ply shallower per fail high (not for a decided score); a fail low also pulls beta to the middle of the window and goes back to the full depth. 0 with `DEV8SEARCH` | Default | over `SE_DBL` 20, `CYCLE` 1 and `TT_KEEP` 1: +5.3 ± 13.8 (660, 10+0.1, stopped by hand); ablation `X38_NOASPRD`; candidate: +6.9 ± 11.7 (2000, 25,000 nodes); nodes to depth 13 −22 %, the same nodes per second |
| `IIR_CUT` | 0 | IIR only at PV / cut nodes and depth ≥ `IIR_MIND` | Closed | −31.4 ± 33 (200, 30 ms); a full ply shallower at equal time; `IIR_MIND` 4: −14.4 ± 8.4 (1960, 10+0.1, SPRT [−3, +1] H0) |
| `IIR_HIT` | 0 | IIR at a node without a TT entry (0: without a TT move) | Closed | with `IIR_TTD` and `IIR_D` 3: −5.0 ± 5.8 (3910, 10+0.1, SPRT [−3, +1] stopped by hand at LLR −1.83). The combination reduces 35 % of the all-nodes of depth ≥ 6 (the default: 75 %) and 50 % of the cut nodes (41 %); at depth 13 nodes +24.6 %, CPU time +27.6 %, at equal time 0.9 plies shallower (mean depth 20.9 → 20.0). Its tactics gain (1000 ms: 801 → 820 of 1146, p = 0.07; 500,000 nodes: 702 → 725) does not carry over to games |
| `IIR_TTD` | 0 | IIR also when the TT entry is more than `IIR_TTDO` plies shallower than the node | Closed | tested only together with `IIR_HIT` (see there); `tests/t_iirtt.py` (`TTDPOISON`) |
| `NMP_VER` | 0 | Verification search at depth ≥ `NMP_VERD` (14) | Closed | not measured alone; no gain seen in any group |
| `SEE_PQ` | 2 | Drop a quiet move (not a check) whose SEE is below a margin. 1: −`SEE_QM` · d at d ≤ `SEE_MAXD`. 2: −`SEE_QA` · lmrDepth² (lmrDepth = the depth after the late move reduction, no depth limit); with `SEE_QNPM` only when the side to move has a piece besides pawns. 0 with `DEV8SEARCH`. Ablation `X26_noSEEPQ` | 1: Closed; 2: Default | 2: +9.5 ± 11.0 (1210 games, 10+0.1, SPRT [0, 4] without a decision); CPU time to depth −6 .. −21 % (positions 41–60); pawn endings and tactics unchanged. 1: no gain (control `X27_SEEPQ1`) |
| `SEE_PQD` | 1 | With `SEE_PQ` 2: the SEE test only for a quiet move that LMP and futility keep (pre-make pruning) | Speed | same tree (depth 10, 60 positions); depth 13: CPU time −11.0 % against −5.1 % without it (one session) |
| `QS_SEEM` | 36 | Quiescence searches a capture whose SEE is at least −`QS_SEEM` cp (0: only a capture that loses nothing); with `QSSEE` the mark of `score_moves` is set only for a threshold ≤ −`QS_SEEM`. T90 in a `-DTUNE` build. 0 with `DEV8SEARCH`; ablation of both: `X28_noQS` | Default | with `QS_TTSP`: +3.8 ± 6.5 (3600 games, 10+0.1, SPRT [0, 4] without a decision); tactics at 1 s 812 against 800 of 1146; the same tree with `QSSEE`, `CAPIDX`, `PREPRUNE`, `SEE_PQD` off and with `TUNE` |
| `QS_TTSP` | 1 | Quiescence stand pat from the table: an undecided score of the node's TT entry replaces the static eval as the stand-pat value when its bound allows it (a lower bound above the eval, an upper bound below it); delta pruning keeps the static eval. 0 with `DEV8SEARCH` | Default | with `QS_SEEM` 36: see that row; tablebase search checks pass; pawn endings show no loss in either direction |
| `QS_EVSEE` | 0 | Quiescence in check skips an evasion (quiet or capture) with SEE < −`QS_SEEM` once one evasion avoids a decided loss | Low priority | candidate `X34_QSEVSEE`; SPRT [0, 4] at 10+0.1, with `CHKX` 0: −1.1 ± 11.5 (1240, LLR −0.36, stopped by hand); 60,000 nodes per move: +5.2 ± 13.7 (1140); CPU time to depth 13 −4 % (positions 41–60); with `CHKX` 2, the default since: +1.1 % (all 60), and quiescence in check is 3.6 % of the nodes against 1.5 % with `CHKX` 0 (depth 9) |
| `QS_EVQ` | 1 | Quiescence in check skips a quiet evasion (no capture, en passant or queen promotion) once one evasion avoids a decided loss, the gate of `QS_EVSEE`; the capture evasions are all searched (with `QS_EVSEE` 1 they keep its SEE test). 0 with `DEV8SEARCH` | Default | together with `QS_MCP`: +4.0 ± 11.8 (960, 10+0.1, SPRT [−3, +1] stopped by hand at LLR +0.55) and +5.7 ± 10.2 against the default with `QT_HIST` (1280, 10+0.1, SPRT [0, 4] undecided at LLR +0.55), about +5 ± 8 over the 2240 games; tactics at 1000 ms with `QS_MCP`: 799 → 806 of 1146, WAC 288 → 293 (p = 0.06), positions whose solution gives check 67.8 → 72.9 %; on by default for the tactics gain with no sign of a loss in games; alone +0.4 ± 11.8 (960, SPRT [0, 4] stopped by hand); ablation `X41_NOQSEVQ`; 60 positions: quiescence in check is 3.6 % of the nodes at depth 9 (1.5 % with `CHKX` 0) and 3.8 % at depth 13, the quiet evasions after the gate 5.2 % (depth 13), and 4.9 % of them fail high; CPU time to depth 13 −3.8 %; tactics at 1000 ms 480 → 484 of 646 (p = 0.70), WAC at 200 ms 275 → 283 (p = 0.02); with `QS_EVSEE` (SEE on the capture evasions as well) WAC 278 and no time gain; `tests/t_evq.py` |
| `QS_MCP` | 1 | Quiescence not in check: a move picked after the first `QS_MCN` of the node (every pick counts, also a pruned or illegal one) is searched only when it is a promotion, a recapture on the square of the previous move, or a check; the check is known after the make, and a searched move passes it to the child as its in-check hint. 0 with `DEV8SEARCH` | Default | with `QS_EVQ`: see that row; alone −0.7 ± 11.4 (1030, SPRT [0, 4] stopped by hand); ablation `X42_NOQSMCP`; 60 positions, depth 11: such late moves hold 3.4 % of the nodes and 6.5 % of them fail high (the exempt ones 1.7 % and 21 %); depth 13: nodes +1.7 %, CPU time +2.7 % (7 runs); WAC at 200 ms 277 → 281 (p = 0.12); `tests/t_qsmcp.py` |
| `PROBCUT` | 0 | ProbCut: captures searched against beta + `PC_M` at depth − `PC_R` | Closed | −13.2 ± 19.6 (500, 3+0.03); the cuts are already found by null move and RFP |

**Reductions**

| Switch | Default | What it does | Status | Evidence |
|---|---|---|---|---|
| `LMR_CUT` | 1 | R + `LMR_CUTP` at cut nodes | Default | LMR group: +31.4 ± 35 (200, 30 ms) |
| `LMR_IMPR` | 1 | R + 1 when not improving (2: also R − 1 when improving) | Default (1) | value 2 never accepted |
| `LMR_HIST` | 1 | R ∓ 1 for quiet history beyond ±`LMR_HT` | Default | LMR group |
| `LMR_TTC` | 1 | R + 1 when the TT move is a capture or a queen promotion | Default | LMR group |
| `LMR_RES` | 1 | After a reduced fail-high: re-search 1 ply deeper or shallower depending on the margin | Default | LMR group |
| `LMR_MINM` | 4 | First reduced move number (3 = one move earlier) | Default (4) | 3 was not part of the accepted LMR group |
| `CH_LMR` | 0 | LMR history step on the whole ordering score instead of the butterfly history | Closed | −14.3 |
| `LMR_BADCAP` | 0 | Reduce bad captures like quiet moves (needs `SEE_BADLAST` 1, which sorts them behind the quiet moves) | Closed | −5.6 ± 19.7 (500, 3+0.03) |
| `CAP_LMR` | 0 | Reduce late captures with capture history < `CAP_LMRT` | Closed | −1.4 ± 18.0 (500, 3+0.03) |
| `LMP_SF` | 0 | Late move count 3 + d², halved when not improving | Borderline | +3.5 ± 13.1, 12.6 % fewer nodes; with wider pruning depths +2.1 ± 13.3 |
| `PR_PV` | 0 | The pruning in the move loop (LMP, futility, `CH_PRUNE`, `CHP_LD`, `SEE_PC`, `SEE_PQ`) also acts in PV nodes, never at the root | Retest | with the other two and `PR_MAXD` 12 (candidate `X56_PRWIDE`): +18.8 ± 20.0 (500 games, 160,000 nodes a move), +5.6 ± 11.1 (1000, 5+0.05), +13.5 ± 12.4 (800, 10+0.1, SPRT [−3, +1] still running) |
| `CHP_LD` | 0 | n > 0: drop a quiet move (no check, no killer) at lmrDepth < n when its continuation history one ply back and the one two plies back are both negative; needs `CONTHIST` | Retest | see `PR_PV`; 4 alone: +1.7 ± 22.7 (400, 160,000 nodes) |
| `SEE_CL` | 0 | n > 0: `SEE_PC` drops a capture with SEE < −n · d at every depth, instead of −`SEE_CM` · d² up to `SEE_MAXD` | Retest | see `PR_PV` (93) |

**Extensions**

| Switch | Default | What it does | Status | Evidence |
|---|---|---|---|---|
| `SING` | 2 | Singular extension of the TT move with multi-cut: exclusion search at (d − 1)/2 against ttScore − `SE_M` · d (1 = test runs, result unused) | Default | +16.7 ± 12.3 (1184, 5+0.05) |
| `SE_MC` | 1 | Multi-cut part of `SING` 2 | Diagnostic | without it the tactical loss of `SING` grows |
| `NEG_EXT` | 0 | Negative extension of a TT move that is neither singular nor multi-cut (2: also at expected cut nodes) | Closed | −2.7 ± 11.7 (1310), −4.3 ± 17.0 (650), 3+0.03 |
| `CHK_EXT` | 0 | Extra extension of checking moves (1 safe checks, 2 all) | Closed | −72.7 ± 46 (160, 40 ms) |
| `CHKX` / `CHKX_D` | 2 / 9 | Which checks give the node in check its extra ply. 0: every check. 1: SEE ≥ 0, or another piece than the moved one gives the check. 2: every check at a parent depth > `CHKX_D`. A check without the ply is still exempt from pruning and reduction; the root in check keeps the ply. Needs `INCHKHINT` 1; 0 with `DEV8SEARCH` | 2: Default; 1: Retest | 2 against 0: SPRT [0, 4] at 10+0.1: +6.9 ± 5.0 (5410, LLR +2.93 of +2.94, stopped by hand); CPU time to depth 13 −21 % (positions 41–60); ablation `X32_NOCHKX`. 1 against 0 (candidate `X31_CHKX1`): +9.7 ± 15.0 (1000, 60,000 nodes) |
| `SE_NOSP` | 0 | 1: no razoring and no reverse futility in the exclusion search of `SING` | Low priority | candidate `X33_SENOSP`; +2.7 ± 21.2 (390, 60,000 nodes); same node count within 1 % at depth 13; tactics 802 against 803 |
| `SE_DBL` / `SE_DBLN` | 6 / 6 | Two plies instead of one for a singular TT move whose exclusion search fails more than `SE_DBL` cp below singularBeta, at a non-PV node, at most `SE_DBLN` times on a path (0: off). 0 with `DEV8SEARCH` and without `SING` 2 | Default | with `SE_DBL` 20: SPRT [0, 4] at 10+0.1: +13.1 ± 7.5 (2316, H1); with `CYCLE`, `TT_KEEP` and `ASP_RD`: +17.6 ± 8.9 (1658, H1); ablation `X35_NOSEDBL`, all four `X39_NOFOUR`; candidate: +21.7 ± 11.2 (2000, 25,000 nodes); +4.8 % nodes at depth 13; 6 from the SPSA of section 1.3 |
| `CYCLE` | 1 | 1: a node below alpha 0 that can repeat an earlier position with one move is worth at least a draw: alpha = 0 (`has_cycle`, a cuckoo table of the reversible moves, 96 KiB). 0 with `DEV8SEARCH` | Default | with `TT_KEEP` over `SE_DBL` 20: +2.2 ± 11.0 (1110, 10+0.1, stopped by hand); ablation `X36_NOCYCLE`; candidate: +11.6 ± 11.1 (2000, 25,000 nodes) |
| `REP_NULL` | 0 | 1: the repetition scan of `isdraw` stops at a null move, as `has_cycle` does. 0: a position that equals an earlier one only because a side passed counts as a repetition too | Candidate | candidate `X52_REPNULL`; no game result. 600 positions of self-play games with their move history at depth 13: the tree changes in 14 % with more than 20 pieces, 42 % with 11 to 20 and 63 % with 10 or fewer, its size stays the same (−0.3 ± 0.4 %, +1.2 ± 1.2 %, −2.8 ± 3.4 %). Of 51 changed scores at depth 11 a search to depth 17 agrees with either side equally often |

**Move ordering and history**

| Switch | Default | What it does | Status | Evidence |
|---|---|---|---|---|
| `SEE_ORD` | 1 | Good / bad capture split by SEE | Default | SEE group |
| `SEE_BADLAST` | 1 | Bad captures after the quiet moves | Default | SEE group |
| `CONTHIST` | 1 | Continuation history, 1 and 2 plies back, in ordering and in `CH_PRUNE` | Default | +9.1 ± 11.9 (1600, 60 ms); ablation `X5_NOCONTHIST` |
| `QT_HIST` | 1 | Butterfly history split by threats: `histtab[side][from attacked][to attacked][from][to]`, "attacked" = attacked by the side not to move (every piece, the king included) in the position of the move; every read and write takes the entry of the move's class (ordering, `LMR_HIST`, the cutoff, `B2_TTH`, `B2_BEST`, `EVALDIFF_HIST`). Needs `BB` 1; 0 with `DEV8SEARCH` | Default | +8.6 ± 7.0 (2542, 10+0.1, SPRT [−3, +1] H1); ablation `X45_NOQTHIST`; self-play from 8 openings at 300,000 nodes per move, the history kept over the game: quiet cutoffs on quiet ranks 1–3 86.8 → 89.4 %, rank 9+ 4.0 → 2.7 %, the history at the `LMR_HIST` step keeps the scale of the old one (R + 1 at 65.5 % against 64.6 %, so `LMR_HT` stays); from an empty table it is 0.80 of the old one and the 60 golden positions at depth 8 take 4.2 % more nodes; 1.2 % more instructions per node, the same nodes per second; tactics at 500,000 nodes 702 → 705 of 1146 (z 0.3); `tests/t_qthist.py` |
| `PAWN_HIST` | 0 | Quiet history by pawn structure (needs `CONTHIST`; off with `BB` 0): per thread unit `phtab[2^PH_BITS buckets][piece][to]`, the bucket from a hash of both pawn bitboards; a quiet move is ordered by 2 · butterfly history + the two continuation rows + its `phtab` entry (`ORD_QMAX` 80,000); wherever the butterfly history gets a quiet update (the cutoff and its malus, `B2_TTH`, `B2_BEST`; not `EVALDIFF_HIST`) the entry gets the same bonus, with the gravity and bounds of the continuation rows | Closed | candidate `X46_PAWNHIST`: −6.7 ± 6.7 (2796, 10+0.1, SPRT [0, 4] H0). No gain in Elo; may be looked at again later. Self-play from 24 openings at 200,000 nodes per move, the tables kept over the game, two seeds: first-move cutoffs 80.96 → 81.14 %, at depth ≥ 5 88.01 → 88.20 %, quiet cutoffs on quiet ranks 1-3 87.48 → 86.92 % (each within about ±0.5 between seeds); entries at a read: 67 % within ±2000, 11 % below −12,000, 0.7 % above 12,000. On a tree where the entries are read and updated but not added: +1.9 % time (`PH_BITS` 7: +1.1 %; `tests/bench_ab.py`, 21 runs) |
| `ORD_CHK` | 0 | Ordering bonus of a quiet move that gives direct check (needs `BB` 1): the moved pawn, knight, bishop, rook or queen attacks the enemy king from its destination (not a discovered check, not castling); the bonus is added to the quiet score, so the move stays in the quiet band (`ORD_QMAX`, `ORD_QBAND` and `ORD_UNDER` move by `ORD_CHK`) and `LMR_HIST` (`CH_LMR` 0) and `CH_PRUNE` treat it as before. `score_moves` takes the check squares once per scoring from the enemy king square with the occupancy (`qc_cur`); a node in check gets none | Closed | candidates `X48_QCHK8` (8000), `X49_QCHK16` (16,000), `X50_QCHK8N` (8000, `ORD_CHKSEE` 0); `X48_QCHK8` −1.2 ± 5.9 (3750, 10+0.1, SPRT [0, 4] stopped by hand at LLR −1.39). No gain in Elo; may be looked at again later. Self-play from 16 openings at 60,000 nodes per move, the tables kept over the game, two seeds (8000): quiet cutoffs on quiet ranks 1–3 85.99 → 87.74 % and 87.33 → 87.59 %, rank 9+ 4.73 → 3.64 % and 4.04 → 3.83 %, first-move cutoffs 81.00 → 81.55 % and 81.99 → 81.68 % (the two seeds of one build differ by up to 1.3 %); 60 positions at depth 11: ranks 1–3 84.92 → 87.72 %, rank 9+ 6.74 → 5.00 %, and 32,000 orders worse than 8000 .. 16,000. On a tree where the checks are found but nothing is added: +0.87 % instructions per node (`tools/ir_node.sh`) |
| `ORD_CHKSEE` | 1 | `ORD_CHK`: the bonus only for a check whose SEE is at least −`ORD_CHKM` | Closed | part of `ORD_CHK`; `X50_QCHK8N` without it |
| `CH_BL` | 1 | Continuation bonus linear in depth: min(`CH_BA` · d, `CH_BMAX`) | Default | part of `CONTHIST`; the ordering statistics get worse without it |
| `CAPHIST` | 2 | Capture history [piece][to][victim] in capture ordering; 2 also moves the SEE good / bad split by the history | Default (2) | +9.4 ± 13.7 (1000, 3+0.03); value 1 alone −2.8 ± 14.0 |
| `CAP_SEEPOS` | 1 | `CAPHIST` 2: good history may also keep a slightly losing capture in front | Default | part of `CAPHIST` 2 |
| `CAPT_HIST` | 0 | Capture history split by the threat on the destination: `captab[piece][to attacked][to][victim]`, "attacked" = attacked by the side not to move (the set of `QT_HIST`: the victim is defended); every read and write takes the entry of the capture's class (ordering, the SEE split of `CAPHIST` 2, `CAP_LMR`, the updates). The bit is bit 3 of the 0x88 square, so the table keeps its 32 KB. Needs `CAPHIST` and `QT_HIST` 1; the scoring fetches the attack set once, which most quiescence nodes did not need before | Closed | candidate `X51_CAPTHIST`: −2.8 ± 5.3 (4780 in two runs, 10+0.1, SPRT [0, 4], the second one at LLR −2.47). No gain in Elo; may be looked at again later. Cutoffs by a good capture that is the first one picked: 60 positions at depth 12 89.84 → 90.41 %, self-play from 12 openings at 50,000 nodes per move, two seeds, 92.82 → 93.78 % and 92.77 → 94.51 %; first-move cutoffs of quiescence without check 87.75 → 88.02 %, 89.67 → 90.05 % and 89.25 → 90.96 %; nodes at depth 12 −0.6 %. On a tree where the bit is found but not used: +0.97 % instructions per node (`tools/ir_node.sh`) |
| `EVALDIFF_HIST` | 0 | Update the history of the opponent's last move by the change of the static eval | Closed | −111 ± 38 (200, 30 ms) |
| `CH_SHARED` | 0 | One continuation history table shared by all threads | Retest | −12.5 ± 14.4 (1000, Threads 2, 40 ms); open for 8 or more threads |
| `B2_TTH` | 1 | TT cutoff with a TT move and ttScore ≥ beta: `B2_TTB`/128 (a half) of the cutoff bonus to a quiet TT move; continuation malus `B2_TTM` (1698) to the parent's quiet move when its move number was below `B2_TTN` (5) | Default | alone: +20.4 ± 12.1 (1040, 10+0.1); with `B2_BEST` and `B2_PRM`: +25.5 ± 11.1 (1080, 10+0.1, SPRT [0, 4] accepted) |
| `B2_BEST` | 1 | Exact node: the cutoff history bonus to the best move and the malus to every other quiet move and capture searched (2: the bonus only) | Default | part of the `B2_TTH` result; 2 with smaller maluses: +4.4 ± 12.2 (950, 10+0.1) |
| `B2_PRM` | 1 | Beta cutoff: continuation malus of `B2_PRMS`/8 (default 7) times the continuation bonus to the parent's quiet move when it was the parent's first move, or its second after a TT move | Default | part of the `B2_TTH` result |

**Time management** (real clock only; `go movetime`, `depth`, `nodes` and `infinite` are not affected)

| Switch | Default | What it does | Status | Evidence |
|---|---|---|---|---|
| `TM_CURVE` | 1 | Time per move follows the game ply: share `TMC_F0` → `TMC_F1` over `TMC_PM` plies of a `TMC_H`-move horizon, cap clock/`TMC_CAP` | Default | +40.1 ± 20.1 (296, 3+0.03); +17.4 ± 25.8 (180, 10+0.1) |
| `TM_STAB` | 1 | Shorter when the best move is stable for `TM_STABN` (8) iterations | Default | time management group: +26.1 ± 36 (160, 2+0.02) |
| `TM_FALL` | 1 | Longer when the score falls | Default | same group |
| `TM_INST` | 1 | Longer when the best move changes | Default | same group |
| `TM_EFFORT` | 1 | Shorter when one root move takes ≥ 93 % of the nodes of the iteration. Only the last attempt of an iteration is counted, so the rule never acts when the window was missed. 2: time × (`TM_EFFB` − `TM_EFFS` · s) / 1024 from depth 4 on, s = share of the best move in all nodes of the search | 1: Default; 2: Candidate | 1: same group. 2: candidate `X55_TMEFF2`, +9.1 ± 13.7 (880, 2+0.02); the constants keep the mean time per move of 1 (1915 moves of 10+0.1 games, replay on search traces; the mean loss of the moves chosen: −0.009 ± 0.012 % of a point per move) |
| `TM_INCD` | 0 | Do not deepen after an iteration that ended past half of the time | Closed | −24.0 ± 19.1 (580, 1+0.01) |
| `TM_MTG` | 1 | With movestogo: stop point at F = 1 is `TMM_K`/1024 of the even share of the time to the control (0: half of clock/(m + 1), at most clock/8; ablation `X40_NOMTG`) | Default | +17.0 ± 12.3 (900, 40/10, SPRT [0, 4] stopped at LLR +1.55); 0 spends 0.5–0.6 of the even share and keeps 19–27 % of a period at the control (replay on search traces) |

**Lazy SMP**

| Switch | Default | What it does | Status | Evidence |
|---|---|---|---|---|
| `SMP_VOTE` | 1 | Best move by a vote over the root results of all threads | Default | +8.9 ± 10.8 (2000, Threads 2, 40 ms) |
| `SMP_TMBMC` | 1 | Best-move-change count of time management averaged over all threads | Default | +14.3 ± 14.7 (1000, Threads 2, 1+0.01) |
| `SMP_ASPSTEP` | 2 | Helper k starts with aspiration half-width `ASP_W` + (k mod 8) · 2 | Default | thread diversity |
| `SMP_POOL` | 1 | Persistent helper threads | Speed | same search |
| `PV_FINAL` | 1 | Extra info line when the root line changed after the last one | Default | output only, no effect on the search |
| `ROOT_INFO` | 0 | A single root move (one legal move, or one left by `searchmoves` or the tablebase ranking) is searched, so the GUI gets info lines with a real score: under a clock for at most `ROOT1_MS` (500) ms, with `go movetime` or a plain `go` for its whole time; a root without a legal move prints `info depth 0 score mate 0` or `info depth 0 score cp 0`. 0: such roots get `bestmove` at once, without an info line | Retest | UCI output; every other root searches the same (`tests/t_rootinfo.py`); candidate `M2_ROOTINFO`. Neutral at 60+0; on together with `SEEKM`: −16.8 ± 13.4 (620 games, 10+0.1), so both are off, to be retested one at a time |

**Evaluation adjustments inside the search**

| Switch | Default | What it does | Status | Evidence |
|---|---|---|---|---|
| `EV_R50` | 0 | Eval fades towards 0 with the fifty-move counter: eval · (1 − halfmove / `EV_R50C`) (E16) | Retest | screening only: −5.2 ± 39 (200, 20 ms) |
| `EV_CORR` | 1 | Pawn-structure correction history added to the eval (E17): per thread unit and side to move, an entry per pawn structure learns the difference between the search result and the static eval at the end of a node; eval + the entry (at most `CORR_CAP` cp). One update at depth 8 moves the entry by 2^−`CORR_RS` of the error. Off without `BB` | Default (`CORR_RS` 3) | about +10 Elo: SPRT [0, 4] at 10+0.1 H1 in two runs (+14.4 ± 8.0, 2034 games; +12.1 ± 7.2, 2534). An earlier form (an index in which pawns cancelled, a learning rate 8 times higher) gave −13.2 ± 16.4. `E17_NOCORR` turns it off, `E17_CORR5` learns four times slower |
| `CORR_X` | 3 | More correction tables next to the pawn table (needs `EV_CORR`; off with `BB` 0): bit 0 the knights and bishops of both sides, bit 1 the other pieces of White and of Black (two tables); each [side to move][2^`CORR_BITS`], indexed by a hash of those pieces. The entries add up (at most `CORR_TOT` cp); every table learns the same error at the rate 2^−`CORR_RSX` | Default (3) | about +10 Elo: SPRT [−4, 2] at 10+0.1 H1 on two machines (+15.4 ± 11.2, 1086 games; +13.0 ± 10.3, 1152). `E37_NOCORRX` turns them off; `E35`, `E36` (one kind of table) and `E38` no game result |
| `CORR_CC` | 3 | Continuation correction (needs `EV_CORR` and `CONTHIST`, off without either and with `BB` 0; 0 with `DEV8SEARCH`): one table per thread unit, [earlier move][last move] by (piece, to) of each move, laid out as the continuation history and indexed from its rows; bit 0 the pair (move of ply − 2, move of ply − 1), bit 1 (move of ply − 4, move of ply − 1). A pair with a missing move (a null move, a ply before the root) is left out. The entries join the sum of the other tables (at most `CORR_TOT` cp) and learn the same error at the rate 2^−`CORR_RSX`; a make prefetches the entries of its child | Default (3) | with `CORR_TOT` 64 (E41): +3.7 ± 3.4 (11,080 games, 10+0.1, SPRT [0, 4] stopped by hand at LLR +2.28) against the default with `CORR_CC` 0 and `CORR_TOT` 32; ablation `X47_NOCC` (both back). Self-play, 24 games at 200,000 nodes per move: the sum of the tables exceeds `CORR_TOT` 32 at 12 % of the corrections without `CORR_CC`, at 22 % with `CORR_CC` 3. On a tree without updates the reads and updates cost +3.6 % time without the prefetch, no measurable time with it (`tests/bench_ab.py`, 25 runs) |

**Endgame tablebases**

| Switch | Default | What it does | Status | Evidence |
|---|---|---|---|---|
| `SYZYGY` | 1 (= `BB`) | Syzygy tablebases of 3 to 5 men, WDL and DTZ (`src/p8_tb.asm`; on in the bitboard build, off with `BB` 0; without `SyzygyPath` the search is the one of `SYZYGY` 0). UCI options `SyzygyPath` (directories separated by `:`, on Windows `;`; the files are mapped read-only when it is set and stay mapped until it changes), `SyzygyProbeDepth` 1 .. 100, `Syzygy50MoveRule`, `SyzygyProbeLimit` 0 .. 5. **Search:** a position of at most `tb_card` men (the smaller of the limit and the largest tables found) right after a capture or a pawn move, without castling rights, not at the root, is probed (with exactly `tb_card` men from `SyzygyProbeDepth` on); a win scores 29799 − ply, a cursed win / blessed loss ±2 under the fifty-move rule; while a table can be probed the transposition table and the pruning treat \|score\| ≥ 29671 as decided; a setting that changes this bound clears the transposition table. **Root:** the moves are ranked by DTZ (by WDL without DTZ files) and only the best rank is searched; the score printed while no mate is found is the rank's (29799 a win, 1 .. 49 a win the fifty-move rule nears, 0 a draw). Console commands `tbinfo`, `tbraw`, `tbrawz`, `tbprobe`, `tbdtz`. Ablation `A7_noSYZYGY` (the default needs the tables: `set SPRT_EXTRA=--optB SyzygyPath=<dir>` for `sprt_candidate.bat`) | Default | With tables against no tables: +9.3 ± 6.0 (562, 10+0.1, the starts of `tests/endgames.epd`, SPRT [0, 4] accepted); normal book: no loss seen (SPRT [−3, 1] stopped at 500 games, LLR +0.45). Equal to python-chess: decoding on 2.9 million WDL and 1.16 million DTZ values, probes on 1 million positions, the root ranking and the search scores; 2,880 damaged files read without a crash; 300 won 4- and 5-men endings all converted; positions of 6 and 7 men reach a fixed depth in 0.3 to 0.8 of the time. Without tables: the search of `SYZYGY` 0 (every golden reference identical); with the switch off, 55 flag sets build the engine of before. Tests `t_syzygy.py`, `t_tbsearch.py`, `t_tbroot.py`, `t_tbspeed.py`, `t_syzygy_off.py`, `t_evbound.py`, `tools/check_decb.py` |

**Implementation switches** (Speed: the same tree, or for `BB` another move order with the same rules)

| Switch | Default | What it does |
|---|---|---|
| `NUNITS` | 64 | Number of thread units, the maximum of the UCI option Threads: 64 from `build/build.sh` (the largest the build allows: a set of units is one bit mask of 64 bits), 1 in a plain `nasm` build (single thread). Each unit is a copy of the search code and its tables: about 70 kB in the binary and 3.8 MB of static tables, spaced 4.2 MB apart on Linux (64 units: `.bss` 277 MB on Linux, 254 MB in `zeval.exe`), which Windows commits at start and Linux only when a unit writes them. Windows also commits 4 MB of stack for each helper thread that runs |
| `BB` | 1 | Magic bitboards mirror the 0x88 board (0 = pure 0x88 engine, another move order); against the pure 0x88 engine +228 ± 59 (118, 40 ms) |
| `PREPRUNE` | 1 | Legality and check test of quiet moves from bitboards before making them |
| `SIMDPICK` | 5 | SIMD selection of the best remaining move (SSE4.1 / SSE2 chosen at start-up); same tree, +32.5 ± 13.1 (1414, 20 ms) from speed alone |
| `INCHKHINT` | 1 | The parent passes the in-check state to the child (0 needs `CHKX` 0) |
| `PAIRS_LAZY` | 1 (0 without `EV_PAIRS`) | With `EV_PAIRS`: a plain move or capture leaves its pair sum out of `mgsc` / `egsc` until `eval`, the next `domove` or `domove_null` needs it (`pair_flush`); castling, en passant and promotions update at once. Same tree, −9 % instructions per node |
| `TTPREFETCH` | 1 | Prefetch of the TT bucket after a move |
| `NUMA` | 1 | NUMA placement in the Lazy SMP builds (`src/p9_numa.asm`): UCI option `NumaPolicy` (`auto` / `system` / `none`), console command `numainfo`. An entry, called a node below, is a node with allowed processors; on Windows a (node, processor group) pair, so a node of more than 64 logical processors is two entries, and a process in both groups is bound there (hash not placed). Active only with 2 or more entries, Threads 2 or more and, under `auto`, Threads > half of the largest node or >= 4 per node larger than 60 % of it. The list of nodes begins with the one unit 0's tables lie on (Linux `move_pages`, Windows `K32QueryWorkingSetEx`; else the node of the current processor) and the main thread takes it, whatever the sizes; thread k ≥ 1 gets the node with the smallest (threads + 1) / processors. Each binds itself. A pool thread keeps the state it has applied in a register (`pool_loop`), so binding writes no shared variable. Linux: `sched_setaffinity`; TT `MPOL_INTERLEAVE`, unit blocks `MPOL_PREFERRED` (not when the process has a memory policy, or `get_mempolicy` is refused, as by a container's default seccomp profile without `CAP_SYS_NICE`; `move_pages` refused: unit 0's node is that of the current processor). With `BSS_HUGE` the `.bss` of every Linux unit starts on a 2 MB boundary (tables of unit k ≥ 1 at k × 0xAC0 into the block, unit 0's on a 4 KB boundary: no two units a multiple of 4 KB apart) and a policy covers whole 2 MB blocks, so no large page is split; about 0.35 MB more address space per unit, at most 2 MB more memory per searching unit. Windows: CPU sets, else group affinity; with several processor groups a process that `GetProcessGroupAffinity` puts in one group only is limited to it, whatever its mask; TT one slice per node (`VirtualAllocExNuma`, large pages with the right); with `BSS_HUGE` the `.bss` of each helper unit up to Threads is relocated to a block of its node (`lp_threads`; large pages with the right, else normal pages), once per unit, its contents not copied. The affinity of the process is respected. A change of the nodes of the table allocates it again, empty. The state line after `setoption` comes only with 2 or more entries, `numainfo` always answers. Windows with several groups: before Windows 11 / Server 2022 a process runs in one group (nothing is done when that group is one node); from then on an affinity that covers a whole group may not be detected. No effect on the search. `-DNUMAROOT="<dir>/"` (Linux test build) reads the topology from another tree. `tests/t_numa.py` |
| `TT_HUGE` | 1 | Large pages for the TT. Linux: transparent huge pages. Windows: `MEM_LARGE_PAGES`, for an account with the right "Lock pages in memory" (`lp_tt`, `src/p6_win.asm`), `Hash` 2 MB or more; refused (no contiguous memory, error 1450): normal pages. Command `lpinfo` |
| `BSS_HUGE` | 1 | Transparent huge pages for the static tables: histories, evaluation and pawn caches, value and attack tables. Linux: `madvise` or `always` in `/sys/kernel/mm/transparent_hugepage/enabled`. Windows: the right "Lock pages in memory"; the tables are moved to a large page block at run time with the relocation table of the exe (`src/p6_win.asm`), 12 MB for one thread and 4 MB for each further one (these not on a machine with several NUMA nodes). Same tree; `tests/t_hugepage.py`, `tests/t_largepage.py` (`NUMA`: unit layout, see above) |
| `DEV8SEARCH` | off | Reference search: turns the accepted search switches, continuation history, capture history and singular extension off (candidate `A0_DEV8`) |

### 1.3 Search constants

| Constant | Default | T | Used by |
|---|---|---|---|
| `RFP_M` / `RFP_IMP` (RFP margin per ply / improving credit) | 68 / 39 | 0 / 1 | reverse futility |
| `NMP_RB` / `NMP_EDIV` | 3 / 145 | 2 / 3 | null move reduction |
| `FUT_B` / `FUT_M` (futility base / per ply) | 94 / 98 | 4 / 5 | futility pruning |
| `LMR_CUTP` | 1 | 6 | `LMR_CUT` |
| `LMR_HT` | 8575 | 7 | `LMR_HIST` threshold |
| `RAZOR_B` / `RAZOR_M` / `RAZOR_MAXD` | 130 / 250 / 3 | 8 / 9 / – | razoring margin (per d², `RAZOR_SQ` 1) and depth limit |
| `LMR_DEEPM` / `LMR_SHALM` | 61 / 8 | 10 / 11 | `LMR_RES` margins |
| `TM_FALLS` / `TM_FALLI` (TM fall per cp: search / iteration) | 24 / 10 | 12 / 13 | `TM_FALL` |
| `TM_STABF` / `TM_EFFF` (TM stable / effort factor, /1024) | 780 / 780 | 14 / 15 | `TM_STAB`, `TM_EFFORT` 1 |
| `TM_EFFB` / `TM_EFFS` (factor at share 0 / slope, /1024) | 2360 / 1792 | 103 / 104 | `TM_EFFORT` 2 |
| `TM_INSTF` (TM per best-move change, /1024) | 1100 | 16 | `TM_INST` |
| `EDH_M` / `NMP_VERD` / `IIR_MIND` | 4 / 14 / 6 | 17 / 18 / 19 | switches that are off |
| `IIR_TTDO` | 4 | – | `IIR_TTD`: plies |
| `DELTA_M` | 246 | 58 | delta pruning |
| `QS_MCN` | 2 | – | `QS_MCP`: moves of a node that the rule leaves alone |
| `LMR_HTC` | 16000 | 59 | `CH_LMR` |
| `CH_PM` / `CH_PD` | 2795 / 3 | 60 / 61 | `CH_PRUNE` |
| `SE_M` / `SE_TTD` | 4 / 2 | 62 / 63 | singular margin per ply, TT depth slack |
| `SE_MIND` | 6 | – | minimum depth of the singular test |
| `SE_DBL` / `SE_DBLN` | 6 / 6 | 92 / – | double extension: cp below singularBeta, most on one path |
| `SEE_CM` | 20 | 64 | `SEE_PC` |
| `CH_BA` / `CH_BMAX` | 194 / 1626 | 65 / 66 | continuation history bonus |
| `HIST_BA` / `HIST_BMAX` (quiet history bonus / maximum) | 18 / 1389 | 67 / 68 | history update |
| `CAP_BA` / `CAP_BMAX` | 107 / 831 | 69 / 70 | capture history bonus |
| `LMR_TB` / `LMR_TF` (LMR table base / factor) | 788 / 1940 | 71 / 72 | LMR table (× 1/1000, × 1/10000) |
| `ASP_W` | 13 | 73 | aspiration half-width (at least 1) |
| `PR_MAXD` / `RFP_MAXD` | 6 / 6 | 74 / 75 | depth limits of LMP / futility / `CH_PRUNE` and of RFP |
| `LMP_B` | 4 | 76 | late move count |
| `IIR_D` | 4 | 77 | IIR depth |
| `CAP_SEEB` / `CAP_SEESH` | −3 / 6 | 78 / 79 | `CAPHIST` 2 SEE split |
| `TMC_F0` / `TMC_F1` / `TMC_PM` / `TMC_H` / `TMC_CAP` | 132 / 288 / 60 / 40 / 10 | 80 .. 84 | `TM_CURVE` |
| `TMM_K` | 768 | 91 | `TM_MTG`: stop point with movestogo in 1/1024 of the even share |
| `B2_TTM` / `B2_PRMS` | 1698 / 7 | 85 / 86 | `B2_TTH` parent malus, `B2_PRM` malus in eighths |
| `B2_TTB` / `B2_TTN` | 64 / 5 | 100 / 102 | `B2_TTH`: bonus in 1/128 of the cutoff bonus; the parent malus below this move number |
| `HIST_MAL` / `CH_MAL` / `CAP_MAL` | 128 / 128 / 128 | 93 / 94 / 95 | malus of the other moves searched, in 1/128 of the bonus: quiet history, continuation rows, capture history |
| `ORD_HW` | 128 | 96 | move order of the quiet moves: (2 · `ORD_HW` · butterfly history + (256 − `ORD_HW`) · continuation rows) / 128 |
| `CAP_MVW` | 16 | 99 | capture order: `CAP_MVW` · victim − attacker + capture history |
| `RFP_BB` | 661 | 101 | `RFP_EXT`: share of beta in 1/1024 |
| `CORR_SC` | 128 | 97 | scale of the correction sum in 1/128 |
| `CAP_LIM` / `CAP_SH` | 8000 / 13 | – | capture history bounds and gravity |
| `SEE_MAXD` / `SEE_QM` | 6 / 64 | – | `SEE_PC` depth limit, `SEE_PQ` 1 |
| `SEE_QA` | 9 | 89 | `SEE_PQ` 2: centipawns per lmrDepth² |
| `SEE_QNPM` | 1 | – | `SEE_PQ` 2 only when the side to move has a piece besides pawns and king |
| `QS_SEEM` | 36 | 90 | quiescence SEE limit −`QS_SEEM` |
| `PC_MIND` / `PC_M` / `PC_R` | 5 / 50 / 4 | – | `PROBCUT` |
| `EV_R50C` | 200 | 30 | `EV_R50` (a divisor, at least 1) |
| `CORR_BITS` | 14 | – | `EV_CORR` table size |
| `PH_BITS` | 9 | – | `PAWN_HIST`: 2^`PH_BITS` buckets (6 .. 12; 9: 768 KB per thread unit) |
| `ORD_CHKM` | 36 | – | `ORD_CHKSEE`: SEE margin of a check in cp |
| `CORR_RS` | 3 | – | `EV_CORR`: one update at depth 8 moves the entry by 2^−`CORR_RS` of the error (0 .. 5) |
| `CORR_CAP` | 16 | – | `EV_CORR`: largest correction in cp (1 .. 127) |
| `CORR_RSX` | 4 | – | `CORR_X`, `CORR_CC`: learning rate 2^−`CORR_RSX` of the tables other than the pawn table (0 .. 5) |
| `CORR_TOT` | 64 | 98 | `CORR_X`, `CORR_CC`: largest sum of all entries in cp (32 with `DEV8SEARCH`; 32 before `CORR_CC`, see E41) |

The 28 constants of T0, T1, T3 .. T5, T7 .. T11, T58, T60, T64 .. T73, T76, T78, T85, T86, T89 and T92 come from one SPSA run on the current
evaluation: 40,000 games at 5+0.05 (10,000 iterations of two pairs, `--r-end 0.02`). The default is the mean of iterations 7,550 .. 8,540;
the mean of the last 2,000 lies within about half a step of it. In steps (c at the last iteration), `DELTA_M` +3.4, `SE_DBL` −3.0 and
`CH_BA` +2.9 moved most. Builds from the run against the constants before, SPRT [0, 4] at 10+0.1, the same openings:

| Values of iteration | Games | Elo | LLR |
|---|---|---|---|
| 1,660 | 2280 | +4.0 ± 7.2 | +0.58, stopped |
| 4,330 .. 5,320 (mean) | 1740 | +13.8 ± 8.6 | +2.44, stopped |
| **7,550 .. 8,540 (mean): the default** | 1150 | **+23.3 ± 10.4** | +2.98, H1 |
| 8,010 .. 10,000 (mean) | 220 | +6.3 ± 24.7 | +0.11, stopped |

The default against the last of them: +11.0 ± 12.8 in 730 games (LLR +0.83, stopped).

**Fixed limits** (not switches):

| Constant | Value | Meaning |
|---|---|---|
| `MAXPLY` | 128 | maximum search ply |
| `MAXGAME` | 4096 | game history in plies (repetition detection) |
| `HASHDEF` / `HASHMAX` | 32 / 32768 | default and maximum Hash in MB |
| `MOVEOH` | 12 | default Move Overhead in ms |
| `MATE` / `MATEB` | 30000 / 29800 | mate score and the bound above which a score is a mate |
| `TBW` / `TB_DECB` | 29799 / 29671 | only with `SYZYGY` 1: the tablebase win at ply 0 (`MATEB` − 1; the search scores a win `TBW` − ply), and the lowest decided score (`MATEB` − `MAXPLY` − 1), the bound of the transposition table and the pruning when a table can be probed |
| `EV_KNOWNWIN` | 10000 | base score of a known win of the special endgame evaluation |
| `HIST_LIM` | 16000 | bound of the butterfly history and of the continuation rows |
| `PV_P` .. `PV_Q` | 100 / 320 / 330 / 500 / 900 | piece values of `pvalue` (pawn, knight, bishop, rook, queen; the king 0): MVV-LVA, SEE, delta pruning |
| `ORD_*` | section 1.1 | move ordering scores: the classes, their bounds and the readers |
| `EV_N` | 420 | entries of the evaluation term table `evp` |
| `CORR_LIMIT` / `CORR_BMAX` | `CORR_CAP` · 256 / `CORR_LIMIT` / 4 | `EV_CORR` entry bound (entries in 1/256 cp) and update bound |
| `TB_SLOWCYC` | 100000 | only with `SYZYGY` 1: a probe of the main thread that takes this many rdtsc cycles or more is followed by a time check |

**Measured parameter changes:**

| Change | Result | Status |
|---|---|---|
| First SPSA of eight margins: RFP, null move, futility, razoring, delta (14,800 games) | no parameter moved beyond the noise | Superseded by the run above |
| SPSA of 20 constants (T0, T1, T3 .. T5, T7 .. T9, T58, T60, T64 .. T73; 23,000 games at 5+0.05) | +6.3 ± 11.7 at 5+0.05 (1000), +5.4 ± 12.1 at 10+0.1 (840); 6 more `arasan2026` positions at 1 s | Superseded by the run above |
| `SE_M` 6 | −17.0 ± 14.6 (900) | Closed |
| `SE_MIND` 8 (`X11_MIND8`) | −10.8 ± 18.5 (450) | Closed |
| `SE_TTD` 3 (`X10_TTD3`) | 2 was chosen over 3: +10.8 ± 21.3 (450) | Retest at a longer time control |
| `TMC_F0` / `TMC_F1` 160 / 280 (`X13_TMCMORE`, 10 % more time) | +7.9 ± 18.2 (530) | Superseded by `X23_TMSPSA` |
| `TMC_F0` / `TMC_F1` / `TM_FALLI` 132 / 288 / 10 (`X23_TMSPSA`, from an SPSA of the eight time constants T12 .. T16, T80 .. T82) | SPRT [0, 4] accepted at 10+0.1 | Default (ablation `X24_TMOLD`) |
| Global eval scale × 1.10 / × 0.90 | −29.6 ± 22.4 / −32.2 ± 20.6 (400 each) | Rule: see 2.5 |

The search margins were tuned for the current eval scale; see the rule in section 2.5.

### 1.4 Search experiments removed from the code

Five groups of search changes were implemented, each part behind its own switch. With every switch at 0 the build was
byte-identical to the default. Every part was measured and then removed from the source. The history feedback of batch 2 was
written again as `B2_TTH`, `B2_BEST` and `B2_PRM` (the default), and two parts of batch 5 came back as `QS_SEEM` and `QS_TTSP`
(section 1.2, on by default); the other ideas have no switch today.

The tables use these measures:

- **Nodes:** total nodes at depth 12 on 40 positions, against the default.
- **Screen:** 300 games at 3+0.03 (about ±25 Elo).
- **Long run:** 2 × 1000 games at 3+0.03 on new seeds; the number of games is given where a run was stopped earlier.

Status rules for these parts: **Closed** = a negative result proven in at least 1,000 games (the whole 95 % interval below
0); **Retest** = a positive trend in a long run, waiting for an SPRT at a longer time control; **Low priority** = no proof
either way.

The batches keep their original numbers; batches 3 and 4 were never implemented.

**Batch 1: late move reductions in fractional plies.** The aim was finer reductions: R in 1/1024 ply from a continuous
formula, adjusted by statistics of the move and the node, instead of the integer table and integer steps.

| Part | What it did | Nodes | Screen | Long run | Status |
|---|---|---|---|---|---|
| Continuous formula | R = 768 + 1024 · 0.2135 · log2 d · log2 m; halved when not improving; a term for alpha − eval; more reduction at all nodes (R += R / (d + 1)); a negative R searches one ply deeper | −8.5 % | +15.1, −19.5 on a second seed (about −7 in 800) | −10.4 ± 10.3 | Closed: reduces more than the integer table |
| TT-PV term | −1 ply at nodes that were on a PV, −0.5 more each for ttScore > alpha and ttDepth ≥ depth (a PV bit in the TT entry) | +24 % with the formula | +20.9, +2.3 (about +12 in 600) | −11.1 ± 9.9 | Closed |
| Statistic score | History-based score: 2 × butterfly history plus both continuation rows (captures: victim value and capture history), divided by 15.6 | +3 % with the formula | +19.7, +3.5 (about +12 in 600) | −3.5 | Low priority |
| Formula + TT-PV + statistic score | The full subset | +31 % | +10.4, −9.3 (about 0 in 600) | −4.2 | Low priority |
| Cutoff count | More reduction when the child already had several cutoffs | −14 % (term alone) | −6.9 alone, about −35 inside the formula | – | Low priority (screen only) |
| Reduction from move 2 | Moves 2 and 3 also reduced | – | −22.0 | – | Low priority (screen only) |
| Captures and checks reduced | Late captures and checking moves reduced | – | −11.6 | – | Low priority (screen only; `CAP_LMR` −1.4, `LMR_BADCAP` −5.6 in 500 games; see batch 7) |
| Prior reduction, continuation bonus after a re-search | The parent's reduction raises the child's; a fail-high after LMR rewards the move | – | −8.1 | – | Low priority (screen only) |
| Reduced child as cut node | The reduced search treats the child as an expected cut node | – | +8.1 | – | Low priority (screen only) |

The overall level of reduction decided the results, not any single term. Terms that gave reductions back beat the formula
alone, but none beat the integer default.

**Batch 2: history feedback.** The aim was to feed more search events into the history tables.

| Part | What it did | Nodes | Screen | Long run | Status |
|---|---|---|---|---|---|
| TT-cutoff update | On a TT cutoff, a bonus for the quiet TT move and a malus for the parent's early quiet move | +1.9 % | +33.7, +10.4 (about +22 in 600) | +7.5 | Done in another form: `B2_TTH` (section 1.2) |
| Exact-node update | PV nodes update the histories as a cutoff does | −5.9 % | +17.4 | +3.0 | Done in another form: `B2_BEST` |
| Refuted parent move | Continuation malus for the parent's first move when it was refuted early | +5.2 % | +11.6 | +11.8 ± 10.0 (LOS 99 %); +10.4 ± 12.5 on a third seed | Done in another form: `B2_PRM`. This version failed the 10+0.1 SPRT with the thresholds of then |
| Continuation rows 3 and 4 plies back | Two more continuation rows in ordering and update | −0.2 % | +8.1 | – | Low priority (screen only) |
| Fail-low bonus | A node that fails low rewards the parent's quiet move | +5.1 % | −4.6 | – | Low priority (screen only) |
| TT-cutoff + exact + refuted | Three parts together | – | – | −12.5 | Closed for this version; the `B2_*` versions together are the default |
| The same + rows 3 and 4 | Four parts together | +5.6 % | −20.9, −10.4 | −31.2 | Closed |
| Smaller maluses | TT-cutoff malus 500, exact nodes bonus only, refuted malus × 0.5 | – | – | +10.8 ± 8.1 (3000) | Retested on the `B2_*` base: `B2_BEST` 2 with smaller maluses +4.4 ± 12.2 (950, 10+0.1); the malus sizes T85, T86 are tuned since (section 1.3) |

The parts win alone and lose together: the combinations of three and four parts are proven negative. `HSTAT` showed why: the extra maluses push the history values below the fixed
thresholds that read them. `CH_PRUNE` dropped 1.7 % of its tested moves in the default, 16.5 % with the refuted-move malus
and 52 % with three parts together. A change of the history scoring needs a retune of `CH_PM`, `CH_PD` and `LMR_HT`.

**Batch 5: quiescence search.**

| Part | What it did | Nodes | Screen | Long run | Status |
|---|---|---|---|---|---|
| TT stand pat | Stand pat from the TT score when its bound allows it | +2.9 % | +1.2 | +2.4 ± 16.5 (710) | Back as `QS_TTSP`, on by default (section 1.2) |
| Fail-high averaging | A fail high returns (value + beta) / 2 | +16.7 % | +12.7 | −6.7 ± 19.9 (520) | Low priority |
| SEE threshold | Captures with SEE ≥ −36 cp are searched (instead of ≥ 0) | +7.7 % | +11.6 | +4.9 ± 12.7 (1000) | Back as `QS_SEEM`, on by default (section 1.2) |
| Capture futility | For captures that are no recapture and no promotion, with base = static eval + 150: skip from the third such capture on, when base + victim ≤ alpha, or when SEE < alpha − base; a capture that gives check is searched | −3.6 % | +11.6 | −7.7 ± 15.1 (770) | Low priority |
| Refuted-move malus + SEE threshold + TT stand pat | The three parts together | +6.5 % | – | +8.6 ± 12.0 (1300, LOS 92 %) | The malus is `B2_PRM`, the default since Zeval 1.1; the other two parts are on by default as `QS_SEEM` 36 and `QS_TTSP` (section 1.2) |

**Batch 6: ordering and pruning for tactics.** The aim was the hard tactics set (`arasan2026`, 200 positions), where most of
the positions the engine misses are piece sacrifices that lose material by SEE. Screen here: positions solved at 1 s per move
(`arasan2026` / `ecmgcp` / `classics`; the default solved 11 .. 12 / 129 .. 133 / 77 .. 80 in the same runs).

| Part | What it did | Nodes | Screen | Long run | Status |
|---|---|---|---|---|---|
| Threat ordering (`QTHREAT` 1) | Quiet knight, bishop, rook and queen moves: −8000 onto a square attacked by an enemy pawn, +8000 when they leave such a square for a safe one | −1.7 % | 21 .. 23 / 126 .. 127 / 79 | +1.5 ± 13.5 (920) | Low priority |
| Threat ordering by attacker (`QTHREAT` 2) | (attacked on the from square − attacked on the to square) × a weight by mover; attacks by pawns, minor pieces and rooks | +13 % | 12 / 125 / 70 | – | Low priority (screen only) |
| Threat escape reduction (`QT_LMRE`) | A reduced quiet move that leaves a square attacked by a cheaper piece for a safe one: one ply less reduction | +3.3 % | 12 / 124 / 78 | – | Low priority (screen only) |
| Continuous history reduction (`LMR_HCONT`) | Reduction minus ordering score / 16384 | – | 14 / 120 / 78 | – | Low priority (screen only) |
| The same, centred | Reduction minus (ordering score + 16384) >> 14 or >> 13, at most 3 plies either way: the score predicts a fail high of the reduced search better than the `LMR_HIST` step, and its mean at the reduced moves is −15,200, so the centre keeps the mean reduction | +6 % / +14 % (depth 13) | – | >> 14: −27.5 ± 23.8 (380), >> 13: −0.3 ± 14.5 (1140), 60,000 nodes | Low priority |
| Evasion count in quiescence | With `QS_EVSEE`: no quiet evasion after the second one searched (`QS_EVQ` drops every quiet evasion after the gate) | +8 % (depth 13) | – | −8.2 ± 24.0 (380, 60,000 nodes) | Low priority (screen only) |
| Linear SEE pruning (`SEE_LIN`) | Capture pruning threshold −120 · d or −160 · d instead of the quadratic one | +14 .. +20 % | 16 / 121 / 72, 11 / 124 / 76 | – | Low priority (screen only) |
| Quiet checks in quiescence (`QSCHK`) | The first quiescence ply also searches the quiet checks with SEE ≥ 0 | +20 % (nps −11 %) | 15 / 127 / 78 | – | Low priority (screen only) |

None of them reaches the sacrifices: after a sacrifice of about −2.4 pawns by SEE the engine's score is still negative at depth 8
and turns positive only near depth 12, and with any one pruning or reduction rule switched off the engine finds fewer of the
sacrifices in the same time, not more. The limit is the efficiency of the whole search (an effective branching factor of about 2.15), not
one rule. Threat ordering and the constants of the 20-constant SPSA (section 1.3) solve mostly the same `arasan2026` positions and do not add up
(one run at 1 s: default 12, those constants 19, threat ordering 20, both 12; at 3 s 19 / 25 / 25 / 23).

**Batch 7: history in the pruning at low depth.** The aim was to let the capture history and the quiet score (2 · `histtab` + both
continuation rows) move the SEE and futility margins. The margins were fitted to records of 90 self-play games: every capture and
quiet move tried after the first at a non-PV node, with its margin, history, cutoff and nodes; of the quiet moves that are pruned
today 1 in 16 was searched. Nodes: depth 13 (reductions: depth 15), 600 positions of self-play games. Run: 3000 games at 15,000 to
25,000 nodes per move, about ±9 Elo.

| Part | What it did | Nodes | Run | Status |
|---|---|---|---|---|
| Capture history in `SEE_PC` | Margin 21 · d² + history / 64, / 32 or / 21 | +1.4 .. +2.0 % | – | Closed |
| Linear margin with capture history | Margin 100 + 40 · d + history / 48, up to depth 8 | +1.6 % | −1.2 ± 8.9 | Closed. In the records it loses 29 % fewer cutoffs for the same pruned nodes |
| Capture futility in the main search | Drop a capture without check when eval + victim + 225 + 25 · lmrDepth + history / 64 ≤ alpha | −0.5 % | – | Closed: the moves it drops take 1 to 2 nodes |
| Bad captures reduced by history | `LMR_BADCAP`, one ply more or less beyond a capture history of ±3000 | −5.7 % | −7.2 ± 9.2 | Closed; `LMR_BADCAP` −5.6 and `CAP_LMR` −1.4 point the same way |
| Quiet score in futility | `FUT_B` + `FUT_M` · lmrDepth + score / 512 | 0.0 % | +0.2 ± 9.4 | Closed |
| Quiet score in futility and `SEE_PQ` | Futility 120 + 80 · lmrDepth + score / 384 down from depth 12; SEE margin 5 · l² + 20 · l + 50 + score / 128 | +1.5 % | −0.1 ± 9.5 | Closed |
| The same, sharper | Futility 95 + 60 · lmrDepth + score / 384 | about −2 % | +1.6 ± 9.4 | Closed |

The margins of that time (`FUT_B` 95, `FUT_M` 92, `SEE_CM` 21) were already close to the best fit without history: with it the
futility records give 6 % more pruned nodes at the same cost. A tree that is 6 % smaller did not play better either. None of the
parts gained Elo, so all are closed here; they may be looked at again later, in a tuning run rather than with a test each.

**What the batches showed about measuring:**

- **Screens only find clear failures.** Over 25 screens the spread was 16.7 Elo, against 12.5 for noise alone.
- **Expect a winner by selection.** The best of several screens lands near +20 .. +30 even without a real gain, and a
  combination of the "best" parts regresses towards zero.
- **Decide on long runs only.** A default needs 2 × 1000 games and then an SPRT at 10+0.1.

### 1.5 Rules for search work

- **A speed-only switch keeps the tree.** Score, nodes and move of every iteration must stay the same:
  `python3 tests/prune_ab.py same build: build:-DNAME=0` (60 positions, depth 10). `tools/ci_invariants.sh` checks `PREPRUNE`,
  `SEE_PQD`, `EVPRE`, `PPKING`, `PPFAST` and `PAIRS_LAZY` this way (with `-DLMPSKIP=0` where `LMPSKIP` would change the tree).
- **Choose on positions 1–40, report on 41–60.** A parameter of a pruning rule is chosen on positions 1–40 of
  `tests/golden_depth8.json`; the node and time numbers that are reported come from positions 41–60, which the choice did not see.
- **Time is CPU time.** `prune_ab.py ttd`: interleaved runs (9 by default), the CPU time of the engine process, its median and
  quartiles and the median of the per-run ratios. The wall-clock time of a few runs is noise at the size of these effects.
- **Pawn endings for a rule that drops quiet moves.** `prune_ab.py pawn` against the build without the rule: a pawn sacrifice or a
  waiting move is what such a rule can miss (`SEE_QNPM` came from this check). The deep reference favours a build that searches
  like it, so the check runs both ways (each build as the reference); only a loss in both directions counts.
- **Elo only from games.** Nodes and time say where to look; a default needs the games above.

---

## 2. Evaluation

### 2.1 Structure

```
mg, eg  = material + PST + piece-pair values (EV_PAIRS) + king-zone values (EV_KZONE) (all incremental) + bishop pair + terms below   (White's view, both sides by the same code on a mirrored board)
e       = trunc((m · mg · ph + sf · eg · (24 − ph)) / 1536)               ph = game phase 0 .. 24, sf = endgame scale factor 0 .. 64
m       = sf + (64 − sf) · ph / 24                                         (EV_SCMG, the default; 64 without it)
eval    = ±e + TEMPO                                                       (special endgames bypass this)
```

Every term with parameters is linear in them, so `tuner/` tunes every table; the scale factor, the special endgames, the piece-pair and king-zone values (`EV_PAIRS`, `EV_KZONE`; fixed offsets) and the switches marked as non-linear below are outside that model. `tuner/check_eval.py` proves that the Python model
matches the engine bit for bit. Material, PST, the `evp` term table, the pawn-pair table `ppv` (`EV_PPAIRS`), the bishop pair (`BP_MG` / `BP_EG` 16 / 71) and `TEMPO` (17) are tuned values.

**Always on with `EVAL_FULL` 1** (`E0_PSTEVAL` = material + PST + piece pairs + king zones + bishop pair + tempo only):

| Term | Definition |
|---|---|
| Mobility | Attacked squares per piece type (N, B, R, Q) inside the mobility area; one value per count |
| Pawn structure | Doubled, isolated, supported, phalanx |
| Passed pawns | Value per rank; own and enemy king distance to the stop square |
| Rooks | Open file, semi-open file |
| King shield | Own pawns one and two ranks in front of the king on its three files (replaced by `EV_SHELTER` when on, and by `EV_KS2`, which is on) |
| King attack | Attack units on the king zone, table indexed by the sum (replaced by `EV_KDANGER`, which is on; its table in turn by `EV_KS2`, which is on) |
| Pawn threats | Own pawn attacks an enemy piece |
| Knight outpost | Ranks 4 .. 6, pawn-supported, safe from enemy pawns |

### 2.2 Evaluation switches

| ID | Switch | Concept | Default | Status | Evidence |
|---|---|---|---|---|---|
| E1 | `EV_ENDG` | Specific endgames: bare-king mating (KQK, KRK, KBNK), KPK bitbase, insufficient material and wrong-bishop draws | 1 | Default | with E2, the second rule sets and a joint retune: endgame set +14.3 ± 10.7 (534), normal openings +29.3 ± 16.6 (1000); alone with the old tables +0.7 ± 15.9 (970, 20 ms); ablation `X1_NOENDG` |
| – | `EV_ENDG2` | Special values for pawnless KQ-KR, KR-KB, KR-KN, fitted to tablebase verdicts | = `EV_ENDG` | Default | same test; ablation `X4_NOENDG2` |
| E31 | `EV_ENDG3` | Class rules of 4- and 5-piece endings in the scale factor (needs `EV_SCALE2`), checked before its class rules ("closer": the defending king nearer to the promotion square than the attacking king, one move ahead when it is to move): KRP-KR (closer and at most 3 files from the pawn; or the attacking king at most 3 squares from the pawn and the defending king at least 3: a won ending, factor 64), KBP-KB (opposite-coloured bishops; same colour and closer), KBP-KN (the defending king at most 4 squares from the promotion square with the pawn on ranks 2 .. 5, at most 2 on ranks 6 .. 7), KP-KP (the KPK bitbase without the defending pawn gives no win), KR-KP (the pawn on its rank 5 or beyond with its king at most 2 squares away, the rook side's king at least 4 from the promotion square), KNN-KP (one factor for the class); constants `E3_*` fitted to tablebase verdicts. Against the tablebases (3,000 quiet positions per class) the error falls by 69 % for KNN-KP, 18 % for KRP-KR and KBP-KN, 9 % for KBP-KB, 7 % for KR-KP and KP-KP; the other classes are unchanged | 0 | Retest | `check_eval.py` exact; `tests/t_mirror.py` and `tests/t_eval.py` pass; no SPRT yet: candidate `E31_ENDG3` |
| E2 | `EV_SCALE` | Endgame scale factor on the eg part: drawish material, opposite-coloured bishops, rook endings on one flank, lone queen, few pawns | 1 | Default | same test; with the first rule set alone +1.0 ± 15.5 (1000, 20 ms); ablation `X2_NOSCALE` |
| – | `EV_SCALE2` | Second rule set with fitted constants and class rules for drawn single-pawn endings | = `EV_SCALE` | Default | ablation `X3_SCALEV1` |
| – | `EV_SCALE6` | Rule 6 of the first rule set (few pawns) | 1 | Diagnostic | acts only with `EV_SCALE2` 0 |
| E4 | `EV_LAZY` | Lazy evaluation: return material + PST beyond `EV_LAZYT` (1000), skip the second pass beyond `EV_LAZYT2` (700) | 0 | Retest | screening only: −15.6 ± 34 (200, 20 ms, untuned tables) |
| E5 | `EV_THREAT2` | Threats: by minors, rooks and king, hanging pieces, safe pawn and pawn-push threats, restricted squares, threats on the queen; sub-switches `EV_THRMIN`, `EV_THRHANG`, `EV_THRPAWN`, `EV_THRRESTR`, `EV_THRQUEEN` | 1 | Default | +53.6 ± 24.7 (418, 20 ms); ablation `X21_NOTHREATS` |
| E6 | `EV_PINS` | Pinned pieces and a mobility area without the king, queens, pinned pieces, blocked or low pawns and squares attacked by enemy pawns; own mobility tables | 1 | Default | +27.2 ± 23.8 (500, 20 ms); ablation `X22_NOPINS` |
| E7 | `EV_KDANGER` | King danger: attacker weights, weak ring squares, safe checks per piece, pins, defending knight → 64-entry table; with `EV_KS2` (on) only its ring and counters (`EV_KS2` defaults to this switch, so `X7_NOKDANGER` turns both off) | 1 | Default | +30.0 ± 24.2 (500, 20 ms); ablation `X7_NOKDANGER` |
| E8 | `EV_PASSED2` | Passed pawns, second pass: file, king proximity weighted by rank, free and defended path, rook or queen behind | 1 | Default | +25.1 ± 22.7 (500, 20 ms); ablation `X8_NOPASSED2` |
| E9 | `EV_PAWNS2` | Backward, weak unopposed, weak lever, connected per rank, blocked on rank 5 / 6 | 0 | Closed | −9.0 ± 22.0 (500, 20 ms, tuned) |
| E10 | `EV_SHELTER` | King shelter / pawn storm tables on three files (best of the king square and the castled squares), king–pawn distance | 0 | Closed | −2.1 ± 21.9 (500); −7.6 ± 16.0 (1000), 20 ms, tuned; 4 % slower |
| E11 | `EV_PIECES2` | Piece terms: `EV_PBISH` (bishop pawns, long diagonal, bishop outpost), `EV_PMINOR` (reachable outpost, minor behind pawn, king protectors), `EV_PROOK` (closed file, trapped rook, 7th rank, connected rooks, rook behind passer), `EV_PQUEEN` (weak queen) | 0 | Borderline | +13.2 ± 23.3 (500); −7.3 ± 16.4 (1000), 20 ms, tuned; 10–14 % slower; sub-switches not tested alone |
| E12 | `EV_IMBAL` | Quadratic material imbalance (ours × ours, ours × theirs) | 0 | Closed | −28.6 ± 23.6 (500, 20 ms); tuned from zero −23.2 ± 18.8 (524, 3+0.03) |
| E13 | `EV_SPACE` | Space: safe central squares behind own pawns, weighted by piece count (only with non-pawn material ≥ `EV_SPACENPM`) | 0 | Closed | −0.7 ± 16.2 (1000, 20 ms); no information in the tuning data |
| E14 | `EV_INIT` | Initiative / complexity: passed pawns, pawn count, outflanking, infiltration, pawns on both flanks, no pieces, almost unwinnable; corrects eg towards or away from 0 | 0 | Borderline | −1.5 ± 14.1 (900, 3+0.03) with fitted constants |
| E15 | `EV_GRAIN` | Output grain: the score truncated to a multiple of `EV_GRAINS` (8) | 0 | Retest | screening only: +6.9 ± 38 (200, 20 ms) |
| E16 | `EV_R50` | Fifty-move fade (search side, section 1.2) | 0 | Retest | screening only |
| E17 | `EV_CORR` | Pawn correction history (search side, section 1.2) | 1 | Default | about +10: SPRT [0, 4] H1 at 10+0.1 in two runs (+14.4 ± 8.0, 2034; +12.1 ± 7.2, 2534); earlier form −13.2 ± 16.4 (section 1.2) |
| E20 | `EV_KLINES` | Open lines against the enemy king: open files, storming pawns, rooks and queens on files without a shelter pawn (mg only) | 1 | Default | +6.6 ± 14.0 (1000, 3+0.03); tactics neutral; ablation `X16_NOKLINES` |
| E22 | `EV_SCMG` | The endgame scale factor acts on the mg part too, more the less material is left (`m = sf + (64 − sf) · ph / 24`); without it a draw rule (sf 0) leaves ph / 24 of the mg score | 1 | Default | +8.2 ± 9.3 (2000, 3+0.03); tactics +11 positions of the hard set; ablation `X17_NOSCMG` |
| – | `EV_SCTIE` | The strong side of the scale factor when eg is exactly 0: the sign of mg instead of Black, so a position and its colour mirror get the same value (with 0, 934 of 5.2 million positions differed, by up to 56 cp) | 1 | Default | correctness fix: bench nodes and the depth-8 golden search unchanged; `tests/t_mirror.py` finds no asymmetry |
| E26 | `EV_KS2` | King safety core: ring attackers × weights, attacks next to the king, weak ring squares, safe checks per piece and unsafe check squares, blockers of either colour, flank attack and defence, mobility difference, no queen, defending knight, shelter / storm tables with castling (cached per thread), quadratic danger; replaces the `EV_KDANGER` table and the king shield (the ring and counters of `EV_KDANGER` stay); constants `KS2_*` fitted to game results (self-play and external games), conversion `KS2_MGS` / `KS2_EGS` (`T87` / `T88`) | 1 | Default | +10.1 ± 10.9 (10+0.1); predicts game results better than the default king terms on games not used for tuning; every value checked against `tests/t_ks2.py`; ablation `X20_NOKS2` |
| E32 | `EV_PAIRS` | Piece-pair values: every pair of pieces (pawn-pawn excluded) is worth a value by the two types, the colours and the relative position (`pairs_pf`, 17,280 integers fitted to reference evaluations (`CREDITS.md`), since E43 half of the way to a fit together with `kzone_pf`; written by `tools/gen_pairs.py`, expanded into `pairtab` by `init_pairs`). Kept in `mgsc` / `egsc` move by move (`pair_move`; late with `PAIRS_LAZY`, section 1.2). A fixed offset in the tuner (`pair_offset`); the tables were retuned with it (E33, E34, then E44). Needs `BB` 1 | 1 | Default | with the old tables: +46.5 ± 15.2 at 10+0.1 (1000 games); the retuned tables (E33) +20.6 ± 9.8 on top. `check_eval`, `tests/t_pairs.py`; ablation `X29_NOPAIRS` |
| E34 | `EV_PPAIRS` | Pawn-pair values (the pairs E32 leaves out): every pair of own pawns and every pair (own pawn, enemy pawn) is worth `ppv[slot]`; 942 slots by file difference 0 / 1 / 2 / 3+ and the ranks of both pawns, the files folded (`tuner/model.py` `pp_slot_own` / `pp_slot_enemy`). Linear, tuned with the other tables (E34, then E44 below); `init_ppairs` expands `ppv` into `ppt`. Part of the pawn part of `ev_side`, so the pawn cache keeps it (`EV_PHASH` follows the switch) | 1 | Default | +40 at 10+0.1 (SPRT [0, 4] against the E33 build); the layout came from an offline fit (`tuner/pp_report.py`); the same time to depth with the pawn cache. `tests/t_ppairs.py`; ablation `X30_NOPPAIRS` |
| E35 | `CORR_X` 1 | Only the correction table of the knights and bishops of both sides | 0 | Retest | no game result |
| E36 | `CORR_X` 2 | Only the correction tables of the other pieces of White and of Black | 0 | Retest | no game result |
| E37 | `CORR_X` 3 | All three tables | 1 | Default | about +10: SPRT [−4, 2] at 10+0.1 H1 on two machines (+15.4 ± 11.2, 1086 games; +13.0 ± 10.3, 1152); ablation `E37_NOCORRX` |
| E38 | `CORR_CAP` 24 | The pawn table with a larger limit (`CORR_CAP` bounds it; the candidate also raised `CORR_TOT` to 48 while its default was 32, now 64) | 0 | Retest | no game result |
| E39 | `CORR_CC` 1 | Continuation correction of the pair (move of ply − 2, move of ply − 1) | 0 | Low priority | not run: E41 went on |
| E40 | `CORR_CC` 3 | Both pairs: plies 2 and 1, plies 4 and 1, with `CORR_TOT` 32 | 0 | Low priority | not run: E41 went on (now `-DCORR_TOT=32` against the default) |
| E41 | `CORR_CC` 3, `CORR_TOT` 64 | Both pairs, the sum of all tables up to 64 cp | 1 | Default | +3.7 ± 3.4 (11,080 games, 10+0.1, SPRT [0, 4] stopped by hand at LLR +2.28); ablation `X47_NOCC` |
| E42 | `EV_KZONE` | King-zone piece values: every piece is worth `kzone_pf[zone][side][type][square]` for each of the two kings, in the frame of that king (ranks from its own side, the board mirrored to files a – d when it stands on e – h); 12 zones: files a–b / d / c × rank 1 / 2 / 3–4 / 5–8. 18,432 integers fitted to reference evaluations (`CREDITS.md`), since E43 half of the way to a fit together with `pairs_pf`; written by `tools/gen_kzone.py`, expanded into `kztab` by `init_kzone`. Kept in `mgsc` / `egsc` by `domove`; `kz_rezone` goes over the board when a king changes its zone. A fixed offset in the tuner (`kzone_offset`); the other tables were retuned with it (E44). Needs `BB` 1 | 1 | Default | 10+0.1: SPRT [0, 4] H1 (+19.7 ± 9.5, 1552 games) and a second run (+15.7 ± 11.3, 1310 games, stopped by hand), together +17.9 ± 7.3 (2862); fixed nodes (15,000): +22.7 ± 9.6 (3000 games); at 100 % +15.1 ± 9.8 (3000). +1.7 % instructions and 2 to 4 % time per node. `check_eval`, `tests/t_kzone.py`; ablation `X54_NOKZONE` |

The other numbers are not evaluation switches:

- **E3** was the combination E1 + E2.
- **E18 and E19** are `CAPHIST` 1 and 2 (section 1.2).
- **E27** is `EV_KS2` with the reference constants of its first version (`KS2_MGS` 52 / `KS2_EGS` 45; `candidates/FLAGS.txt`).
- **E21** was a joint retune of all tables: −3.8 ± 14.4 (1000, 3+0.03), and +0.3 ± 14.4 when scaled back to the default eval scale. Closed.
- **E28** was a retune of the evaluation tables. Closed.
- **E29** was a refit of the `SC_*` constants of `EV_SCALE2` with the exact model: −15.2 ± 14.0 (800, 10+0.1). Closed.
- **E30** was a package of small evaluation terms: the offline fit found no signal, so it was not built. Closed.
- **E23** was a separate scale rule for pawn endings and for pieces against pawns: −8.1 ± 14.9 (690, 3+0.03). **E24** was E22 + E23:
  +6.1 ± 9.1 (2000), less than E22 alone, so the gain came from E22. Both closed.
- **E25** is the retune of all tables on 4.8 million positions, the engine's own self-play games and the external sets (prior 500,
  `--norm-scale asm`): +9.7 ± 9.6 (2000, 3+0.03). Default; E33 replaces these tables. A retune on the own games alone moved the tables the same way, about six
  times as far: +5.0 ± 9.6 (2000).
- **E33** is the retune of all tables with `EV_PAIRS=1`, the pair table as a fixed offset, on 4.35 million positions (own games, external sets and the
  pair corpus with soft labels): +20.6 ± 9.8 against the pair build with the old tables (1810 games, 10+0.1). The explicit threat terms had counted
  what the pair table already holds. E34 replaces these tables.
- **E34** is the retune of all tables with `EV_PPAIRS=1` (the pawn-pair values a term of the tune, from 0) and `EV_PAIRS=1`, on the same positions
  (K 2.876, prior 100, `--norm-scale asm`). Bishop pair 17 / 69, tempo 17. SPRT: see E34 above. The tables are tuned for both switches on. E44 replaces
  these tables.
- **E43** is a new fit of `pairs_pf` and `kzone_pf` together, half of the way from the tables before; the other tables stay. Against the
  tables before: +10.4 ± 8.3 at 10+0.1 (2000 games, fixed length), +9.7 ± 8.4 at 15,000 nodes (4000). The pawn pairs in the same fit gave
  nothing more: −1.6 ± 8.3 (4000) against E43.
- **E44** is the retune of all tables next to E43, with `EV_KS2`, `EV_PAIRS` and `EV_KZONE` as a fixed offset, on 5.93 million positions, every label
  a game result: 0.89 million from 114,760 self-play games of the engine (20,000 nodes a move, resolved at depth 12) and 5.03 million from external
  sets (K 3.076, prior 3000, `--norm-scale asm`). 2,317 of the 3,495 values change, by 3.2 cp on average; bishop pair 16 / 71, tempo 17; held-out loss
  0.06130 → 0.06103. At 20,000 nodes: a first tune on 1.93 million of these positions, 46 % of them from the own games, +8.9 ± 8.2 against the
  tables before (4000 games); this one +3.6 ± 7.9 against that first tune (4000). 10+0.1, against the
  tables before: +6.0 ± 8.4 (2200, SPRT [0, 4] stopped by hand at LLR +0.88).

### 2.3 Infrastructure switches

| Switch | Default | What it does | Status |
|---|---|---|---|
| `EVAL_FULL` | 1 | Full evaluation (0 = material + PST, forced with `BB` 0); against material + PST +119.1 ± 29.2 (400, 40 ms) | Default |
| `HWPOPCNT` | 2 | POPCNT or plain code chosen at start-up (0 plain, 1 POPCNT only) | Speed (`S1_SWPOPCNT`) |
| `EVCACHE` | 1 | Static eval stored in the TT entry | Speed (`S0_NOEVCACHE`) |
| `EV_SFAST` | 1 | The scale factor 64 taken without `ev_scale` when no scale rule can give less (strong side with pawns on both flanks and enough of them for rule 6, not exactly one queen, no opposite-coloured bishops); `EV_SCALE2` and no `TUNE` only | Speed, same values: with the two below −1.5 % time at the same nodes on the target machine (`S6_NOEVSPEED` turns all three off) |
| `EV_KLBITS` | 1 | King-line terms counted with bitboard operations instead of a loop over three files | Speed, same values (`S6_NOEVSPEED`) |
| `EV_BRSIGN` | 1 | Strong side of the scale factor and side-to-move sign chosen without branches | Speed, same values (`S6_NOEVSPEED`) |
| `EV_FILT` | 1 | Slider lookups of the evaluation whose result is known beforehand are skipped: pins and the blockers of `EV_KS2` when no slider of the kind stands on a line of the king, a king line that the check test has looked up already; two copy loops unrolled | Speed, same values: −2.6 % instructions, −1.9 % time (20 positions, depth 13, 90 alternating runs, middle half of the ratios 0.974 .. 0.995; `S12_NOEVFILT`) |
| `EV_PHASH` | `EV_PPAIRS` (1) | Pawn cache per thread (2^`EV_PHBITS` = 2^13 entries, 512 KiB): the pawn part of each side (doubled, isolated, supported, phalanx, the passed-pawn bitboard, the pawn-pair sum of `EV_PPAIRS`); same values | Speed, same values: without it the pawn-pair sum costs about 9 % time. Ablation `S2_NOPHASH` |
| `EV_HASH` | 1 (0 with `TUNE` and `KS2VERIFY`) | Evaluation cache per thread (2^`EV_HBITS` = 2^15 entries, 256 KiB): White's score of an evaluated position, keyed by the position without the side to move, so a null-move child takes the value of its parent (with the side to move when `EV_ENDG3` is on: its rules read it); probed before the pending pair sum is added. The special endgame evaluations depend on the side to move and are not stored | Speed, same values: −6.3 % instructions, −2.5 and −2.9 % time (20 positions, depth 13, two series of 50 and 45 alternating runs, middle half of the ratios 0.963 .. 0.986). Ablation `S11_NOEVHASH` |
| `TTFIRST` | 0 (on with `STAGED`) | A TT move that `tt_pseudo` accepts is searched before any move is generated or scored; the rest is generated only if it does not cut. Changes move ordering (later scoring sees the TT subtree's history), so node counts differ; `BB` 1 only | Stage 1 of `STAGED`. Alone (`S3_TTFIRST` = `-DSTAGED=0 -DTTFIRST=1`): −2.4 % instructions per node, tree size unchanged; +1.7 ± 9.2 Elo (2 × 1000 games, 3+0.03) |
| `STAGED` | 1 | Staged move picking (implies `TTFIRST`): the TT move, then the good captures (generated alone), the killers (checked with `tt_pseudo`), then the full list for the rest, with the earlier picks swapped to its front as `pick()` leaves them. Same band order; the quiet moves are scored later. No stages at the root, in an exclusion search, or when `tt_pseudo` rejects the TT move | Default: +16.5 ± 9.2 Elo against `STAGED` 0 (2 × 1000 games, 3+0.03); −6.2 % instructions per node, tree size unchanged (900 positions, depth 11: +0.3 ± 1.9 %), +5.2 % nps in the tactics suite with the same solve rate (`S5_NOSTAGED` turns it off) |
| `CAPIDX` | 1 | `score_moves` keeps the capture-history value from the SEE-threshold lookup instead of looking it up a second time (`CAPHIST` 2, `SEE_ORD`) | Speed, same search (golden identical); −1.0 % instructions |
| `QSSEE` | 1 | Quiescence skips the second `see_ge` for a capture that `score_moves` already found to have SEE < t ≤ −`QS_SEEM` (implies `CAPIDX`; `SEE_QS`, `CAPHIST` 2, `CAP_SEEPOS` 1, no `TUNE`) | Speed, same search (golden identical); with `CAPIDX` −0.9 % time (`S4_NOSEEREUSE` turns both off) |
| `EVPRE` | 1 | A node in check (search and quiescence) asks `ev_ok` before it makes a move: a move that leaves the own king attacked is dropped without make and unmake; en passant and castling are made as before. Off without `PREPRUNE` | Default: speed, same tree. With `PPKING`: +7.1 ± 6.6 at 10+0.1 (SPRT [−3, +1] H1), nps +4.7 %. `EVPREVERIFY` (`tests/t_evpre.py`); `S8_NOEVPRE` turns both off |
| `PPKING` | 1 | `pp_ok` also decides a quiet king step (not castling), so LMP and futility drop it before the make like any other quiet move. Off without `PREPRUNE` | Default: speed, same tree (without `LMPSKIP`, see there); tested in games with `EVPRE` (above); `PPVERIFY` covers it (`tests/t_ppverify.py`) |
| `PPFAST` | 1 | `pp_ok` skips the slider lookups of its legality test for a piece on none of the lines of the own king (it cannot be pinned), and those of its check test for a piece on none of the lines of the enemy king that, as a slider, cannot reach one of them from the destination (table `qline`, built in `init_bb`). Off without `PREPRUNE` | Default: speed, same tree; −0.9 % instructions. `PPVERIFY` covers it (`tests/t_ppverify.py`); `S9_NOPPFAST` turns it off |
| `LMPSKIP` | 1 | Once the LMP count of a node that prunes (not PV, not in check, not the root, depth ≤ `PR_MAXD`) is reached, the rest of the full list is passed once: a quiet move that `pp_ok` answers "legal, no check" leaves the list and is counted in `MCNT`, "illegal" leaves it uncounted; every other move (not quiet, gives check, not decided, the excluded move) keeps its place. Needs `SEE_PQD` and `STAGED`; off with `PPVERIFY` and `ORDSTAT` | Default (it changes the tree: the later moves see the whole count at once; `S10_NOLMPSKIP` turns it off). With `EVPRE` and `PPKING`: +11.7 ± 8.1 at 10+0.1 (SPRT [−3, +1] H1). `tests/t_lmpskip.py` (`LMPSKIPVERIFY`, `STAGEVERIFY`, `MCNTVERIFY`). The same-tree checks of `SEE_PQD`, `PREPRUNE` and `PPKING` in `tools/ci_invariants.sh` run with `-DLMPSKIP=0` |
| `EV_ATTMAPS` | auto | Attack maps of both sides and the second evaluation pass; forced on by every second-pass term | – |
| `EV_TUNEMODE` | 0 | Turns off every non-linear part (lazy, initiative, grain) for tuning builds | Diagnostic |
| `EV_OSCALE` | 1024 | Scales the normal evaluation by N/1024 (test builds) | Diagnostic |

The console command `evalcfg` prints the evaluation switches of a build as a bit mask (`EV_CFG` in `src/eval.asm`; the bit
order is `FLAG_BITS` in `tuner/model.py`).

### 2.4 Constants outside the linear model

These are not tuned by `tuner/tune.py`:

| Group | Constants | Fitted by | T |
|---|---|---|---|
| King danger weights (`EV_KDANGER`; used only with `EV_KS2` 0) | `KD_WEAK` 2, `KD_QCHK` 6, `KD_RCHK` 5, `KD_BCHK` 3, `KD_NCHK` 4, `KD_UNSAFE` 1, `KD_PIN` 2, `KD_KNDEF` 3; attacker weights N 2, B 2, R 3, Q 5 (fixed) | hand-set; an integer search over all of them, with the danger table refitted for every set, found no better set | 20 .. 27 |
| Lazy thresholds (`EV_LAZY`) | `EV_LAZYT` 1000, `EV_LAZYT2` 700 | hand-set | 28, 29 |
| Initiative (`EV_INIT`) | `IN_PASSED` .. `IN_MGADD` (9 constants) | `tuner/fit_init.py` | 31 .. 39 |
| Scale rules (`EV_SCALE2`) | `SC_*` (18 constants) | `tuner/fit_scale.py`, with `EV_SCMG` 0 (before it became the default); SPSA did not move them | 40 .. 57 |
| Special endgames (`EV_ENDG2`) | `EG2_*` (7 constants) | `tuner/fit_special.py` | – |
| Endgame class rules (`EV_ENDG3`) | `E3_*` (10 constants) | a least-squares fit of the scale factor to tablebase verdicts of random quiet positions per material class; the fit script is not part of the repository | – |
| King safety core (`EV_KS2`) | `KS2_*` (28 constants, the limit `KS2_DMAX` of the danger, and `KS2_SHCBITS`, the size of the shelter cache) | a logistic fit of the static evaluation to game results (self-play and external games), made before E33, E34 and E44; `tuner/fit_ks2.py` fits them again | 87, 88 (`KS2_MGS`, `KS2_EGS`) |
| Piece-pair values (`EV_PAIRS`) | `pairs_pf` (17,280 `int16`: colour kind × type × type × 120 relative positions × mg / eg) | `tuner/fit_tables.py`, together with `kzone_pf` (E43), on reference evaluations (`CREDITS.md`), written by `tools/gen_pairs.py`; never changed by `tuner/apply_params.py` | – |
| King-zone piece values (`EV_KZONE`) | `kzone_pf` (18,432 `int16`: 12 king zones × own / enemy × type × square × mg / eg) | `tuner/fit_tables.py`, together with `pairs_pf` (E43), on reference evaluations (`CREDITS.md`), written by `tools/gen_kzone.py`; never changed by `tuner/apply_params.py` | – |

### 2.5 Rules for evaluation work

- **Tune before testing.** A term with parameters is tuned before its SPRT; an SPRT of hand-set values tests the values,
  not the idea.
- **Keep the eval scale.** Every retune or new term is scaled to the mean |eval| of the default (`tune.py --norm-scale asm`,
  or `EV_OSCALE`) before it is measured. A ±10 % eval scale costs about 30 Elo by itself, because the search margins are
  tuned for one scale.
- **A lower loss is not Elo.** On one external set (1.0 and 1.2 million positions, prior 100, `--norm-scale asm`) a refit of all tables lowered the
  held-out loss and lost at 15,000 nodes a move: 0.00058 and −37.0 ± 17.1 Elo (1000 games) after E34; 0.00066 and −40.1 ± 17.3 (1000) with
  `EV_KZONE`; half of that change 0.00054 and −13.6 ± 11.6 (2000). A refit to labels from another evaluation: 0.00035 and −29.3 ± 16.6 (1000).
- **Disabled code stays.** A rejected switch stays in the source with its tuned values, so that its candidate is the tested
  build.
- **Making a switch the default.** Change its default in the header, rebuild, run `tests/t_eval.py` and
  `tuner/check_eval.py`, and re-record every `tests/golden_depth8*.json` whose build has the switch (flags: `tests/t_golden.py`) and
  `tests/ir_node.ref` (`tools/ir_node.sh --record`). Its candidate then becomes an ablation (`-DNAME=0`).

---

## 3. Test and diagnostic builds

These flags are never set in a release build. They are set with `-DNAME` and mostly built with
`sh tests/build1.sh OUT -DNAME`. The multi-unit test builds come from `tools/build_testbuilds.sh`.

**Statistics:** a console command prints counters of the main thread.

| Flag | Command | What it counts | Used by |
|---|---|---|---|
| `ORDSTAT` | `ordstat` | Move ordering: first-move cutoff rates, cutoff move class (TT move, capture, killer, quiet), rank of the cutoff move, captures before a quiet cutoff | `tests/t_ordering.py` |
| `HSTAT` | `hstat` | History pruning: `CH_PRUNE` tests and prunes with the continuation score by class, `LMR_HIST` steps with the history by class | manual |
| `SESTAT` | `sestat` | Singular extension: tests, singular, multi-cut, neither, by depth | `tests/t_singular.py` |
| `PCVERIFY` | `pcstat` | ProbCut (with `-DPROBCUT=1`): tries, captures searched, would-be cuts, and how many the normal search refutes (no cut is made) | manual |
| `EVALPROF` | `evalprof` | Eval calls (without the hits of `EV_HASH`), rdtsc cycles, probes and hits of the pawn cache and of the evaluation cache | `tests/t_phash.py`, `tests/t_evhash.py` |
| `TBPROF` | `tbprof` | Tablebase probes of the main thread's search and their rdtsc cycles, failed probes, slow probes and the cycles of their `check_time`, moves made and table reads of the probes, root rankings and their cycles (needs `SYZYGY` 1) | `tests/t_tbspeed.py` |
| `CHSHTEST` | `chsum` | Entries of every unit's continuation history table (`CH_SHARED`) | `tests/t_chshared.py` |
| `TMCDBG` | `info string tmc ...`, `tme ...` | Soft and hard time limit of every clock-based `go`; with `TM_EFFORT` 2 the node counts and the factor of every iteration | `tests/t_tmcurve.py`, `tests/t_tmeffort.py` |
| `VOTETEST` | `info string vote ...` | Candidates and winner of the Lazy SMP vote | `tests/t_smp_vote.py` |
| `SEETEST` | `see MOVE THRESHOLD` | SEE of a single move against a threshold | `tests/t_see.py` |
| `KS2VERIFY` | `ks2v` | The values of the last `EV_KS2` evaluation, per side (Linux) | `tests/t_ks2.py` |

**Verification:** a second computation is compared with the fast path, and the engine exits with an error code on a
difference. Most of these are Linux builds.

| Flag | What it checks | Used by |
|---|---|---|
| `PPVERIFY` | Pre-make legality and check test (`PREPRUNE`) against make / unmake (exit 3) | `tests/t_ppverify.py` |
| `EVPREVERIFY` | `ev_ok` (`EVPRE`) against the make at every move of a node in check: legal / illegal must agree (en passant and castling are not decided); exit code 25 | `tests/t_evpre.py` |
| `CHKXVERIFY` | `disc_chk` (`CHKX` 1) against the mailbox after every checking move (exit 28) | `tests/t_chkx.py` |
| `CYCVERIFY` | `has_cycle` (`CYCLE` 1) against making every pseudo-legal move (exit 29); the repetition scan of `isdraw` (`REP_NULL` 0 and 1) against a scan ply by ply (exit 44) | `tests/t_cycle.py` |
| `MCPVERIFY` | Every decision of `QS_MCP`: the promotion against the move code and the piece on the destination, the recapture against the move code (none after a null move, seen from `chp`), the check against the mailbox (exit 31) | `tests/t_qsmcp.py` |
| `TTDPOISON` | The depth of the TT hit is set to −1000 before every probe: a read of it without a bound (no hit, or an entry that `TT_R50` rejects) changes the tree; the build must search the tree of the default | `tests/t_iirtt.py` |
| `QTVERIFY` | `QT_HIST`: every attack set from the cache is rebuilt and compared, in unit 0 also against the mailbox on every square (exit 32); `LMR_HIST` and `EVALDIFF_HIST` find the attack set of their node in the cache (exit 33); the history index of a move against the mailbox and the move code (exit 34) | `tests/t_qthist.py` |
| `EVQVERIFY` | The quiet test of `QS_EVQ` against the generator at every move that quiescence examines in check (exit 30) | `tests/t_evq.py` |
| `BANDVERIFY` | After every scoring of a move list, each score lies in the band of its class (TT move, killer, quiet move within ±`ORD_QMAX`, queen promotion, under-promotion, good or bad capture; the `ORD_*` constants of `src/p1_data.asm`) (exit 38) | `tests/t_ordband.py` |
| `CCVERIFY` | `CORR_CC`: every entry that the eval correction reads and the end of a node updates, rebuilt from the undo stack instead of the rows of the continuation history (exit 36); after every clear of the tables the table of every unit is 0 (exit 37); needs `CORR_CC` and `CYCLE` | `tests/t_ccorr.py` |
| `PHVERIFY` | `PAWN_HIST`: every bucket from pawn bitboards made from the mailbox (exit 39); the bucket that a scoring reads is the one of its position (exit 41); after every clear of the tables the pawn history of every unit is 0 (exit 40) | `tests/t_pawnhist.py` |
| `QCVERIFY` | `ORD_CHK`: every check-square answer of the scoring, in unit 0, against the mailbox: the moved piece on its destination, with the origin empty, attacks the enemy king; none when the side to move is in check (exit 42) | `tests/t_ordchk.py` |
| `CTVERIFY` | `CAPT_HIST`: the threat bit of every capture history index, in unit 0, against the mailbox (exit 43) | `tests/t_capthist.py` |
| `PICKVERIFY` | SIMD move pick against the scalar loop (exit 6) | with `PPVERIFY` |
| `INCHKVERIFY` | In-check hint against a fresh in-check test (exit 4 / 5) | with `PPVERIFY` |
| `CUTVERIFY` | cutNode is 0 / 1 and never set at a PV node (exit 7) | manual |
| `SEVERIFY` | Exclusion search never in check, never makes the excluded move, never stores, never searches another position (exit 8 .. 11) | `tests/t_singular.py` |
| `TTFVERIFY` | `tt_pseudo` against the generated list: an accepted move that `gen` does not write (exit 12), a rejected one that it writes (exit 13) | `tests/t_ttfirst.py` |
| `TTFEAGER` | `TTFIRST` alone (`STAGED` 0, `EV_SCMG` 0) with the list generated and scored at the start: must reproduce `golden_depth8_nostaged.json` | `tests/t_ttfirst.py` |
| `QSSEEVERIFY` | Every capture marked as losing is refused by `see_ge` too (exit 14) | `tests/t_seereuse.py` |
| `SFASTVERIFY` | Wherever `EV_SFAST` takes the scale factor 64, `ev_scale` gives 64 too (exit 17) | `tests/t_evspeed.py` |
| `EVBOUND` | Every evaluation stays below the decided band of the tablebase build, \|eval\| < `MATEB` − `MAXPLY` − 1 (exit 19; `-DEVBOUND_LIM=n` sets another limit; not with `EVALPROF`) | `tests/t_evbound.py` |
| `EVHVERIFY` | `EV_HASH`: every hit of the evaluation cache is evaluated again and compared (exit 45); `-DEVHBREAK=1` is a deliberate fault for the self-test | `tests/t_evhash.py` |
| `TBVERIFY` | Every tablebase probe leaves the position of its thread unit as it found it: key, game ply, fifty-move counter, side to move, castling rights, incremental scores, piece counts, occupancy (exit 20; needs `SYZYGY` 1) | `tests/t_syzygy.py`, `t_tbsearch.py`, `t_tbroot.py` run with this build |
| `TTR50VERIFY` | Every `TT_R50` decision equals a recomputation from the slack of the fifty-move rule (exit 21; needs `TT_R50` 1); console command `ttr50` counts decided scores, dropped ones and the decisions at slack 0 and −1 | `tests/t_ttr50.py` |
| `STAGEVERIFY` | At a node that went through all stages, every move of the list was picked exactly once (exit 15 / 16) | `tests/t_staged.py` |
| `LMPSKIPVERIFY` | `LMPSKIP`: the pass only predicts the moves it would drop; at a node that ends without a cutoff the moves the pruning dropped one by one must be the predicted ones (count, xor, sum; exit 26) | `tests/t_lmpskip.py` |
| `MCNTVERIFY` | At a node (not the root) whose full list ran out without a cutoff: move count + legal moves skipped without counting = the legal moves of the list, illegal skipped = the rest (exit 27; with or without `LMPSKIP`) | `tests/t_lmpskip.py` |
| `PAIRVERIFY` | `PAIRS_LAZY`: after every make, unmake, null move and at the entry of eval, the position block with the pending pair sum added equals `recompute_all`, and the flag `pend` is valid (exit 22); `-DPAIRBREAK=1..8` adds one of eight deliberate faults for the self-test. It covers the king-zone sum of `EV_KZONE` too | `tests/t_pairs.py`, `tests/t_kzone.py` |
| `FORCE_SSE2` | Forces the SSE2 copy of the move pick | manual |

**Test harness builds:**

| Flag | What it does | Used by |
|---|---|---|
| `UNITTEST` | Single-thread engine with a UCI option `Unit`: the search runs in thread unit k | `tests/t_units.py`, `t_units_conc.py`, `verify_units.bat` |
| `UNITBREAK` | A unit that does not receive the position, to prove that `t_units.py` fails | `tests/t_units.py` |
| `UNITPVBREAK` | A unit k ≥ 1 prints its moves as unit 0 does, from unit 0's board (the promotion letter of a move follows that board), to prove that the line test of `t_units.py` fails | `tests/t_units.py` |
| `SMPTEST` | Helpers run to their own end without stop, `CH_SHARED` forced off, unit reports | `tests/t_smp_equiv.py`, `verify_smp.bat` |
| `NOTT` | Transposition table off: concurrent searches become deterministic | `t_units_conc.py`, `t_smp_equiv.py` |
| `TTPLAIN` | Plain (not lock-free) TT stores, the variant that must fail the race test | `tests/t_ttrace.py` |
| `TTRACE` | A pause between the two TT stores to provoke races | `tests/t_ttrace.py` |
| `TTFUZZ` | TT probes return random moves | `tests/t_ttfuzz.py`, `t_ttfirst.py`, `t_staged.py` |
| `STGFUZZ` | The killers of stage 3 (`STAGED`) are random moves | `tests/t_staged.py` |
| `TUNE` | Constants read from the options `T0` .. `T104` (sections 1.3, 2.4) | `tools/spsa.py` |
| `NUMAROOT` | Linux: the folder the NUMA topology is read from, default `/sys/devices/system/node/` | `tests/t_numa.py` |
| `LPTEST` | Windows: the old static tables must be zero when they are given up (not those of a unit that searched and is then placed on its NUMA node) and become inaccessible; built with `tests/lpmock.asm` in place of the Windows calls (`tools/build_lpmock.sh`) | `tests/t_largepage.py` |
| `NOSMP` | Single-thread engine on either OS | manual |
| `WIN` | Windows target (set by the build scripts) | `build/` |

### 3.1 Using them for bug hunting

The counter builds count in the main thread only. With Threads 1 and a fixed depth the search is deterministic, so two
builds can be compared number by number, without games and without error bars. Compare the node counts first: a change
of the tree moves every share, even where no decision changed. The meaning of every counter is listed at its definition
in `src/p4_search.asm` (`ORDSTAT`, `HSTAT`, `SESTAT`, `PCVERIFY`).

```sh
sh tests/build1.sh /tmp/z_hstat -DHSTAT                       # the same for the other counter builds
printf 'uci\nposition startpos\ngo depth 12\nisready\nhstat\nquit\n' | /tmp/z_hstat
```

Each counter command prints one line after the search (`hstat`, `ordstat`, `sestat`, `pcstat`, `evalprof`). The counters
add up over all searches of one process and are not reset by `ucinewgame`: start a fresh process for each measurement, or
subtract two readings.

**By the part of the engine that changed:**

| Change | Run | What to look at |
|---|---|---|
| Move ordering: history, killers, continuation or capture history, SEE ordering | `ORDSTAT` (`tests/t_ordering.py OLD --ab NEW`, or `--ref tests/ordering_ref_*.json`) | first-move cutoff rate per depth class and node type, TT move picked first, kind and rank of the cutoff move |
| Move ordering scores: a new term of the quiet score, a new class or another value of one | `BANDVERIFY` (`tests/t_ordband.py`, also `--selftest`); the assembler checks next to the `ORD_*` constants | exit code 38; an assembler error that names the classes that overlap |
| History bonus, malus or gravity; thresholds that read the history (`CH_PRUNE`, `LMR_HIST`) | `HSTAT` | how the history values are spread around the fixed thresholds: how many moves `CH_PRUNE` drops and how many LMR steps fire. A history change that shifts these distributions also changes pruning and LMR. |
| Singular extension: margin, depth limits, multi-cut, negative extension | `SESTAT` + `SEVERIFY` (`tests/t_singular.py`) | singular / multi-cut / neither shares and the nodes of the exclusion searches per depth; any `SEVERIFY` exit is a bug |
| ProbCut margin or depth | `PCVERIFY` with `-DPROBCUT=1` | would-be cuts that the full search refutes (tactical risk) and nodes saved |
| Late-move pruning, futility, SEE pruning of quiet moves, bitboard move generation | `PPVERIFY` + `PICKVERIFY` + `INCHKVERIFY` (`tests/t_ppverify.py`, also `--selftest`) | any exit code: the pre-make test, the SIMD pick or the in-check hint disagrees with the slow path |
| `score_moves` or the move pick | `PICKVERIFY` | exit code 6 |
| Legality before the make at a node in check (`ev_ok`, `EVPRE`) | `EVPREVERIFY` (`tests/t_evpre.py`, also `--selftest`) | exit code 25 |
| The extra ply of a node in check (`CHKX`), `disc_chk` | `CHKXVERIFY` + `INCHKVERIFY` + `PAIRVERIFY` (`tests/t_chkx.py`, also `--selftest`) | exit codes 28, 4 / 5, 22 |
| Draw detection, `has_cycle`, the double extension | `CYCVERIFY`, `SEVERIFY` with `SE_DBL` (`tests/t_cycle.py`, also `--selftest`) | exit codes 29, 44, 8 .. 11 |
| Quiet evasions in quiescence (`QS_EVQ`) | `EVQVERIFY` (`tests/t_evq.py`, also `--selftest`) | exit code 30 |
| Late moves in quiescence (`QS_MCP`) | `MCPVERIFY` + `INCHKVERIFY` (`tests/t_qsmcp.py`, also `--selftest`) | exit codes 31, 4 / 5 |
| Quiet history by threats (`QT_HIST`): the attack set, its cache, the history index | `QTVERIFY` (`tests/t_qthist.py`, also `--selftest`) | exit codes 32 / 33 / 34 |
| The LMP pass of `LMPSKIP`, the move count | `LMPSKIPVERIFY`, `MCNTVERIFY`, `STAGEVERIFY` (`tests/t_lmpskip.py`, also `--selftest`) | exit codes 26 / 27, 15 / 16 |
| En passant square in the key, 50-move rule in quiescence | `tests/t_epdraw.py`, also `--selftest` | the position of python-chess; score 0 or the mate |
| Move loop pruning (`PR_PV`, `CHP_LD`, `SEE_CL`) | `tests/t_moveprune.py`, also `--selftest` | another node count without `PREPRUNE`; exit codes 26 / 27, 15 / 16 |
| Correction history (`EV_CORR`, `CORR_X`): the indexes, the correction, the update at the end of a node | `tests/t_golden.py`, `tests/t_units.py`; `CORR_X` 0: `tools/ci_invariants.sh` (build and smoke) | another tree; a unit that searches differently from unit 0 (the table is per unit; `ucinewgame` clears it) |
| Continuation correction (`CORR_CC`): the rows, the column, the entry, the clear | `CCVERIFY` (`tests/t_ccorr.py`, also `--selftest`) | exit code 36 / 37; a search after `ucinewgame` that differs from a fresh one |
| Pawn history (`PAWN_HIST`): the bucket, its cache in the scoring, the updates, the clear | `PHVERIFY` (`tests/t_pawnhist.py`, also `--selftest`) | exit code 39 / 40 / 41; a search after `ucinewgame` that differs from a fresh one |
| Check bonus (`ORD_CHK`): the check squares, their cache in the scoring, the SEE gate, the band | `QCVERIFY` with `BANDVERIFY` (`tests/t_ordchk.py`, also `--selftest`) | exit code 42 / 38 |
| Capture history by threat (`CAPT_HIST`): the bit, the attack set of the scoring and of the updates | `CTVERIFY` with `QTVERIFY` (`tests/t_capthist.py`, also `--selftest`) | exit code 43 / 32 |
| TT move before generation, staged picking, `tt_pseudo` | `TTFVERIFY`, `STAGEVERIFY`, `STGFUZZ` (`tests/t_ttfirst.py`, `tests/t_staged.py`, both with `--selftest`) | exit codes 12 / 13 (the validator), 15 / 16 (a move missing or picked twice) |
| Passing of the in-check state (null move, evasions, quiescence) | `INCHKVERIFY` | exit codes 4 / 5 |
| cutNode logic (`LMR_CUT`, `NMP_CUT`, `TTCUT_COND`, IIR, ProbCut) | `CUTVERIFY` | exit code 7 |
| `see_ge`, piece values, x-rays | `SEETEST` (`tests/t_see.py`) | mismatches against the reference exchange search |
| King safety core (`EV_KS2`): its terms, constants or shelter cache | `KS2VERIFY` (`tests/t_ks2.py`) | any value that differs from the reference |
| Piece-pair values: `domove` / `undomove`, `pair_move`, `pair_flush`, the pair table | `PAIRVERIFY` (`tests/t_pairs.py`, with its `PAIRBREAK` self-test), `tests/t_perft.py` with `verify` | exit code 22; a lazy build that searches differently from `-DPAIRS_LAZY=0` |
| King-zone values: `domove`, `kz_rezone`, `init_kzone`, `recompute_all` | `tests/t_kzone.py` (`PAIRVERIFY` with `EV_KZONE`, every move class and every zone change of a king, with a self-test of nine faults) | exit code 22; `check_eval` mismatches |
| Pawn-pair values: `init_ppairs`, the pair loop of `ev_side`, the pawn cache | `tests/t_ppairs.py` (random values, with its `PPBREAK` self-test) | `check_eval` mismatches with or without the cache; another tree with the cache |
| Evaluation cache (`EV_HASH`), or a term that reads more of the position than pieces, side to move and castling rights | `EVHVERIFY` (`tests/t_evhash.py`) | exit code 45; another tree than with `EV_HASH` 0 |
| Quiescence SEE limit (`QS_SEEM`) or the `QSSEE` mark | `QSSEEVERIFY` (`tests/t_seereuse.py`, also `--selftest`) | exit code 14: a marked capture that `see_ge` would search |
| Transposition table layout, store or probe | `TTPLAIN` / `TTRACE` (`tests/t_ttrace.py`), `TTFUZZ` (`tests/t_ttfuzz.py`) | torn entries, or an illegal TT move played or sent as ponder |
| A new per-thread variable, a unit mask, the thread units or Lazy SMP | `UNITTEST`, `NOTT` (`tests/t_units.py`, `t_units_conc.py`), `SMPTEST` (`tests/t_smp_equiv.py`), `tests/t_smp_audit.py` | a unit that searches differently from unit 0, a helper that writes shared state, a unit mask read or written with fewer than 64 bits |
| Best-move vote | `VOTETEST` (`tests/t_smp_vote.py`) | the engine's choice against the written rules |
| A `.bss` variable of any unit, the Windows platform layer or the link options of the exe | `LPTEST` (`tests/t_largepage.py`) | an address outside the `.bss` of its unit; a write to the tables of a helper unit before `Threads` includes it (`NUMA`: unless it is moved with empty tables; a unit already on large pages from an unbound `Threads` is not moved again); a label behind `LP_BSSZ`; an address that is not in the relocation table |
| Shared continuation history | `CHSHTEST` (`tests/t_chshared.py`) | which tables the helpers fill |
| Time allocation formula | `TMCDBG` (`tests/t_tmcurve.py`) | soft and hard limit against the model |
| Node share of the best move (`TM_EFFORT` 2) | `TMCDBG` (`tests/t_tmeffort.py`) | nodes that belong to no root move; a factor that is not the one of the formula |
| Evaluation terms, attack maps, pawn cache | `EVALPROF` (`tests/t_phash.py` for the cache) | rdtsc cycles per eval call A/B (the cost of a term), pawn cache hit rate, eval calls saved by `EVCACHE`. The cycle counts are noisy on a shared or virtual machine: repeat the run, and measure speed with `tests/bench_ab.py`. |

Evaluation values are checked without a special build: `tuner/check_eval.py` (engine against the Python model) and
`tests/t_eval.py` (colour symmetry, incremental against full evaluation). Run both after any change in `src/eval.asm`.

CPU compatibility is checked on the release build: `tests/t_cpu.py` (Linux; CI job `cpu-compat`). Every instruction of the ELF and the exe
must be in its list `ALLOWED` and no flag of `tzcnt` may be read, and a build with `HWPOPCNT=0` and `SIMDPICK=3` must have no POPCNT or
SSE4.1 instruction (and the exe as many of them as the ELF); golden search, evaluation, a 4-thread search and
(once) perft run under `qemu-x86_64` as `core2duo`, `phenom` and `SandyBridge` (no POPCNT / SSE4.1 / BMI1). Run it after a change that adds an instruction, a
CPUID dispatch or a use of `tzcnt`. A new instruction needs a CPUID check before it goes into `ALLOWED` (POPCNT / SSE4.1: into
`DISPATCHED`, under a switch of `PLAIN_BUILD`); data placed in the code section goes into `DATA_IN_TEXT`.

**By symptom:**

| Symptom | First check |
|---|---|
| Illegal instruction, or another result on another CPU | `tests/t_cpu.py` |
| Fixed-depth node counts changed although the change should not touch the tree | `tests/t_golden.py`, `tests/prune_ab.py same OLD NEW` (every iteration, 60 positions, depth 10), then the verification build of the touched code |
| Crash, illegal move or illegal ponder move | `PPVERIFY` + `PICKVERIFY` + `INCHKVERIFY`, `TTFUZZ`, `tests/t_memsafety.py` |
| Elo loss after a history or ordering change | `ORDSTAT` A/B, then `HSTAT` |
| Tactics loss after an extension or pruning change | `SESTAT` (extensions), `PCVERIFY` (ProbCut), then `./tactics.sh ab` |
| Lower nps after an evaluation change | `EVALPROF` cycles per call, `tests/bench_ab.py` |
| Lower nps or time to depth with tablebases | `TBPROF` with `tests/t_tbspeed.py` (cycles per probe, page faults, `SyzygyProbeLimit` 0 as the reference) |
| Results differ with Threads > 1 or between thread units | `tests/t_units_conc.py`, `SMPTEST`, `tests/t_smp_audit.py` |
| Time losses or moves that use too much of the clock | `TMCDBG`, `tests/t_tmclock.py` |
| Eval differs between engine and tuner, or by colour | `tuner/check_eval.py`, `tests/t_eval.py` |
| Eval differs after a move and its undo, or between the lazy and the immediate pair update | `tests/t_pairs.py`, `tests/t_perft.py` with `verify` |
| Lower nps, or where the time of the search goes (hot functions, cache misses, branch mispredictions, top-down) | `tests/perf_profile.sh` (Linux, perf, a real machine; the search only, so a slower build shows where it lost the time) |

---

## 4. Open work

**Retest at a longer time control**, 10+0.1 or longer, at least 2 × 1000 games:

- E4 `EV_LAZY`
- E15 `EV_GRAIN`
- E16 `EV_R50`
- E31 `EV_ENDG3` (candidate `E31_ENDG3`; on the endgame starts of `tests/endgames.epd` and on the normal book)
- `CH_SHARED` with 8 or more threads
- `SE_TTD` 3

All of these have only short time control or screening results; E31 has no game result yet.

**Search work left** (sections 1.2 and 1.4):

- an SPSA run of T93 .. T101, which were in no run so far (the list below), then an SPRT;
- T90 (`QS_SEEM`): every SEE value is a multiple of 10 cp (the piece values are), so the limit acts in steps of 10 (30 .. 39 give
  the same engine); a few values compared in games (15, 36, 100) suit it better than SPSA;
- the SPRTs [0, 4] of `SEE_PQ` 2 and of `QS_SEEM` with `QS_TTSP` were stopped before a decision; a longer run settles them;
- `CHKX_D` 9 has no test of its own on this engine's depths (6 against 9 is the next one); with `CHKX` 2 a forced mate of the tactic suites
  takes about 1.5 times the nodes of `CHKX` 0.

**Borderline, for package tests or a retune:**

- E11 `EV_PIECES2`: a faster implementation, or its cheapest sub-switch alone.
- E14 `EV_INIT`.
- `LMP_SF`, together with wider pruning depths.

**Checked offline against the E34 evaluation, no term written** (`tuner/cand_report.py`; 1.39 million positions of the tuning data, 277,000 for
validation; change of the Texel loss beyond the refit of the nearest terms; the E34 pawn pairs gained 0.00054, `EV_INIT` below):

| Candidate | Gain | Remark |
|---|---|---|
| closedness of N and R by pawns, rammed pawns and open files | 0.00000 | with pawns / 2 or the open files as the class −0.00001; with N, B, R, Q −0.00001 .. −0.00004 |
| candidate passers | 0.00000 | |
| a knight 4 or more steps from both kings | −0.000003 | |
| overloaded pieces (attacked once, defended once) | −0.000002 | |
| E11 `EV_PBISH`, `EV_PMINOR`, `EV_PROOK`, `EV_PQUEEN` | −0.000013, −0.000016, −0.000010, −0.000006 | |
| E13 `EV_SPACE` | −0.000001 | |
| E9 `EV_PAWNS2` | −0.00003 | not on the own games |
| E12 `EV_IMBAL` | −0.00006 | the same sign on every source (−0.00002 .. −0.00016); the piece-count refit alone gives −0.00008 |

`EV_INIT` (E14), constants refitted with `tuner/fit_init.py` on the E34 evaluation (1.2 million positions, 20 % validation, two independent samples
with the same constants: `IN_PASSED` 3, `IN_PAWNS` −1, `IN_OUTFL` 0, `IN_BOTH` 6 .. 8, `IN_INFIL` −5, `IN_NONPM` 26 .. 28, `IN_UNWIN` 23 .. 25,
`IN_BIAS` 0, `IN_MGADD` −8 .. −10): −0.00019 against `EV_INIT` off (95 % interval −0.00023 .. −0.00015), the result sets of games −0.00034 .. −0.00058,
the quiet-labeled set +0.00019, the soft labels +0.00058. The fit mostly lowers the evaluation of full-material positions (mean |eval| −10 % at phase 18
.. 24, −1.6 % at 8 .. 17, +0.6 % below 8): a scale by phase more than complexity knowledge, so a game test needs the eval scale checked first.

**Evaluation ideas with a signal in the tuning data but no term or test yet:**

- passed pawns on rank 5 and beyond in the middlegame (+24 cp mg in a data fit);
- protected, connected and blockaded passers (8 .. 14 cp, small; a rook or queen behind a passer is part of `EV_PASSED2`, on);

**Missing endgame knowledge:**

- value functions for KRKP, KRKB, KRKN with pawns, and KQKP;
- scale rules for KBPP-KB and KRPP-KRP.

**Search ideas not yet tried:**

- no TT cutoff near the end of the fifty-move counter (`TT_R50` covers only decided scores);
- SEE and delta piece values aligned with the evaluation's material values;
- an easy-move rule at the root;
- counting a repetition before the root as a draw only at the third occurrence.

**Search constants for SPSA:** a `-DTUNE` build declares 79 options. They fall into these groups:

`tune.bat GROUP` (Linux: `tools/tune_group.py`) runs a group with its settings: `search`, `ply`, `qsee`, `time`, `movestogo` (T91).

| Group | Options | How to set them |
|---|---|---|
| Continuous search constants (37) | T0, T1, T3 .. T5, T7 .. T11, T58, T60, T64 .. T73, T76, T78, T85, T86, T89, T92 .. T101 | one SPSA run with all of them |
| Whole plies, or steps as coarse as that (10) | T2, T6, T61, T62, T63, T74, T75, T77, T79, T102 | matches between neighbouring values |
| Quiescence SEE limit (1) | T90 | matches: every SEE value is a multiple of 10 cp |
| Time management (11) | T12 .. T16, T80 .. T84; T91 with a repeating control. A build with `TM_EFFORT` 2 has T103 and T104 instead of T15 | a run of their own at 10+0.1 or longer |
| Evaluation (20) | T40 .. T57, T87, T88 | the tuner (section 2.4) |

The 37 belong together: the margins, the reductions and the history scales act on the same moves (T7 is a threshold on what T67 and T68 build up,
T60 on T65, T66, T85 and T86). SPSA moves every constant with every game, so splitting the list costs games: in a simulation of 28 constants and 40,000
games one run was as good as or better than two or four runs that share the games. A constant that does nothing at the time control of the run only
drifts: leave it out. T66, T68 and T70 are caps that act from depth 8 to 9 on, so the run needs a time control that gets well past that depth.

Step sizes: c at the last iteration (`tools/spsa.py` prints it) about 10 to 15 % of the value; `--param` takes the c of the first iteration, 2.5 times
as much for 10,000 iterations.

T93 .. T102 were in no run so far. Effect of one change on 50 positions at depth 13, with the constants before the last run (it shows that the
constant acts, not that a change gains):

| Option | Now | Changed to | Tree changed | Nodes |
|---|---|---|---|---|
| T93 + T94, at a cutoff | 128 | 96 / 160 | 100 % | +13.4 % / −3.5 % |
| T97 | 128 | 96 / 160 | 100 % | −1.1 % / +5.0 % |
| T98 | 64 | 48 | 94 % | +3.9 % |
| T99 | 16 | 12 | 98 % | +4.1 % |
| T100 | 64 | 128 | 100 % | +2.0 % |
| T101 | 661 | 512 | 100 % | +1.2 % |
| T102 | 5 | 7 | 100 % | +8.9 % |

`SEE_MAXD` 6 and `RAZOR_MAXD` 3 need no test: one ply more changes 0 % and 4 % of the trees, because the margins are out of reach there.

Runs so far: the 28 constants up to T92 in one run of 40,000 games on the tables of E44 (section 1.3), 20 of them before that in a run of 23,000; T12 .. T16 and
T80 .. T82 at 10+0.1 (`X23_TMSPSA`, section 1.3): T13, T80 and T81 moved, the other five stayed within the noise; T89 alone at 10+0.1 stayed at
10.0 .. 10.3 over 800 games. An SPSA result becomes a default only after an SPRT. All but the first of these runs predate E33 / E34 and `EV_PAIRS` /
`EV_PPAIRS` (section 2.2); E33 changed the spread of the evaluation (`K` −8.8 %), E34 and E44 kept its scale (`--norm-scale asm`).

**Tactical depth:** the hard tactics set is limited by the effective branching factor of the search (section 1.4, batch 6).
