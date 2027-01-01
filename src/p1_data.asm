; zeval.asm - UCI chess engine in pure x86-64 assembly (no libc, no C runtime): Linux (raw syscalls) and Windows (kernel32 only)
;
; 0x88 board (master) + magic bitboards (mirror, default build; -DBB=0 = pure 0x88) | full FIDE rules (castling, en passant,
; under-promotion, 50-move, repetition, insufficient material) | legal-move search with check detection
; Movegen: bitboard pseudo-legal generator (pawn shifts, knight/king tables, classic magic lookups for sliders), legality by
;          make + attacked(); SEE on bitboards (attackers-to, x-rays by recomputing sliders when a piece leaves the occupancy)
; Search : iterative deepening, aspiration windows (a shallower root search after a fail high, ASP_RD), PVS, lock-free transposition
;          table (Zobrist, mate-score aware, 2-way buckets, aging, deep entries of older searches kept by TT_KEEP, also used in
;          quiescence), upcoming-repetition detection (CYCLE), null-move pruning, razoring, reverse futility, futility + late-move pruning,
;          LMR, killers, history split by threats (QT_HIST) and continuation history, capture history, SEE ordering and pruning,
;          quiescence with evasions (QS_EVQ) + late-move (QS_MCP) and delta pruning, Lazy SMP (up to 64 threads), Syzygy WDL / DTZ tablebases
;          of 3 .. 5 men (src/p8_tb.asm)
; Ext    : in-check extension (+1 ply for a node in check away from the leaves, CHKX), singular extension of the TT move (two plies when
;          it is clearly singular, SE_DBL)
; Eval   : tapered evaluation (src/eval.asm)
; Time   : movetime / wtime+btime(+inc, movestogo) / depth / nodes / infinite / ponder, stdin polled for "stop" and "ponderhit"
; I/O    : UCI protocol, plus a plain console mode: type moves like e2e4
;
; Build:  Linux  : nasm -f elf64 zeval.asm -o zeval.o && ld zeval.o -o zeval && ./zeval
;         Windows: nasm -f win64 -DWIN zeval.asm -o zeval_win.obj  (+ link, see build/build.sh and build/build.bat)
; Piece codes: P=1 N=2 B=3 R=4 Q=5 K=6, black = +8.  Side to move: 0 white, 8 black.
bits 64
default abs

; ---- Thread units: one copy of the search code per thread, each copy with its own state block.
; ---- The engine is assembled once per unit: nasm -DUNIT=k (k = 0 .. NUNITS-1) and the objects are linked together (build/build.sh).
; ---- Unit 0 is the whole engine (UCI, I/O, tables, the transposition table, the search code).  Units k >= 1 contain only the search
; ---- code and their own state block; everything shared is declared SHARED below (global in unit 0, extern in the others).
; ---- Plain "nasm zeval.asm" (no -D) = unit 0 alone, NUNITS = 1: the single-thread engine, same code.
%ifndef UNIT
%define UNIT 0
%endif
%ifndef NUNITS
%define NUNITS 1
%endif

; ---- Lazy SMP (release builds of both platforms).
; ---- SMP = 1: unit 0 starts helper threads (UCI option Threads) and the units k >= 1 are assembled in the HELPER flavour.
; ---- HELPER = 1: this copy of the search code runs in a helper thread: no output, no clock, no stdin, and no write to any shared variable
; ----            except the transposition table contents.  Decided at assembly time (no run-time flag: unit 0 pays nothing for it).
; ---- SMP = 0 (the -DUNITTEST test builds, and -DNOSMP = the single-thread engine on either OS): every unit keeps the full think()
; ----            (the hooks of tests/t_units.py and tests/t_units_conc.py rely on it) and the option Threads stays at 1.
; ---- Windows: the helper threads are CreateThread threads (smp_spawn / smp_stop in p7_units.asm); everything else is the Linux code.
%assign SMP 1
%ifdef UNITTEST
%assign SMP 0
%endif
%ifdef NOSMP
%assign SMP 0
%endif
%assign HELPER 0
%if SMP && UNIT != 0
%assign HELPER 1
%endif
%if SMP
%assign SMPMAX NUNITS
%else
%assign SMPMAX 1
%endif
%if NUNITS > 64
%error "at most 64 thread units (the unit masks are one qword; more would also repeat the cache colours of TLBL)"
%endif
%defstr SMPMAX_S SMPMAX
; ---- SMP_POOL 1: persistent helper threads, created when a search first needs them and waiting between searches (no thread creation and
; ---- join per "go"; waiting threads use no CPU time).  Same search.  0 = a new thread per helper and search.
%ifndef SMP_POOL
%define SMP_POOL 1
%endif
; ---- PV_FINAL 1 (UCI output only): when a search ends inside an iteration whose root line changed after the last info line (time or node
; ---- limit, stop), one more "info depth ... pv" line with the root line of the bestmove is printed before "bestmove", so the last pv starts
; ---- with the bestmove and its second move is the ponder move.  0 = no extra line.  No effect on the search.
%ifndef PV_FINAL
%define PV_FINAL 1
%endif
; ---- ROOT_INFO 1 (UCI output): a root with a single move (one legal move, or one left by go searchmoves or the tablebase ranking) is
; ---- searched instead of being answered at once without an info line, so the GUI shows a real score and depth: under a clock (wtime /
; ---- btime) for at most ROOT1_MS ms, with go movetime or a plain go for its whole time.  A root without a legal move prints
; ---- "info depth 0 score mate 0" (checkmate) or "info depth 0 score cp 0" (stalemate) before "bestmove 0000".  The bestmove is the
; ---- same.  0 = such roots are answered at once, without an info line.  go depth / go nodes / go infinite search a single move as before.
%ifndef ROOT_INFO
%define ROOT_INFO 0
%endif
%ifndef ROOT1_MS
%define ROOT1_MS 500
%endif
%define S_INFO0M "info depth 0 score mate 0"    ; the ROOT_INFO lines of a root without a legal move (lengths for every unit)
%define S_INFO0D "info depth 0 score cp 0"
%strlen S_INFO0M_L S_INFO0M
%strlen S_INFO0D_L S_INFO0D
; ---- SMP_VOTE 1: the bestmove of a Lazy SMP search is chosen by a vote over the root results of all threads (smp_vote, p7_units.asm)
; ---- instead of the main thread alone; never for "go depth".  0 = the main thread's result.
%ifndef SMP_VOTE
%define SMP_VOTE 1
%endif
; ---- SMP_TMBMC 1: the best-move-change count of the time management (TM_INST) is the mean over all threads of the search (every helper
; ---- keeps its own count, smp_bmc averages).  Threads = 1: no change.  0 = the main thread's count.
%ifndef SMP_TMBMC
%define SMP_TMBMC 1
%endif
; ---- NUMA 1 (placement only; no effect on the search): on a machine with several NUMA nodes the threads are bound to nodes and their
; ---- memory is placed with them (p9_numa.asm; option NumaPolicy).  0 = no such code and no option.
%ifndef NUMA
%define NUMA 1
%endif
%ifndef SMP_ASPSTEP
%define SMP_ASPSTEP 2               ; helper unit k starts its aspiration window with half-width ASP_W + (k mod 8) * SMP_ASPSTEP (0 = same as the main thread)
%endif

%ifdef WIN
; ---- Windows build (nasm -f win64 -DWIN).  The engine core is unchanged: every Linux
; ---- "syscall" instruction is routed to a small kernel32 shim, see p6_win.asm.
%define syscall call os_syscall
section .text align=16
section .data align=64
section .bss  align=64
%xdefine LP_BSSA bssa_ %+ UNIT      ; first and end address of the static tables of this unit (lp_tables, p6_win.asm)
%xdefine LP_BSSZ bssz_ %+ UNIT
global LP_BSSA, LP_BSSZ
LP_BSSA:
%endif
; ---- BSS_HUGE 1 (speed only): the static tables (.bss of every unit: histories, evaluation and pawn caches, piece-pair and king-zone values,
; ---- attack tables) lie on large pages.  Linux: they start on a 2 MB boundary and are marked madvise(MADV_HUGEPAGE) at the start of the program,
; ---- as TT_HUGE does for the transposition table.  Only memory that is touched is backed: the tables of a thread unit that never searches stay
; ---- untouched (unitran, clear_tables).  Windows: only for an account that holds the right "Lock pages in memory"; the tables are moved to a
; ---- large page block (lp_tables, p6_win.asm), those of a helper unit when Threads first includes it.  0 = normal pages.
%ifndef BSS_HUGE
%define BSS_HUGE 1
%endif
; ---- NUMA (Linux): the .bss of every unit starts on a 2 MB boundary.  A memory policy (p9_numa.asm) ends a mapping where its range
; ---- ends, and a large page needs its whole 2 MB inside one mapping: the policy of a unit covers whole 2 MB blocks of its own.  The
; ---- tables of unit k >= 1 begin k * 0xAC0 bytes into its first block, those of unit 0 on a 4 KB boundary (TLBL below): no two of the
; ---- 64 units hold the same table a multiple of 4 KB apart (two threads of one core would use the same L1 cache sets).
%ifndef WIN
%if BSS_HUGE && (UNIT == 0 || (NUMA && SMP))
section .bss  align=0x200000
%if UNIT != 0
    resb UNIT * 0xAC0
%endif
%else
section .bss  align=64
%endif
%endif
section .text

; ---- SEE (static exchange evaluation) switches.  Build time: nasm -DSEE_QS=0 ...   0 = off; all of them 0 = a search without SEE.
%ifndef SEE_QS
%define SEE_QS 1            ; quiescence: skip captures with SEE < -QS_SEEM (never when in check)
%endif
; ---- QS_SEEM (default 36; 0 with DEV8SEARCH): with SEE_QS, quiescence searches a capture whose SEE is at least -QS_SEEM centipawns (0 = only
; ----   a capture that loses nothing).  T90 in a -DTUNE build.  With QSSEE the mark of score_moves is set only when its threshold is <= -QS_SEEM.
; ---- QS_TTSP (default 1; 0 with DEV8SEARCH): stand pat from the table.  The score of a TT entry of the node that is not a decided score replaces the static eval
; ----   as the stand-pat value when its bound allows it: a lower bound above the eval, an upper bound below it.  The static eval stays the
; ----   base of delta pruning.
%ifdef DEV8SEARCH
%define QSDEF 0                     ; the reference search predates them
%else
%define QSDEF 1
%endif
%ifndef QS_SEEM
%if QSDEF
%define QS_SEEM 36
%else
%define QS_SEEM 0
%endif
%endif
; ---- QS_EVSEE (default 0): 1 = quiescence in check skips an evasion with SEE < -QS_SEEM once one evasion avoids a decided loss.
%ifndef QS_EVSEE
%define QS_EVSEE 0
%endif
; ---- QS_EVQ (default 1; 0 with DEV8SEARCH; ablation X41_NOQSEVQ): 1 = quiescence in check skips a quiet evasion (neither a capture, en
; ----   passant nor a queen promotion) once one evasion avoids a decided loss, the gate of QS_EVSEE.  The first evasion is always searched and
; ----   a skipped move can only lower the score of the node, so no mate is claimed that a skipped move would refute.  The capture evasions are
; ----   all searched (with QS_EVSEE 1 they keep its SEE test).
%ifndef QS_EVQ
%ifdef DEV8SEARCH
%define QS_EVQ 0
%else
%define QS_EVQ 1
%endif
%endif
; ---- QS_MCP (default 1; 0 with DEV8SEARCH; ablation X42_NOQSMCP): 1 = quiescence not in check searches a move picked after the first QS_MCN
; ----   moves of the node (every pick counts, also one that delta pruning, SEE or legality drops) only when it is a promotion, a recapture on
; ----   the square of the previous move, or a check.  The check is known after the make: a move that gives none is taken back; one that is
; ----   searched passes the answer to the child as its in-check hint.
%ifndef QS_MCP
%ifdef DEV8SEARCH
%define QS_MCP 0
%else
%define QS_MCP 1
%endif
%endif
%ifndef QS_MCN
%define QS_MCN 2                    ; QS_MCP: moves of a node that the rule leaves alone
%endif
%if QS_MCP && (QS_MCN < 1 || QS_MCN > 250)
%error "QS_MCN must be 1 .. 250"
%endif
; ---- -DMCPVERIFY (test build, QS_MCP 1): every decision of QS_MCP is checked: the promotion against the move code and the piece on the
; ----   destination, the recapture against the move code, the check against the mailbox; a difference exits with code 31 (tests/t_qsmcp.py).
%ifdef MCPVERIFY
%if QS_MCP == 0
%error "MCPVERIFY needs QS_MCP=1"
%endif
%endif
; ---- -DEVQVERIFY (test build, QS_EVQ 1): every evasion that quiescence examines is classified as for QS_EVQ and checked against the generator;
; ----   a difference exits with code 30 (tests/t_evq.py).
%ifdef EVQVERIFY
%if QS_EVQ == 0
%error "EVQVERIFY needs QS_EVQ=1"
%endif
%endif
%ifndef QS_TTSP
%define QS_TTSP QSDEF
%endif
%ifndef SEE_ORD
%define SEE_ORD 1           ; capture ordering: good / bad split by SEE (asked only when the attacker is worth more than the victim)
%endif
%ifdef DEV8SEARCH
%ifndef CAPHIST
%define CAPHIST 0           ; the reference search (DEV8SEARCH) has no capture history
%endif
%endif
%ifndef CAPHIST
%define CAPHIST 2           ; capture history (see "Capture history" below); Zeval 1.0 = 0
%endif
%ifndef CAP_BA
%define CAP_BA 107
%endif
%ifndef CAP_BMAX
%define CAP_BMAX 831
%endif
%ifndef CAP_LIM
%define CAP_LIM 8000
%endif
%ifndef CAP_SH
%define CAP_SH 13
%endif
%ifndef CAP_SEEB
%define CAP_SEEB -3
%endif
%ifndef CAP_SEESH
%define CAP_SEESH 6
%endif
%ifndef CAP_LMR
%define CAP_LMR 0              ; CAPHIST: 1 = a late capture (same conditions as LMR) with captab < CAP_LMRT is searched one ply shallower
%endif
%ifndef CAP_LMRT
%define CAP_LMRT 0
%endif
%ifndef CAP_SEEPOS
%define CAP_SEEPOS 1           ; CAPHIST 2: 0 = only bad history moves the SEE threshold
%endif
%ifndef SEE_BADLAST
%define SEE_BADLAST 1       ; losing captures are searched after the quiet moves
%endif
%ifndef SEE_PC
%define SEE_PC 1            ; main search: skip captures with SEE < -SEE_CM*depth^2 (non-PV, not in check, depth <= SEE_MAXD)
%endif
%ifndef DELTA_M
%define DELTA_M 246         ; qsearch delta pruning: skip a capture when the static eval + captured value (+ 800 for a promotion) + DELTA_M <= alpha
%endif
%ifndef SEE_CM
%define SEE_CM 20
%endif
; ---- SEE_PQ (default 2; 0 with DEV8SEARCH; ablation X26_noSEEPQ): drop a quiet move that loses material by SEE (not when it gives check).
; ----   Non-PV, not in check, after the first legal move.
; ----   1 = threshold -SEE_QM * depth, depth <= SEE_MAXD
; ----   2 = threshold -SEE_QA * lmrDepth^2: lmrDepth is the depth the move would be searched at after the late move reduction (LMRD, the
; ----       reduction table only), so a late move at little remaining depth may lose nothing, an early or deep one may give up material.
; ----       No depth limit: the square of lmrDepth sets the margin.  SEE_QNPM 1 (default): only when the side to move has a knight, bishop,
; ----       rook or queen; with pawns alone a pawn often has to be given up (a breakthrough, zugzwang), so no SEE drop there.
%ifndef SEE_PQ
%ifdef DEV8SEARCH
%define SEE_PQ 0                    ; the reference search predates it
%else
%define SEE_PQ 2
%endif
%endif
%ifndef SEE_QM
%define SEE_QM 64
%endif
%ifndef SEE_QA
%define SEE_QA 9            ; SEE_PQ 2: centipawns per lmrDepth^2 (lmrDepth 3: -81, a pawn loss is dropped; lmrDepth 6: -324, a knight loss is not); T89
%endif
%ifndef SEE_QNPM
%define SEE_QNPM 1
%endif
%ifndef SEE_MAXD
%define SEE_MAXD 6
%endif
; ---- CHK_EXT (default 0): extra extension of checking moves, one ply on top of the ply that CHKX gives the node in check (search, .noext),
; ---- only while ply < 2 * (depth of the current iteration).
; ----   0 = off     1 = checking move whose destination square is not attacked by the checked side ("safe check")     2 = every checking move
%ifndef CHK_EXT
%define CHK_EXT 0
%endif
; ---- CHKX (default 2; 0 with DEV8SEARCH; needs INCHKHINT 1, and 1 also BB 1 and PREPRUNE 1; ablation X32_NOCHKX): which
; ---- checking moves lead to the +1 ply of the node in check.  The parent decides after the make and passes 2 as the in-check hint of the
; ---- child: in check, no extra ply.  The root in check and every other node in check keep the ply.
; ----   0 = every check     1 = a check whose move has SEE >= 0, or that another piece than the moved one gives (discovered, double, castling)
; ----   2 = every check at a parent depth > CHKX_D
; ---- -DCHKXVERIFY (test build, CHKX 1): every answer of disc_chk is compared with the mailbox; a difference exits with code 28 (tests/t_chkx.py).
%ifndef CHKX
%ifdef DEV8SEARCH
%define CHKX 0
%else
%define CHKX 2
%endif
%endif
%ifndef CHKX_D
%define CHKX_D 9
%endif

%ifdef SEETEST
%define SEE_ANY 1
%elif SEE_QS || SEE_ORD || SEE_PC || SEE_PQ
%define SEE_ANY 1
%else
%define SEE_ANY 0
%endif

; ---- BB 1 (default): magic bitboards mirror the 0x88 mailbox; attacked(), gen and see_ge use them (p2b_bb.asm).  0 = the pure 0x88 engine
; ---- (another move order: other fixed-depth node counts; with -DDEV8SEARCH the reference tests/golden_depth8_0x88.json).
%ifndef BB
%define BB 1
%endif

; ---- EV_PAIRS 1 (default).  0: no piece-pair values.  1: piece-pair values: every pair of pieces on the board (pawn-pawn excluded) is worth a value that depends on the
; ---- two piece types, their colours and their exact relative position (src/eval.asm pairs_pf; fitted offline, written by tools/gen_pairs.py).
; ---- The sum is kept in mgsc / egsc together with the piece-square values (src/p2_core.asm): PREM / PADD add and remove the pairs of a piece taken
; ---- off or put on the board (pair_sum), pair_move changes the pairs of a moving piece in one pass, pair_flush adds a pending sum (PAIRS_LAZY),
; ---- recompute_all builds the sum from scratch.  Not part of the linear model of tuner/: a fixed offset (tuner/model.py pair_offset).  Needs BB=1.
%ifndef EV_PAIRS
%define EV_PAIRS 1
%endif
%if !BB
%undef EV_PAIRS
%define EV_PAIRS 0
%endif
; ---- EV_KZONE 1 (default; ablation X54_NOKZONE).  1 = king-zone piece values: every piece is worth a value by its type, its square and the zone of
; ---- each of the two kings, seen from that king's side and wing (src/eval.asm kzone_pf, written by tools/gen_kzone.py).  The sum is kept in mgsc /
; ---- egsc: domove changes the values of the pieces that moved and goes over the board when a king changes its zone (kz_rezone); recompute_all
; ---- builds it from scratch.  Not part of the linear model of tuner/: a fixed offset (tuner/model.py kzone_offset).  Needs BB=1.
%ifndef EV_KZONE
%define EV_KZONE 1
%endif
%if !BB
%undef EV_KZONE
%define EV_KZONE 0
%endif
; ---- PAIRS_LAZY 1 (speed only, same tree; only with EV_PAIRS): domove leaves the pair sum of a plain move or capture out of mgsc / egsc and sets
; ---- the unit's flag pend; eval, the next domove (and domove_null, verify_state) add it first (pair_flush).  A position that is never evaluated and
; ---- never extended costs no pair update.  Castling, en passant and promotions are updated at once, as with 0.  0 = every move updates at once.
%ifndef PAIRS_LAZY
%define PAIRS_LAZY 1
%endif
%if !EV_PAIRS
%undef PAIRS_LAZY
%define PAIRS_LAZY 0
%endif
; ---- -DPAIRVERIFY (test build, tests/t_pairs.py): pair_verify (src/p2_core.asm) runs after every domove, undomove, domove_null and undomove_null
; ---- and at the entry of eval: it adds a pending pair sum on a copy of the position block, rebuilds the block from the board (recompute_all) and
; ---- compares the two (scores, key, counts, bitboards, king squares), checks the flag pend (0 or 1; 1 only with gply >= 1 and the lazy mark of
; ---- ustack[gply - 1]), then puts the block back as it was.  Any difference: exit code 22.  The tree is not changed; about 5x slower.
; ---- -DPAIRBREAK=k (test build, with PAIRVERIFY: the self-test of tests/t_pairs.py): a deliberate fault of the lazy pair sum that the test must
; ---- find.  1 domove_null does not add the pending sum, 2 undomove does not clear pend, 3 pair_flush drops the pair of the captured piece with
; ---- the mover, 4 en passant counts as a plain move, 5 a promotion counts as a plain move, 6 recompute_all does not clear pend, 7 the pawns are
; ---- left out of a pawn's capture of a piece, 8 domove does not add the pending sum of the position it leaves.
%ifndef PAIRBREAK
%define PAIRBREAK 0
%endif
%if PAIRBREAK && !PAIRS_LAZY
%error "PAIRBREAK needs PAIRS_LAZY=1 (and EV_PAIRS=1)"
%endif

; ---- PREPRUNE 1 (speed only, same tree): a late quiet move that LMP, futility or SEE_PQ may prune is judged by pp_ok (p2b_bb.asm), which
; ---- answers "legal? gives check?" from the bitboards without making the move; king moves and castling are made, tested and unmade.
; ---- Needs BB=1.  0 = every such move is made, tested and unmade.
; ---- -DPPVERIFY (test build): every quiet move at a non-check node is checked, pp_ok against make + attacked + in_check
; ---- (tests/t_ppverify.py); a difference prints "PPVERIFY FAILED" and exits with code 3.
%ifndef PREPRUNE
%define PREPRUNE 1
%endif
; ---- EVPRE (default 1; 0 = without; speed only, same tree): a node in check (search and quiescence) asks ev_ok (p2b_bb.asm) before it makes a move.  ev_ok answers
; ---- from the bitboards whether the move would leave the own king attacked and drops such a move without make and unmake; en passant and
; ---- castling are made as before.  A pseudo-legal evasion list holds mostly illegal moves, each of which cost a make and an unmake.
; ---- Needs BB=1 and PREPRUNE=1 (off without them).  -DEVPREVERIFY (test build): ev_ok is asked for every move and compared with the make; an answer of ev_ok that the make does not
; ---- confirm (legal / illegal; en passant and castling are not decided) exits with code 25 (tests/t_evpre.py).
%ifndef EVPRE
%define EVPRE 1
%endif
; ---- PPKING (default 1; 0 = without; speed only, same tree; off without PREPRUNE): pp_ok also judges a quiet king move (not castling): legal when nothing of the enemy attacks the
; ---- destination through the occupancy without the king, and a discovered check by a slider that the king uncovers.  A late king move that LMP
; ---- or futility drops was made, tested for check and unmade; with PPKING the pre-make pruning drops it before the make like any other quiet move.
%ifndef PPKING
%define PPKING 1
%endif
; ---- PPFAST (default 1; 0 = without; speed only, same tree; off without PREPRUNE): pp_ok skips the two slider lookups of its legality test when "from" is on none of the lines of the own
; ---- king (a piece off those lines cannot be pinned), and the two of its check test when "from" is on none of the lines of the enemy king and the
; ---- mover is not a slider that could give a direct check from "to" (qline: the lines of a square on the empty board, built in init_bb).
%ifndef PPFAST
%define PPFAST 1
%endif
; ---- LMPSKIP (default 1; 0 = without; it changes the tree): the late move count of the pruning of late quiet moves (LMP) depends only on
; ----   the depth and "improving", and the move count only grows, so once the count is reached at a node that prunes (not PV, not in check, not
; ----   the root, depth <= PR_MAXD) every later quiet move that pp_ok answers "illegal" or "legal, no check" is dropped.  The first time per node
; ----   (the full list: stage 4, or a node without stages) the rest of the list is gone through once instead: such a move leaves the list now
; ----   (legal: counted in MCNT, as the pre-make pruning counts it; illegal: not counted), every other move (not quiet, gives check, not decided,
; ----   the excluded move of an exclusion search) keeps its place in the order.  That saves the pick and the trip round the loop of each.  The
; ----   same moves are dropped; the tree differs because the moves searched after that point see the whole count at once (a higher move number,
; ----   so more reduction) and because the order of equal scores can change; PPKING 0 then changes the tree too (a king step that pp_ok does
; ----   not decide stays and is counted when it is picked).  Needs SEE_PQD (SEEQDEF, so not with PPVERIFY) and STAGED; off in
; ----   an ORDSTAT build (its move positions count picks).  -DLMPSKIPVERIFY (test build): the pass only predicts the moves it would drop; the
; ----   node goes on as without LMPSKIP, and when it ends without a cutoff the moves the pruning dropped one by one must be exactly the
; ----   predicted ones (count, xor, sum of each kind), else exit code 26 (tests/t_lmpskip.py).
%ifndef LMPSKIP
%define LMPSKIP 1
%endif
; ---- SEE_PQD (default 1; speed only, same tree): with SEE_PQ 2 and PREPRUNE the SEE test of a quiet move is made only when the late move
; ---- pruning (LMP, futility) keeps the move; a move those drop is dropped whatever its SEE.  SEEQDEF = 1 when this applies.
%ifndef SEE_PQD
%define SEE_PQD 1
%endif

; ---- R50MATE 1: the 50-move rule does not hide a checkmate.  A node at half-move clock >= 100 is a draw unless the side to move is
; ---- in check without a legal move: then it is mated (a mate given on the 100th half-move ends the game before the draw can be claimed).
; ---- 0 = every node at half-move clock >= 100 is a draw.  Search and quiescence follow the same rule.
%ifndef R50MATE
%define R50MATE 1
%endif

; ---- TT_R50 (default 1; 0 with DEV8SEARCH; ablation X25_noTTR50): a decided score read from the transposition table (a mate; with SYZYGY also a
; ---- tablebase win or loss) counts only when the fifty-move counter of the node leaves room for it.  The entry may come from
; ---- another path with a lower counter: a mate d plies away needs halfm + d <= TT_R50M (100 with R50MATE, which counts a mate on
; ---- the 100th half-move; 99 without), a tablebase position k plies away needs halfm + k <= 100 (the move into it resets the
; ---- counter and must come first).  Otherwise the score is not used at all: no cutoff, and no score for EVAL_TT, NMP_TTG, ProbCut
; ---- and the singular test, as on a miss; the TT move still orders the moves.  In the search and in the quiescence search.
; ---- (The other direction stays: a score stored at a high counter, e.g. a draw by the rule, is read at a lower one as it is.)
; ---- -DTTR50VERIFY (test build, needs TT_R50 1): every decision is recomputed by ttr50_v (p4_search.asm) in another way; a
; ---- difference ends the process with exit code 21.  Console command "ttr50" prints the main thread's counters (tests/t_ttr50.py).
%ifndef TT_R50
%ifdef DEV8SEARCH
%define TT_R50 0                    ; the reference search predates it
%else
%define TT_R50 1
%endif
%endif
%ifdef TTR50VERIFY
%if !TT_R50
%error "TTR50VERIFY needs TT_R50 1"
%endif
%endif
%if R50MATE
%define TT_R50M 100
%else
%define TT_R50M 99
%endif

; ---- Speed-only switches (the search tree is identical, fixed-depth node counts do not change):
; ---- SIMDPICK  pick() = the best remaining move (the FIRST index holding the maximum score) and the same swap as the scalar loop in every variant:
; ----           5 (default) = ONE pass that carries the running maximum and its index per lane (no second scan loop), SSE4.1 (pmaxsd / pminsd)
; ----             when the CPU has it, else SSE2: the choice is made at start-up (CPUID leaf 1, ECX bit 19; -DFORCE_SSE2 = test build that
; ----             always takes the SSE2 copy).  3 = that pass with SSE2 only, 4 = with SSE4.1 only (needs a CPU with SSE4.1).
; ----           1 = SSE2 maximum, then a scan for its first index, 2 = the same with pmaxsd (SSE4.1), 0 = the scalar loop.
; ----           score_moves writes 4 sentinels (INT_MIN) behind the score list.  -DPICKVERIFY (Linux test build) runs the scalar loop in every
; ----           pick() call and compares the index (exit code 6 on a difference).
; ---- INCHKHINT 1 (default) = the child node does not ask in_check again: search() takes r8d, qsearch() edx = "side to move is in check"
; ----           (0 / 1, -1 = not known = compute; search() also 2 = in check, but without the extra ply, CHKX), the parents pass what they already
; ----           know (L_GIVES of the move just made, 0 after a null move).
; ----           0 = every node asks in_check itself.  -DINCHKVERIFY (Linux test build) asks in_check anyway and compares (exit code 4 / 5).
%ifndef SIMDPICK
%define SIMDPICK 5
%endif
%ifndef INCHKHINT
%define INCHKHINT 1
%endif
%if CHKX && INCHKHINT == 0
%error "CHKX needs INCHKHINT=1 (or give -DCHKX=0)"
%endif
%if CHKX == 1 && (BB == 0 || PREPRUNE == 0)
%error "CHKX 1 needs BB=1 and PREPRUNE=1"
%endif

; ---- Search switches: build-time defines (-DNAME=value, e.g. NASMFLAGS="-DRAZOR=0" sh build/build.sh).  TTPREFETCH is speed only (same
; ---- tree); cutNode is carried through the search.
; ---- On by default, a group of 16 switches: TM_STAB TM_FALL TM_INST TM_EFFORT RAZOR RFP_EXT FUT_LMRD NMP_TTG TTCUT_COND LMR_CUT
; ----   LMR_IMPR(=1) LMR_HIST LMR_TTC LMR_RES EVAL_TT NMP_CUT.  -DDEV8SEARCH sets each of them that is not given on the command line to 0, and
; ----   CAPHIST, CONTHIST, SING and B2_TTH / B2_BEST / B2_PRM too (TT_R50, SEE_PQ, QS_SEEM, QS_TTSP, QS_EVQ, QS_MCP, CHKX, SE_DBL, CYCLE, TT_KEEP, ASP_RD,
; ----   QT_HIST and CORR_CC default to 0 there, CORR_TOT to 32): the reference search of tests/golden_depth8_dev8search.json.
; ---- Off by default: IIR_CUT, IIR_HIT, IIR_TTD, NMP_VER (acts only at depth >= 14), PROBCUT, SEEKM, QS_EVSEE, LMR_BADCAP, LMR_MINM 3, LMR_IMPR 2,
; ----   CAP_LMR, CH_LMR, LMP_SF, CHK_EXT, NEG_EXT, SE_NOSP, PR_PV, CHP_LD, SEE_CL,
; ----   REP_NULL, PAWN_HIST, CAPT_HIST, ORD_CHK, EVALDIFF_HIST, CH_SHARED, EV_R50, TM_INCD.
; ---- Description of the switches:
; ----   TTPREFETCH 1  domove / domove_null prefetch the transposition table bucket of the NEW hash key (same address arithmetic as tt_probe)
; ----   -DCUTVERIFY (test build): a PV node that gets cutNode = 1, or a cutNode value other than 0 / 1, exits with code 7
; ---- LMR modifiers (integer plies; each one only changes the reduction R of a late quiet move, R stays inside 0 .. newdepth-1):
; ----   LMR_CUT 1    cut node: R + LMR_CUTP (default 1)              LMR_IMPR 1  not improving: R + 1   (2: improving also R - 1)
; ----   LMR_HIST 1   quiet non-killer move: history > +LMR_HT R - 1, history < -LMR_HT R + 1 (LMR_HT 8575, history range +-16000)
; ----   LMR_TTC 1    the TT move captures or queens: R + 1           LMR_MINM n  first reduced move number (default 4; 3 = one move earlier)
; ----   LMR_BADCAP 1 captures that SEE sorted behind the quiet moves (bad captures) are reduced too (R from the same table)
; ----   LMR_RES 1    after a reduced search that beat alpha: score > best + LMR_DEEPM + 2 * newdepth -> re-search 1 ply deeper;
; ----                score < best + LMR_SHALM -> 1 ply shallower than the unreduced depth
; ---- Continuation history (CONTHIST 1): every unit keeps chtab[prev piece][prev to][piece][to] (12 x 64 rows of 12 x 64 int16, 1.2 MB).  chp[ply + 2]
; ----   = the row of the move made at ply on the current path (search, null move: chdummy, qsearch; plies -2 and -1: chdummy).  A quiet move is
; ----   ordered by 2 * histtab + row(ply - 1)[piece][to] + row(ply - 2)[piece][to] (within +-ORD_QMAX, see the move ordering scores); a quiet cutoff gives the
; ----   bonus of the history to both rows and the malus to the rows of the quiet moves searched before it (same gravity and +-16000 bounds;
; ----   chdummy is never updated).  LMR_HIST: CH_LMR 0 histtab against +-LMR_HT as before, CH_LMR 1 the ordering score against +-LMR_HTC.
; ----   ucinewgame clears the rows of the units that searched since the last clear.
; ----   CH_PRUNE 1: a late quiet non-killer move of a non-PV node at depth <= CH_PD (3) is dropped when row(ply - 1) + row(ply - 2) < -CH_PM (2795) * depth.
; ----   CH_BL 1: the continuation bonus is min(CH_BA * depth, CH_BMAX) instead of the history bonus min(HIST_BA * depth^2, HIST_BMAX).
; ----   Defaults: CONTHIST 1, CH_PRUNE 1, CH_BL 1, CH_LMR 0.
; ---- Capture history (CAPHIST 1): every unit keeps captab[piece code][to][victim type] (16 x 128 x 8 int16, 0x88 squares, 32 KB).  A capture
; ----   cutoff gives the capture bonus min(CAP_BA * depth, CAP_BMAX) to the capture; the captures searched before the cutoff move get the malus
; ----   (also when a quiet move cuts).  Gravity h += b - h * |b| / 2^CAP_SH, bounds +-CAP_LIM.  The ordering adds captab to the MVV-LVA score of
; ----   good and bad captures (the bands stay apart: good above the killers, bad below every quiet move).  En passant counts as a pawn capture;
; ----   under-promotions are never scored or updated.  ucinewgame clears captab of every unit.
; ----   CAPHIST 2 also moves the good / bad split of score_moves (SEE_ORD): a capture is good when SEE >= CAP_SEEB - (captab >> CAP_SEESH) (-3 and
; ----   6: -3 +-125 cp; BxN with the knight defended, SEE -10, needs captab >= 448).  Good history keeps a capture that loses a little in front of the
; ----   quiet moves, bad history sends an even or slightly winning capture behind them.  A capture whose attacker is worth no more than the victim
; ----   skips SEE only when its history is not negative.  Default: CAPHIST 2 (Zeval 1.1; Zeval 1.0 = 0; -DDEV8SEARCH forces 0).
; ---- Null move:  NMP_CUT 1 only at cut nodes    NMP_TTG 1 skip when the TT proves score < beta (upper bound, depth >= depth - R)
; ----             NMP_RB / NMP_EDIV  R = NMP_RB + depth / 4 + min(599, eval - beta) / NMP_EDIV (defaults 3 / 145)
; ----             NMP_VER 1  at depth >= NMP_VERD (14): verification search with the null move disabled for 3/4 of the null-search depth (zugzwang safety)
; ---- Static eval / pruning:  EVAL_TT 1  eval used by razoring / RFP / NMP / futility = TT score when its bound allows it ("improving" keeps the raw eval)
; ----   RAZOR 1  non-PV, depth <= RAZOR_MAXD (3): eval + margin < alpha -> qsearch, return it if it stays below alpha.  margin = RAZOR_B + RAZOR_M * depth * depth
; ----            (RAZOR_SQ 1, default: 380 / 1130 / 2380 cp) or RAZOR_B + RAZOR_M * depth (RAZOR_SQ 0)
; ----   RAZOR_MATE 1  no razoring when alpha is a mate score (>= MATEB): there the test always passes and the qsearch cannot find a
; ----            quiet mate, so a shorter mate below a found one was cut away (the mirror of the beta guard RFP already has)
; ----   RFP_EXT 1  RFP only if there is no TT move or it is a capture or a queen promotion, and returns (RFP_BB * beta + (1024 - RFP_BB) * eval) / 1024 instead of eval - margin
; ----   IIR_CUT 1  IIR only at PV / cut nodes and depth >= IIR_MIND (6)       TTCUT_COND 1  TT cutoff needs (cutNode == (ttScore >= beta)) or depth > 4
; ----   FUT_LMRD 1 futility pruning on lmrDepth = depth - 1 - R(depth, move number) instead of the plain depth (also in the pre-make test)
; ----   EVALDIFF_HIST 1  history of the opponent's last quiet move is nudged by the change of the static eval, EDH_M per unit
; ---- Time management (main thread only, real clock only: go wtime / btime; movetime / depth / nodes / infinite are never touched):
; ----   TM_STAB 1  best move unchanged for TM_STABN (8) iterations -> shorter          TM_FALL 1  score falling against the previous iteration / search -> longer
; ----   TM_INST 1  best move changes (decaying count) -> longer                           TM_EFFORT 1  best move got >= 93 % of the iteration's nodes (depth >= 10) -> shorter; 2: see TM_EFFB
; ---- Static eval adjustments in the search (EV_R50 default 0, EV_CORR default 1; applied after the eval cache, so the cached eval stays a function of the position):
; ----   EV_R50 1   eval -= trunc(eval * halfmove clock / EV_R50C) (EV_R50C 200): the eval fades towards 0 as the fifty-move rule comes closer
; ----   EV_CORR 1  (default; 0 = without) pawn correction history: per thread unit and side to move, 2^CORR_BITS (14) entries (int16, 1/256 cp) indexed by a hash of
; ----              both pawn bitboards (black's multiplied by its own odd constant before the two are combined, so that no white pawn and black
; ----              pawn cancel); eval += the entry rounded to cp.  At the end of a search node (not in check, best move not a capture (en passant and a queen promotion count as one), no mate
; ----              score, the bound does not contradict the direction): bonus = clamp((best - eval) * min(depth, 8) * 2^(5 - CORR_RS),
; ----              +-CORR_BMAX), entry += bonus - entry * |bonus| / CORR_LIMIT, clamped to +-CORR_LIMIT (CORR_CAP cp).  One update at depth 8
; ----              moves the entry by 2^-CORR_RS of the error (CORR_RS 3, default: 1/8; 5: 1/32; 0: all of it).  Cleared with the other tables (ucinewgame / Clear Hash).
; ---- -DTUNE (test build, never the release): options T0 .. T104 (integers, negative ones too) overwrite the numeric parameters in the table
; ----   tune_def (p5_main.asm; the index is the second argument of LOADT at each use); with TUNE off the parameters are immediates.
; ----   "uci" declares the options of the slots this build uses (TUSE), so a slot behind a switch that is off is not offered.
; ----   One binary serves --optA / --optB of tests/match.py and SPSA.
%ifndef TTPREFETCH
%define TTPREFETCH 1
%endif
%ifndef EV_R50
%define EV_R50 0
%endif
%ifndef EV_R50C
%define EV_R50C 200
%endif
%if EV_R50C < 1
%error "EV_R50C must be at least 1 (a divisor)"
%endif
%ifndef EV_CORR
%define EV_CORR 1
%endif
%ifndef CORR_BITS
%define CORR_BITS 14
%endif
%ifndef CORR_RS
%define CORR_RS 3                   ; EV_CORR: one update at depth 8 moves the entry by 2^-CORR_RS of the error (0 .. 5)
%endif
%ifndef CORR_CAP
%define CORR_CAP 16                 ; EV_CORR: the largest correction in cp (1 .. 127)
%endif
%if CORR_RS < 0 || CORR_RS > 5
%error "CORR_RS must be 0 .. 5"
%endif
%if CORR_CAP < 1 || CORR_CAP > 127
%error "CORR_CAP must be 1 .. 127 (cp)"
%endif
%define CORR_LIMIT (CORR_CAP * 256)  ; entry bound in 1/256 cp (int16)
%define CORR_BMAX (CORR_LIMIT / 4)   ; update bound
; ---- CORR_X (default 3; 0 = the pawn table only; needs EV_CORR; 0 with BB 0): more correction tables, each [side to move][2^CORR_BITS] int16 like the pawn table, indexed by a hash of the
; ----   placement of other pieces, summed with the pawn entry (the total at most CORR_TOT cp), every table updated with the same error (search result - the
; ----   eval the search used), at the rate 2^-CORR_RSX.  Bit 0 = minor pieces (knights and bishops of both sides), bit 1 = the other pieces of White and
; ----   of Black (two tables: knights, bishops, rooks, queens and the king of that side).  Candidates E35 .. E38.
%ifndef CORR_X
%define CORR_X 3
%endif
%ifndef CORR_RSX
%define CORR_RSX 4
%endif
%ifndef CORR_TOT
%ifdef DEV8SEARCH
%define CORR_TOT 32                  ; (the reference search keeps the bound it was recorded with)
%else
%define CORR_TOT 64
%endif
%endif
; ---- CORR_SC (T97): the sum of the entries counts CORR_SC / 128, before the limit CORR_TOT (T98); with CORR_X or CORR_CC only
%ifndef CORR_SC
%define CORR_SC 128
%endif
%if CORR_X < 0 || CORR_X > 3
%error "CORR_X must be 0 .. 3 (bit 0 minor pieces, bit 1 the other pieces of each side)"
%endif
%if CORR_RSX < 0 || CORR_RSX > 5
%error "CORR_RSX must be 0 .. 5"
%endif
%if CORR_X
%define CORR_NT 4                    ; tables in corrtab: pawn, minor, White's other pieces, Black's other pieces
%else
%define CORR_NT 1
%endif
; ---- CORR_CC (default 3; 0 with DEV8SEARCH, with BB 0, EV_CORR 0 or CONTHIST 0; given with -D it needs both; ablation X47_NOCC):
; ----   continuation correction.  One table per unit, cctab[768][768] int16 (1/256 cp, 1.2 MB), laid out as chtab: the row is (piece, to)
; ----   of an earlier move of the path, the column (piece, to) of the last move; the rows come
; ----   from chp, so a missing move (a null move, a ply before the root) leaves the pair out.  Bit 0 = the pair (move of ply - 2, move of ply - 1),
; ----   bit 1 = (move of ply - 4, move of ply - 1).  The entries join the sum of the other tables (at most CORR_TOT cp) and learn the same error at
; ----   the rate 2^-CORR_RSX, within +-CORR_LIMIT.  A make prefetches the entries of its child (cc_pf).
%ifndef CORR_CC
%define CORR_CC_DEF                  ; not given with -D: 0 below without EV_CORR or CONTHIST
%ifdef DEV8SEARCH
%define CORR_CC 0
%else
%define CORR_CC 3
%endif
%endif
%if CORR_CC < 0 || CORR_CC > 3
%error "CORR_CC must be 0 .. 3 (bit 0 the pair of plies 2 and 1, bit 1 the pair of plies 4 and 1)"
%endif
%ifdef DEV8SEARCH            ; reference search: the 16 switches of that group are 0 unless given explicitly with -D
%ifndef CONTHIST
%define CONTHIST 0           ; no continuation history in the reference search
%endif
%ifndef SING
%define SING 0               ; nor a singular extension
%endif
%ifndef TM_STAB
%define TM_STAB 0
%endif
%ifndef TM_FALL
%define TM_FALL 0
%endif
%ifndef TM_INST
%define TM_INST 0
%endif
%ifndef TM_EFFORT
%define TM_EFFORT 0
%endif
%ifndef RAZOR
%define RAZOR 0
%endif
%ifndef RFP_EXT
%define RFP_EXT 0
%endif
%ifndef FUT_LMRD
%define FUT_LMRD 0
%endif
%ifndef NMP_TTG
%define NMP_TTG 0
%endif
%ifndef TTCUT_COND
%define TTCUT_COND 0
%endif
%ifndef LMR_CUT
%define LMR_CUT 0
%endif
%ifndef LMR_IMPR
%define LMR_IMPR 0
%endif
%ifndef LMR_HIST
%define LMR_HIST 0
%endif
%ifndef LMR_TTC
%define LMR_TTC 0
%endif
%ifndef LMR_RES
%define LMR_RES 0
%endif
%ifndef EVAL_TT
%define EVAL_TT 0
%endif
%ifndef NMP_CUT
%define NMP_CUT 0
%endif
%ifndef B2_TTH
%define B2_TTH 0
%endif
%ifndef B2_BEST
%define B2_BEST 0
%endif
%ifndef B2_PRM
%define B2_PRM 0
%endif
%endif
%ifndef LMR_CUT
%define LMR_CUT 1
%endif
%ifndef LMR_CUTP
%define LMR_CUTP 1
%endif
%ifndef LMR_IMPR
%define LMR_IMPR 1
%endif
%ifndef LMR_HIST
%define LMR_HIST 1
%endif
%ifndef LMR_HT
%define LMR_HT 8575
%endif
%ifndef LMR_TTC
%define LMR_TTC 1
%endif
%ifndef CONTHIST
%define CONTHIST 1          ; continuation history (0 = without): quiet moves are ordered by history + the history of
%endif                      ; (piece, to) after the previous move and after the move before it; see "Continuation history" below
%ifndef LMR_HTC
%define LMR_HTC 16000       ; LMR_HIST threshold with CONTHIST and CH_LMR 1 (the ordering score: range +-64000)
%endif
%ifndef CH_PRUNE
%define CH_PRUNE 1          ; CONTHIST: a late quiet move of a non-PV node at depth <= CH_PD is pruned when row(ply-1) + row(ply-2) < -CH_PM * depth
%endif
%ifndef CH_PD
%define CH_PD 3
%endif
%ifndef CH_PM
%define CH_PM 2795
%endif
%ifndef CH_BL
%define CH_BL 1             ; CONTHIST: 1 = the continuation bonus is min(CH_BA * depth, CH_BMAX) (0 = the history bonus min(HIST_BA * depth^2, HIST_BMAX))
%endif
%ifndef CH_BA
%define CH_BA 194
%endif
%ifndef CH_BMAX
%define CH_BMAX 1626
%endif
%ifndef CH_LMR
%define CH_LMR 0            ; CONTHIST: 0 = LMR_HIST looks at histtab only (as without CONTHIST), 1 = at the whole ordering score
%endif
; ---- CH_SHARED (default 0): one continuation-history table for all threads of a Lazy SMP search: the helpers read and update the main thread's
; ---- chtab (address in chbase, as the transposition table through ttbase).  Updates are plain 16-bit stores (two threads may lose an update).
; ---- Threads = 1 searches exactly as with 0; -DSMPTEST (tests/t_smp_equiv.py) forces 0.  0 = every thread has its own table.
%ifndef CH_SHARED
%define CH_SHARED 0
%endif
; ---- TM_INCD (default 0; real clock only): when an iteration ends past half of the time to the stop of the time management, the next
; ---- iterations do not go deeper: each raises a search-again counter c and searches at max(1, depth - 3 * (c + 1) / 4).  Main thread only;
; ---- go depth / movetime / infinite are unchanged.  0 = every iteration one ply deeper.
%ifndef TM_INCD
%define TM_INCD 0
%endif
; ---- TM_CURVE 1 (real clock without movestogo only): the time per move follows the game ply.  0 = clock / 28 + 3/4 inc.
; ----   rem    = clock + inc * (TMC_H - 1) - overhead * TMC_H                (at least 1: the time of the next TMC_H moves)
; ----   share  = TMC_F0 + (TMC_F1 - TMC_F0) * min(gameply, TMC_PM) / TMC_PM    (1/10000 of rem; rises over the first TMC_PM plies of the game)
; ----   target = min(share * rem / 10000, clock / TMC_CAP), at least 1 ms;   softlim = 2 * target  (the stop rule stops at softlim / 2 * F)
; ---- The game ply is the FEN's fullmove number (2 * (n - 1), + 1 with Black to move) + the moves of the position command.  The shares do
; ---- not depend on the length of the clock.  The hard limit (4 * softlim, at most 56 % of the clock) and the TM_STAB / TM_FALL / TM_INST /
; ---- TM_EFFORT factors stay; movestogo, movetime, depth, nodes and infinite are not affected.
; ---- -DTMCDBG (test build): "info string tmc <gameply> <clock> <inc> <softlim> <hardlim>" for every clock based go (tests/t_tmcurve.py);
; ---- with TM_EFFORT 2 also "info string tme <depth> <nodes of the best move> <nodes of all root moves> <nodes> <F before the rule> <F after it>" for every
; ---- iteration that asks for the time factor (tests/t_tmeffort.py).
%ifndef TM_CURVE
%define TM_CURVE 1
%endif
%ifndef TMC_F0
%define TMC_F0 132
%endif
%ifndef TMC_F1
%define TMC_F1 288
%endif
%ifndef TMC_PM
%define TMC_PM 60
%endif
%ifndef TMC_H
%define TMC_H 40
%endif
%ifndef TMC_CAP
%define TMC_CAP 10
%endif
%if TMC_F1 < TMC_F0 || TMC_PM < 1 || TMC_H < 1 || TMC_CAP < 1
%error "TM_CURVE needs TMC_F1 >= TMC_F0 and TMC_PM, TMC_H, TMC_CAP >= 1 (the release build divides unsigned)"
%endif
; ---- TM_MTG 1 (real clock with movestogo): the stop point at F = 1 is TMM_K / 1024 of the even share of the time to the next control.
; ----   m      = min(max(movestogo, 1), 50)
; ----   rem    = clock + inc * (m - 1) - overhead * m                       (at least 1: the time of the m moves to the control)
; ----   target = rem * TMM_K / 1024 / m, at least 1 ms;   softlim = 2 * target  (the stop rule stops at softlim / 2 * F, as with TM_CURVE)
; ---- The hard limit (4 * softlim, at most 56 % of the clock) and the TM_STAB / TM_FALL / TM_INST / TM_EFFORT factors stay.  A move uses
; ---- about 1.3 to 1.4 times its stop point (the factors and the last iteration), so TMM_K 768 spends close to the even share.
; ---- 0 = softlim = clock / (m + 1) + 3/4 inc, at most clock / 4: the stop at half of that, about half of the even share.
%ifndef TM_MTG
%define TM_MTG 1
%endif
%ifndef TMM_K
%define TMM_K 768                   ; TM_MTG: stop point at F = 1 in 1/1024 of the even share (T91)
%endif
%if TM_MTG && (TMM_K < 1 || TMM_K > 4096)
%error "TMM_K must be 1 .. 4096"
%endif
; ---- SING 2: singular extension of the TT move.  At a node that is not the root, not in check and not itself an exclusion search, when the
; ---- first move is the TT move, depth >= SE_MIND, the TT entry is a lower (or exact) bound with depth >= depth - SE_TTD and no mate score, and
; ---- ply < 2 * iteration depth: the same node is searched again WITHOUT the TT move (the "exclusion search", sexcl / L_EXCL) at depth
; ---- (depth - 1) / 2 on the null window around singularBeta = ttScore - SE_M * depth.  In the exclusion search: no TT cutoff, no TT store,
; ---- no EVAL_TT, no null move and no EVALDIFF_HIST (called with nullok = 0), no nested test; "no legal move left" returns alpha.
; ----   value < singularBeta              -> the TT move is singular: searched one ply deeper (SING 2)
; ----   value >= singularBeta >= beta     -> multi-cut: the node returns singularBeta at once (SING 2)
; ----   neither, NEG_EXT 1: ttScore >= beta -> the TT move is searched one ply SHALLOWER (negative extension); NEG_EXT 2: also at an
; ----   expected cut node (L_CUT) whatever ttScore.  0 = off.
; ---- 0 = off.  1 = the exclusion search runs but its result is not used (cost only).  2 = extension and multi-cut.
; ---- -DSESTAT (test build): counters of the main thread, console command "sestat" (tests/t_singular.py).  -DSEVERIFY (test build): an
; ---- exclusion search that is in check (exit code 8), makes the excluded move (9), reaches the TT store (10) or searches another position (11)
; ---- ends the process at once.
%ifndef SING
%define SING 2
%endif
%ifndef SE_MIND
%define SE_MIND 6
%endif
%ifndef SE_TTD
%define SE_TTD 2
%endif
%ifndef SE_M
%define SE_M 4
%endif
%ifndef SE_MC
%define SE_MC 1              ; SING 2: 0 = no multi-cut (the extension only; diagnosis)
%endif
; ---- SE_DBL (default 6; 0 with DEV8SEARCH and with SING other than 2; ablation X35_NOSEDBL): centipawns; a TT move whose exclusion search
; ---- fails more than SE_DBL (T92) below singularBeta is extended by two plies at a node that is not PV, at most SE_DBLN times on one path.
; ---- 0 = always one ply.
%ifndef SE_DBL
%ifdef DEV8SEARCH
%define SE_DBL 0
%else
%define SE_DBL 6
%endif
%endif
%if SING != 2
%undef SE_DBL
%define SE_DBL 0
%endif
%ifndef SE_DBLN
%define SE_DBLN 6
%endif
; ---- CYCLE (default 1; 0 with DEV8SEARCH; ablation X36_NOCYCLE): 1 = a node that can repeat an earlier position with one move is worth at
; ---- least a draw: alpha is raised to 0 before the node is searched (has_cycle in p3_cmd.asm; cyc_key / cyc_mv: the key difference of every
; ---- reversible piece move).
%ifndef CYCLE
%ifdef DEV8SEARCH
%define CYCLE 0
%else
%define CYCLE 1
%endif
%endif
; ---- REP_NULL (default 0; candidate X52_REPNULL): 1 = the repetition scan of isdraw (p3_cmd.asm) stops at a null move, as has_cycle does: a
; ---- position that equals an earlier one only because a side passed is no repetition.  0 = the scan goes on past it.  CYCVERIFY checks both.
%ifndef REP_NULL
%define REP_NULL 0
%endif
; ---- TT_KEEP (default 1; 0 with DEV8SEARCH; ablation X37_NOTTKEEP): 1 = tt_store on an entry of the same position: an exact score always
; ---- replaces it; another score replaces it unless the entry is more than 3 plies deeper, whatever its age; a deeper entry that stays takes
; ---- the new best move and the current age.
; ---- 0 = an entry of an older search is always replaced, and a deeper entry that stays is left as it is.
%ifndef TT_KEEP
%ifdef DEV8SEARCH
%define TT_KEEP 0
%else
%define TT_KEEP 1
%endif
%endif
; ---- ASP_RD (default 1; 0 with DEV8SEARCH; ablation X38_NOASPRD): 1 = the root search after a fail high is one ply shallower (per fail
; ---- high, not for a decided score), and a fail low also pulls beta to the middle of the window and searches at the full depth again.
%ifndef ASP_RD
%ifdef DEV8SEARCH
%define ASP_RD 0
%else
%define ASP_RD 1
%endif
%endif
; ---- SE_NOSP (default 0): 1 = no razoring and no reverse futility in an exclusion search: the other moves are really searched before the TT move
; ---- is called singular or not.  (The null move and the TT eval are off there with 0 too.)
%ifndef SE_NOSP
%define SE_NOSP 0
%endif
; ---- PROBCUT 1: at a node that is not PV, not the root, not in check, not an exclusion search, depth >= PC_MIND and beta not a mate score:
; ---- every capture whose SEE reaches pcBeta - eval (pcBeta = beta + PC_M, eval = the raw static eval) is made and searched on the null
; ---- window around pcBeta, first by quiescence, then (if that holds) at depth - PC_R.  A result >= pcBeta that is not a mate score is
; ---- stored as a lower bound at depth - PC_R + 1 and the node returns result - PC_M.  Skipped when the TT entry has an upper bound below
; ---- pcBeta at depth >= depth - 3.  0 = off.  -DPCVERIFY (test build): no cut; the normal search runs and counts whether the node really
; ---- fails high (console command "pcstat", see PCVERIFY in p4_search.asm).
%ifndef PROBCUT
%define PROBCUT 0
%endif
%ifndef PC_MIND
%define PC_MIND 5
%endif
%ifndef PC_M
%define PC_M 50
%endif
%ifndef PC_R
%define PC_R 4
%endif
%ifndef NEG_EXT
%define NEG_EXT 0            ; SING 2: negative extension of a TT move that is neither singular nor a multi-cut (see above)
%endif
; ---- TTFIRST 1: a node (not the root, not an exclusion search) whose TT move passes tt_pseudo (p2b_bb.asm: "the move is in gen's list", checked
; ---- on the bitboards without generating anything) searches that move FIRST, before any move is generated or scored.  Only when it does not cut
; ---- (and the node goes on) the moves are generated and scored, the TT move is moved to index 0 exactly as pick() does it at a normal node, and
; ---- the loop goes on at index 1.  A TT move that cuts (about 14 % of the nodes that reach the move generation) costs no generation and no scoring.
; ---- The ORDER is not the one of TTFIRST 0: the other moves are scored AFTER the subtree of the TT move, so the history / capture history /
; ---- continuation history they see already contains what that subtree learned (the usual lazy move picker).  Node counts therefore differ
; ---- (tests/golden_depth8_ttfirst.json); it is a search change and needs a strength test (candidates/FLAGS.txt: S3_TTFIRST).  BB=1 only.
; ---- -DTTFEAGER (test build, needs TTFIRST 1 and STAGED 0): generate and score at the start as before and keep the list aside; the path through the
; ---- one-move list is the same.  That build must search the tree of STAGED 0 (golden_depth8_nostaged.json): it proves everything except the later scoring.
; ---- -DTTFVERIFY (test build, needs TTFIRST 1): at every node that tt_pseudo judges, generate the list and compare: accepted but not in the
; ---- list = exit code 12 (unsound: the move would be made without being generated); rejected but in the list and not a castling move = exit
; ---- code 13 (incomplete: harmless for the result, but the speed-up is lost).  tests/t_ttfirst.py.
%ifndef TTFIRST
%define TTFIRST 0
%endif
; ---- STAGED 1 (implies TTFIRST): the moves of a node come in stages, each generated and scored only when the stage before it is used up
; ---- without a cutoff:
; ----   1  the TT move (TTFIRST)
; ----   2  the good captures and queen promotions: gen mode 1, scored, sorted by score (stable: equal scores keep gen's order, as when they
; ----      are picked out of the full list); a capture that score_moves puts behind the killers waits for stage 4
; ----   3  the killers of the node start that are quiet moves here and pass tt_pseudo, killer 1 first (a castling killer 1: none, both wait
; ----      for stage 4, which keeps their order)
; ----   4  the full list (gen mode 0) with the moves picked in stages 1 .. 3 swapped to its front in the order they were picked, as pick()
; ----      leaves a list it picked them from; the rest is scored then and searched (bad captures and under-promotions included)
; ---- The order is the order of the score bands (TT, good captures, killers, quiet moves, bad captures), and inside a band that of
; ---- score_moves.  The root, an exclusion search and a node whose TT move tt_pseudo rejects (castling, or a damaged entry) have no stages.
; ---- A cutoff in stages 1 .. 3 costs no quiet move generation and no history lookup: -6.2 % instructions per node; the tree has the same
; ---- size (900 positions, depth 11: +0.3 %, 95 % interval -1.6 .. +2.2 %).  The quiet moves are scored after the subtrees of the captures
; ---- and killers, so it is a search change.  Default 1: +16.5 +-9.2 Elo against STAGED 0 (2 x 1000 games, 3+0.03), tactics unchanged.
; ---- 0 = every node generates and scores its whole list at once (tests/golden_depth8_nostaged.json; candidate S5_NOSTAGED).
; ---- -DSTAGEVERIFY (test build): at a node that went through all four stages, every move of gen's list must have been picked exactly once
; ---- (exit code 15: a move missing or picked twice, 16: more or fewer picks than moves).  -DSTGFUZZ (test build): both killers of stage 3
; ---- are garbage.  tests/t_staged.py.
%ifndef STAGED
%define STAGED 1
%endif
%define STG_MAXG 32             ; STAGED: good captures kept in stage 2 (more: the node generates everything at once)
%define STG_LOGN 320            ; STAGEVERIFY: moves picked at one node that the test build can record
; ---- CAPIDX 1 (speed only: the search is the same, tests/golden_depth8*.json are reproduced bit for bit): score_moves (CAPHIST 2 + SEE_ORD) asks
; ---- cap_index for the capture history index of a capture to find its SEE threshold, and then again (caph_add) to add the same table entry to the
; ---- score.  It keeps the table value from the first lookup in ebp instead (no table write happens in between).  Default 1 (0 = two lookups).
%ifndef CAPIDX
%define CAPIDX 1
%endif
; ---- QSSEE 1 (speed only, same search): quiescence prunes a capture with SEE < -QS_SEEM (SEE_QS) AFTER score_moves has asked see_ge for the same
; ---- capture whether SEE >= t, t = CAP_SEEB - (captab >> CAP_SEESH).  When that answer is "no" and t <= -QS_SEEM, the capture is pruned
; ---- anyway: score_moves marks such a move (bit 16 of its entry in the move list, only while quiescence scores: [smq] = 1) and quiescence skips the
; ---- second see_ge for it.  Needs SEE_QS, SEE_ORD, CAPHIST 2, CAP_SEEPOS 1 and no TUNE build (the threshold is then a constant of the table value).
; ---- Default 1 (0 = quiescence asks see_ge for every capture).  CAPIDX and QSSEE together: -0.9 % time at the same nodes on the target machine.
%ifndef QSSEE
%define QSSEE 1
%endif
%ifdef SMPTEST
%undef CH_SHARED
%define CH_SHARED 0
%endif
%ifndef LMR_MINM
%define LMR_MINM 4
%endif
%ifndef LMR_BADCAP
%define LMR_BADCAP 0
%endif
%ifndef LMR_RES
%define LMR_RES 1
%endif
%ifndef LMR_DEEPM
%define LMR_DEEPM 61
%endif
%ifndef LMR_SHALM
%define LMR_SHALM 8
%endif
; ---- PR_PV 1: the pruning inside the move loop (LMP, futility, CH_PRUNE, CHP_LD, SEE_PC, SEE_PQ) also acts in PV nodes, never at the root.
%ifndef PR_PV
%define PR_PV 0
%endif
; ---- CHP_LD n > 0: a quiet move that gives no check and is no killer is dropped at lmrDepth < n when the continuation history of the move
; ----   one ply back and of the one two plies back are both negative for it (CONTHIST 1).  0 = off.
%ifndef CHP_LD
%define CHP_LD 0
%endif
; ---- SEE_CL n > 0: SEE_PC drops a capture with SEE < -n * depth at every depth, in place of -SEE_CM * depth^2 up to SEE_MAXD.  0 = off.
%ifndef SEE_CL
%define SEE_CL 0
%endif
%ifndef PR_MAXD
%define PR_MAXD 6           ; late quiet moves of non-PV nodes: LMP / continuation-history / futility pruning up to this depth
%endif
%ifndef RFP_MAXD
%define RFP_MAXD 6          ; reverse futility pruning up to this depth
%endif
%ifndef LMP_SF
%define LMP_SF 0            ; 1 = late move count (3 + d^2), halved when not improving (0 = (d^2 + LMP_B) +- a quarter)
%endif
%ifndef LMP_B
%define LMP_B 4             ; LMP_SF 0: the constant of the late move count (T76)
%endif
%ifndef HIST_BMAX
%define HIST_BMAX 1389      ; quiet history bonus min(HIST_BA * depth^2, HIST_BMAX) (T67, T68)
%endif
%ifndef HIST_BA
%define HIST_BA 18
%endif
; ---- Malus of the other moves searched, at a cutoff and at an exact node (B2_BEST), in 1/128 of the bonus of the best move:
; ---- quiet history T93, continuation rows T94 (with CH_BL 0 they share the quiet bonus), capture history T95.
%ifndef HIST_MAL
%define HIST_MAL 128
%endif
%ifndef CH_MAL
%define CH_MAL 128
%endif
%ifndef CAP_MAL
%define CAP_MAL 128
%endif
; ---- ORD_HW (T96, 0 .. 256): order of the quiet moves = (2 * ORD_HW * histtab + (256 - ORD_HW) * (row(ply - 1) + row(ply - 2))) / 128.  128: 2 * histtab
; ----   + both rows.  The two weights always add up to the same, so the score stays within +-ORD_QMAX.  Fixed at 128 with PAWN_HIST and without CONTHIST.
%ifndef ORD_HW
%define ORD_HW 128
%endif
%if ORD_HW < 0 || ORD_HW > 256
%error "ORD_HW must be 0 .. 256"
%endif
; ---- CAP_MVW (T99): weight of the victim in the capture order: CAP_MVW * victim - attacker + captab
%ifndef CAP_MVW
%define CAP_MVW 16
%endif
; ---- RFP_BB (T101): RFP_EXT 1 returns (RFP_BB * beta + (1024 - RFP_BB) * eval) / 1024
%ifndef RFP_BB
%define RFP_BB 661
%endif
%if RFP_BB < 0 || RFP_BB > 1024
%error "RFP_BB must be 0 .. 1024"
%endif
; ---- History feedback of the search (batch 2).  Default: B2_TTH 1, B2_BEST 1, B2_PRM 1 with B2_PRMS 7 (all 0 = the search of Zeval 1.1).
; ---- Without CONTHIST all three are 0; B2_TTH needs the bitboard generator (BB 1) for tt_pseudo, which it assembles also without TTFIRST.
; ---- "The parent's move" is the move that led to the node (made at ply - 1); the parent's move number counts the
; ---- moves the parent has made so far, the TT move included.
; ---- B2_TTH 1: a TT cutoff of a non-PV node with ttScore >= beta and a TT move: a quiet TT move that tt_pseudo accepts gets B2_TTB / 128 (T100: a half)
; ----   of the cutoff bonus (histtab: min(HIST_BA * depth^2, HIST_BMAX), continuation rows: min(CH_BA * depth, CH_BMAX)); the parent's quiet move
; ----   gets the continuation malus B2_TTM (T85) when its move number was below B2_TTN (T102: one of the parent's first four moves).
; ---- B2_BEST 1: a node with an exact score: the cutoff bonus to the best move (histtab and continuation rows, or captab) and the malus to
; ----   every other quiet move and capture searched (also when the best move is a capture).  B2_BEST 2: the bonus to the best move only.
; ---- B2_PRM 1: at a beta cutoff the parent's quiet move gets the continuation malus  min(CH_BA * depth, CH_BMAX) * B2_PRMS (T86) / 8  when it was
; ----   the parent's first move, or its second when the parent had a TT move (an early move of the parent that is refuted).
%ifndef B2_TTH
%define B2_TTH 1
%endif
%ifndef B2_TTM
%define B2_TTM 1698
%endif
%ifndef B2_TTB
%define B2_TTB 64
%endif
%ifndef B2_TTN
%define B2_TTN 5
%endif
%ifndef B2_BEST
%define B2_BEST 1
%endif
%ifndef B2_PRM
%define B2_PRM 1
%endif
%ifndef B2_PRMS
%define B2_PRMS 7
%endif
%ifndef ASP_W
%define ASP_W 13            ; first aspiration half-width (T73; helper units add (unit mod 8) * SMP_ASPSTEP)
%endif
%if ASP_W < 1
%error "ASP_W must be at least 1 (a window of width 0 never widens)"
%endif
%ifndef IIR_D
%define IIR_D 4             ; IIR_CUT 0: internal iterative reduction from this depth on (T77)
%endif
%ifndef NMP_CUT
%define NMP_CUT 1
%endif
%ifndef NMP_TTG
%define NMP_TTG 1
%endif
%ifndef NMP_RB
%define NMP_RB 3
%endif
%ifndef NMP_EDIV
%define NMP_EDIV 145
%endif
%ifndef NMP_VER
%define NMP_VER 0
%endif
%ifndef NMP_VERD
%define NMP_VERD 14
%endif
%ifndef EVAL_TT
%define EVAL_TT 1
%endif
%ifndef RAZOR
%define RAZOR 1
%endif
%ifndef RAZOR_SQ
%define RAZOR_SQ 1
%endif
%ifndef RAZOR_MAXD
%define RAZOR_MAXD 3
%endif
%ifndef RAZOR_B
%define RAZOR_B 130
%endif
%ifndef RAZOR_M
%define RAZOR_M 250
%endif
; ---- SEEKM (default 0): after a completed iteration with |score| >= SEEKM_T the next iteration of the same thread does no razoring and no
; ----   reverse futility.  Their static cutoffs return a plain score where the search would find a mate: a shorter one, or one that the
; ----   plain score of winning the last enemy piece hides.  SEEKM_T default EV_KNOWNWIN / 2: a mate, a tablebase win or a won class value of the special
; ----   evaluations (src/eval.asm).  Every other root searches as without the switch.
%ifndef SEEKM
%define SEEKM 0
%endif
%ifndef SEEKM_T
%define SEEKM_T (EV_KNOWNWIN / 2)
%endif
%ifndef RAZOR_MATE
%define RAZOR_MATE 1
%endif
; ---- Reverse futility margin RFP_M * depth - RFP_IMP * improving (T0, T1); futility threshold FUT_B + FUT_M * depth (T4, T5);
; ---- LMR table 0.788 + log2(d) * log2(m) * 0.194 (T71 = 1000 x base, T72 = 10000 x factor: LMR_TB, LMR_TF; c_lmr / c_lmrb in p2_core.asm)
%ifndef RFP_M
%define RFP_M 68
%endif
%ifndef RFP_IMP
%define RFP_IMP 39
%endif
%ifndef FUT_B
%define FUT_B 94
%endif
%ifndef FUT_M
%define FUT_M 98
%endif
%ifndef LMR_TB
%define LMR_TB 788
%endif
%ifndef LMR_TF
%define LMR_TF 1940
%endif
%ifndef RFP_EXT
%define RFP_EXT 1
%endif
%ifndef IIR_CUT
%define IIR_CUT 0
%endif
%ifndef IIR_HIT
%define IIR_HIT 0                   ; 1 = IIR at a node without a TT entry (0: without a TT move)
%endif
%ifndef IIR_TTD
%define IIR_TTD 0                   ; 1 = IIR also when the TT entry is more than IIR_TTDO plies shallower than the node
%endif
%ifndef IIR_TTDO
%define IIR_TTDO 4                  ; IIR_TTD: plies
%endif
%if IIR_TTD && (IIR_TTDO < 0 || IIR_TTDO > 250)
%error "IIR_TTDO must be 0 .. 250"
%endif
; ---- -DTTDPOISON (test build): search() sets the depth slot of the TT hit (L_TTDP) to -1000 before the probe; a read of it without a bound
; ----   (no hit, or an entry that TT_R50 rejects) changes the tree (tests/t_iirtt.py; t_flags.py part 1: the tree of the default).
%ifndef IIR_MIND
%define IIR_MIND 6
%endif
%ifndef TTCUT_COND
%define TTCUT_COND 1
%endif
%ifndef FUT_LMRD
%define FUT_LMRD 1
%endif
%ifndef EVALDIFF_HIST
%define EVALDIFF_HIST 0
%endif
; ---- QT_HIST (default 1; 0 with DEV8SEARCH and in the 0x88 build; ablation X45_NOQTHIST): the quiet history is split by threats:
; ----   histtab[side][from attacked][to attacked][from 0..63][to 0..63] (the same 64 KB), where "attacked" means attacked by the side not to
; ----   move (every piece, the king included) in the position the move is played from.  Bonus, malus, gravity and bounds are unchanged; every
; ----   read and write of histtab (ordering, LMR_HIST, the cutoff, B2_TTH, B2_BEST, EVALDIFF_HIST) takes the entry of the move's threat class.
; ----   The attack set is built from the bitboards when a node first needs it and kept per ply under the position key (qtm / qtk,
; ----   thread-local).  Needs the bitboard build (BB 1).
%ifndef QT_HIST
%ifdef DEV8SEARCH
%define QT_HIST 0
%elif BB
%define QT_HIST 1
%else
%define QT_HIST 0
%endif
%endif
%if QT_HIST && BB == 0
%error "QT_HIST needs the bitboard build (BB 1)"
%endif
; ---- CAPT_HIST (default 0; needs CAPHIST and QT_HIST 1): capture history split by the threat on the destination: captab[piece][to attacked]
; ----   [to][victim], "attacked" = attacked by the side not to move in the position of the capture (QT_HIST's attack set: a defended victim).
; ----   The bit goes into bit 3 of the 0x88 square, which is 0 for every square of the board, so the table keeps its size.  cap_index reads
; ----   the set from qtcur: score_moves fetches it once per scoring (shared with the quiet moves), cap_update and CAP_LMR before the call.
%ifndef CAPT_HIST
%define CAPT_HIST 0
%endif
%if CAPT_HIST && (QT_HIST == 0 || CAPHIST == 0)
%error "CAPT_HIST needs CAPHIST (the table) and QT_HIST 1 (the attack set)"
%undef CAPT_HIST
%define CAPT_HIST 0
%endif
; ---- -DCTVERIFY (test build, CAPT_HIST 1): the threat bit of every index of cap_index is checked in unit 0 against the mailbox (the square
; ----   of the index attacked by the side not to move), else exit 43 (tests/t_capthist.py).
%ifdef CTVERIFY
%if CAPT_HIST == 0
%error "CTVERIFY needs CAPT_HIST=1"
%endif
%ifdef WIN
%error "CTVERIFY is a Linux test build"
%endif
%endif
; ---- -DQTVERIFY (test build, QT_HIST 1): every attack set that qt_cur returns is rebuilt and compared (every unit), and in unit 0 checked square
; ----   by square against the mailbox (exit 32); the history index of a move is checked against the mailbox where the board holds the
; ----   position the move is played from (exit 34); LMR_HIST and EVALDIFF_HIST must find the attack set of their node in the cache (exit 33)
; ----   (tests/t_qthist.py).
%ifdef QTVERIFY
%if QT_HIST == 0
%error "QTVERIFY needs QT_HIST=1"
%endif
%ifdef WIN
%error "QTVERIFY is a Linux test build"
%endif
%endif
; ---- PAWN_HIST (default 0; needs CONTHIST and the bitboard build BB 1; candidate X46_PAWNHIST): quiet history by pawn structure.  Every unit
; ----   keeps phtab[2^PH_BITS buckets][piece 0..11][to 0..63] (int16, 768 KB with PH_BITS 9); the bucket is the top PH_BITS bits of a hash of
; ----   both pawn bitboards (the mixing of the EV_CORR pawn index), a bucket has the layout of a continuation row.  A quiet move is ordered by
; ----   2 * histtab + row(ply - 1) + row(ply - 2) + phtab[bucket][piece][to]; wherever histtab gets a quiet update (the cutoff and its malus,
; ----   B2_TTH, B2_BEST; not EVALDIFF_HIST) the entry of the same move gets the same bonus, with the gravity and the bounds of the continuation
; ----   rows.  The ordering reads the bucket once per scoring (phcur), an update computes it again.  ucinewgame clears the table with chtab.
%ifndef PAWN_HIST
%define PAWN_HIST 0
%endif
%ifndef PH_BITS
%define PH_BITS 9
%endif
%if PH_BITS < 6 || PH_BITS > 12
%error "PH_BITS must be 6 .. 12"
%endif
%ifdef PHVERIFY
%if PAWN_HIST == 0
%error "PHVERIFY needs PAWN_HIST=1"
%endif
%ifdef WIN
%error "PHVERIFY is a Linux test build"
%endif
%endif
; ---- ORD_CHK (default 0; needs the bitboard build BB 1): a quiet move that gives direct check is ordered ORD_CHK higher (a score added to
; ----   2 * histtab + the continuation rows, so the check stays a quiet move for LMR_HIST and CH_PRUNE).  Direct check: the moved pawn,
; ----   knight, bishop, rook or queen attacks the enemy king from its destination (not a discovered check, not castling).  score_moves takes
; ----   the check squares of the node once per scoring (qc_cur: from the enemy king square with the occupancy); a node in check gets none.
; ----   ORD_CHKSEE 1: only a check whose SEE is at least -ORD_CHKM cp (see_ge runs for the checks alone).
%ifndef ORD_CHK
%define ORD_CHK 0
%endif
%ifndef ORD_CHKSEE
%define ORD_CHKSEE 1
%endif
%ifndef ORD_CHKM
%define ORD_CHKM 36
%endif
%if ORD_CHK < 0 || ORD_CHK > 32000
%error "ORD_CHK must be 0 .. 32000"
%endif
; ---- -DQCVERIFY (test build, ORD_CHK > 0): every check square answer of score_moves is checked in unit 0 against the mailbox (the moved
; ----   piece on its destination, the origin empty, attacks the enemy king; none when the side to move is in check), else exit 42
; ----   (tests/t_ordchk.py).
%ifdef QCVERIFY
%if ORD_CHK == 0
%error "QCVERIFY needs ORD_CHK > 0"
%endif
%ifdef WIN
%error "QCVERIFY is a Linux test build"
%endif
%endif
%ifndef EDH_M
%define EDH_M 4
%endif
%ifndef TM_STAB
%define TM_STAB 1
%endif
%ifndef TM_FALL
%define TM_FALL 1
%endif
%ifndef TM_INST
%define TM_INST 1
%endif
%ifndef TM_EFFORT
%define TM_EFFORT 1
%endif
%ifndef TM_STABN
%define TM_STABN 8
%endif
%ifndef TM_FALLS
%define TM_FALLS 24                 ; TM_FALL: time per cp the score fell against the previous search (T12)
%endif
%ifndef TM_FALLI
%define TM_FALLI 10                 ; TM_FALL: ... against the previous iteration (T13)
%endif
%ifndef TM_STABF
%define TM_STABF 780                ; TM_STAB: factor of a stable best move, /1024 (T14)
%endif
%ifndef TM_EFFF
%define TM_EFFF 780                 ; TM_EFFORT 1: factor, /1024 (T15)
%endif
; ---- TM_EFFORT 2: the nodes of every root move are summed over the whole search (all attempts of all iterations); with s = the share of the best
; ---- move in all nodes, the factor is (TM_EFFB - TM_EFFS * s) / 1024 (at least 1/1024) from depth 4 on: longer while the search is spread over
; ---- several moves, shorter when one move takes most of it.  TM_EFFORT 1 counts only the last attempt of the iteration, so it never acts when
; ---- the window was missed.
%ifndef TM_EFFB
%define TM_EFFB 2360                ; TM_EFFORT 2: factor at s = 0, /1024 (T103)
%endif
%ifndef TM_EFFS
%define TM_EFFS 1792                ; TM_EFFORT 2: slope, /1024 (T104)
%endif
%if TM_EFFORT < 0 || TM_EFFORT > 2
%error "TM_EFFORT must be 0 .. 2"
%endif
%ifndef TM_INSTF
%define TM_INSTF 1100               ; TM_INST: factor per best-move change, /1024 (T16)
%endif
%assign TM_ANY (TM_STAB | TM_FALL | TM_INST | TM_EFFORT)
%assign NMP_ANYCUT (NMP_CUT | NMP_VER)

; ---- tunable parameters (-DTUNE): LOADT reg, index, default  =  mov reg, [tunetab + 4 * index]  (TUNE)  /  mov reg, default  (release).
; ---- The table is initialised from the defaults at start-up (p5_main) and overwritten by "setoption name T<index> value <n>".
; ---- TUSE index marks a slot as used by the code assembled into this build (every read of tunetab goes through it, so a slot whose code
; ---- sits behind a switch that is off stays unmarked); "uci" declares an option T<index> for each marked slot (tune_options, p5_main).
%define TUNEN 128
%macro TUSE 1
%ifdef TUNE
%assign TU_%1 1
%endif
%endmacro
%macro LOADT 3
%ifdef TUNE
    TUSE %2
    mov %1, [tunetab+(%2)*4]
%else
    mov %1, %3
%endif
%endmacro
; TCMP / TADD reg, index, default: cmp / add with the option (-DTUNE) or the immediate (release)
%macro TCMP 3
%ifdef TUNE
    TUSE %2
    cmp %1, [tunetab+(%2)*4]
%else
    cmp %1, %3
%endif
%endmacro
%macro TADD 3
%ifdef TUNE
    TUSE %2
    add %1, [tunetab+(%2)*4]
%else
    add %1, %3
%endif
%endmacro
; SHARE reg, index, default: reg * constant / 128, rounded down (also a negative one: the correction sum); no instruction in the release for 128, a shift for 64
%macro SHARE 3
%ifdef TUNE
    TUSE %2
    imul %1, [tunetab+(%2)*4]
    sar %1, 7
%elif %3 == 64
    sar %1, 1
%elif %3 != 128
    imul %1, %1, %3
    sar %1, 7
%endif
%endmacro
%if BB == 0
%undef PREPRUNE
%define PREPRUNE 0
%undef EV_CORR
%define EV_CORR 0               ; corr_ptr hashes the pawn bitboards
%undef CORR_X
%define CORR_X 0
%undef CORR_CC
%define CORR_CC 0
%undef PAWN_HIST
%define PAWN_HIST 0             ; ph_cur hashes the pawn bitboards
%if ORD_CHK
%error "ORD_CHK needs the bitboard build (BB 1)"
%endif
%undef ORD_CHK
%define ORD_CHK 0
%undef CORR_NT
%define CORR_NT 1
%undef EVPRE
%define EVPRE 0
%undef PPKING
%define PPKING 0
%undef PPFAST
%define PPFAST 0
%undef TTFIRST
%define TTFIRST 0               ; tt_pseudo works on the bitboards
%undef STAGED
%define STAGED 0
%endif
%if PAWN_HIST && CONTHIST == 0
%error "PAWN_HIST needs CONTHIST (ch_pofs and the update of a continuation row)"
%undef PAWN_HIST
%define PAWN_HIST 0             ; (no second error from the code that needs it)
%endif
%if CORR_CC && (EV_CORR == 0 || CONTHIST == 0)
%ifndef CORR_CC_DEF
%error "CORR_CC needs EV_CORR (the correction sum) and CONTHIST (the rows of chp)"
%endif
%undef CORR_CC
%define CORR_CC 0               ; the default goes off with them (and an explicit one gives no second error)
%endif
%ifdef CCVERIFY
%if CORR_CC == 0 || CYCLE == 0
%error "CCVERIFY needs CORR_CC (something to check) and CYCLE (a null move leaves move 0 in ustack)"
%endif
%ifdef WIN
%error "CCVERIFY is a Linux test build"
%endif
%endif
; ---- Move ordering scores (score_moves): the classes and their bounds.  The readers of a class take its bounds from here: LMR_HIST finds the
; ----   quiet moves and CH_PRUNE tells them from the killers by ORD_QBAND, LMR_BADCAP and ORDSTAT find the bad captures by ORD_BADLIM, ORDSTAT the
; ----   good captures by ORD_GOODLO, the staged picker keeps the moves scored ORD_KILL1 or more in stage 2.  The checks below stop a build whose
; ----   classes overlap (a new term in the quiet score raises ORD_QMAX).  From the top: TT move, queen promotion, good captures, killers, [bad
; ----   captures without SEE_BADLAST], quiet moves, under-promotions, bad captures.
%define HIST_LIM   16000            ; bound of histtab and of the continuation rows (gravity 2^14)
%define PV_P       100              ; piece values of pvalue (MVV-LVA, SEE, delta pruning)
%define PV_N       320
%define PV_B       330
%define PV_R       500
%define PV_Q       900
%define ORD_TT     0x40000000       ; the TT move, the unique maximum
%define ORD_QPROMO 0x1100000        ; a queen promotion that captures nothing
%define ORD_GOOD   0x1000000        ; base of the good captures: + MVV-LVA (victim * CAP_MVW - attacker) + captab
%define ORD_KILL1  0x800000         ; first killer
%define ORD_KILL2  0x7FFFFF         ; second killer
%ifdef TUNE
%define ORD_MVVLO  (-PV_Q)              ; room for T99 = 0 .. 48
%define ORD_MVVHI  (PV_Q * 48)
%else
%define ORD_MVVLO  (PV_P * CAP_MVW - PV_Q)   ; lowest MVV-LVA (queen takes pawn)
%define ORD_MVVHI  (PV_Q * CAP_MVW)          ; highest (king takes queen; pvalue of the king is 0)
%endif
%if CAPHIST
%define ORD_CAPH   CAP_LIM
%else
%define ORD_CAPH   0
%endif
%define ORD_GOODLO (ORD_GOOD + ORD_MVVLO - ORD_CAPH)
%define ORD_GOODHI (ORD_GOOD + ORD_MVVHI + ORD_CAPH)
%if SEE_BADLAST
%define ORD_BAD    (-0x40000)       ; base of the bad captures: behind every quiet move
%else
%define ORD_BAD    0x200000         ; base of the bad captures: between the quiet moves and the killers
%endif
%define ORD_BADLO  (ORD_BAD + ORD_MVVLO - ORD_CAPH)
%define ORD_BADHI  (ORD_BAD + ORD_MVVHI + ORD_CAPH)
%define ORD_BADLIM (-200000)        ; SEE_BADLAST 1: a score of at most this is a bad capture
%if CONTHIST && PAWN_HIST
%define ORD_QMAX   (5 * HIST_LIM + ORD_CHK)   ; |quiet score| = |2 * histtab + row(ply - 1) + row(ply - 2) + phtab (+ ORD_CHK)|
%define ORD_QBAND  (81000 + ORD_CHK)
%define ORD_UNDER  (-90000 - ORD_CHK)
%elif CONTHIST
%define ORD_QMAX   (4 * HIST_LIM + ORD_CHK)   ; |quiet score| = |2 * histtab + row(ply - 1) + row(ply - 2) (+ ORD_CHK)|
%define ORD_QBAND  (65000 + ORD_CHK)          ; |score| < ORD_QBAND: a quiet move ordered by its history
%define ORD_UNDER  (-70000 - ORD_CHK)         ; an under-promotion
%else
%define ORD_QMAX   (HIST_LIM + ORD_CHK)       ; |quiet score| = |histtab (+ ORD_CHK)|
%define ORD_QBAND  (20000 + ORD_CHK)
%define ORD_UNDER  (-50000 - ORD_CHK)
%endif
%if ORD_HW != 128 && (PAWN_HIST || CONTHIST == 0)
%error "ORD_HW acts only with CONTHIST and without PAWN_HIST"
%endif
%if CORR_SC != 128 && (EV_CORR == 0 || (CORR_X == 0 && CORR_CC == 0))
%error "CORR_SC needs CORR_X or CORR_CC"
%endif
%if ORD_QMAX >= ORD_QBAND || ORD_UNDER >= -ORD_QBAND
%error "move ordering: a quiet score can leave the band of LMR_HIST and CH_PRUNE, or an under-promotion can enter it"
%endif
%if ORD_KILL2 <= ORD_QBAND || ORD_KILL2 >= ORD_KILL1 || ORD_GOODLO <= ORD_KILL1 || ORD_GOODHI >= ORD_QPROMO || ORD_QPROMO >= ORD_TT
%error "move ordering: quiet moves, killers, good captures, the queen promotion and the TT move overlap"
%endif
%if SEE_BADLAST
%if ORD_BADHI > ORD_BADLIM || ORD_UNDER <= ORD_BADLIM
%error "move ordering: a bad capture above ORD_BADLIM, or an under-promotion at or below it"
%endif
%else
%if ORD_BADLO <= ORD_QBAND || ORD_BADHI >= ORD_KILL2
%error "move ordering: the bad captures (SEE_BADLAST 0) overlap the quiet moves or the killers"
%endif
%if LMR_BADCAP
%error "LMR_BADCAP finds the bad captures by their place behind the quiet moves: it needs SEE_BADLAST 1"
%endif
%endif
%ifdef BANDVERIFY
%ifdef WIN
%error "BANDVERIFY is a Linux test build"
%endif
%endif
%assign SEEQDEF 0               ; SEE_PQD: after the BB 0 override of PREPRUNE
%if SEE_PQ == 2 && SEE_PQD && PREPRUNE
%ifndef PPVERIFY
%assign SEEQDEF 1
%endif
%endif
%if LMPSKIP && (SEEQDEF == 0 || STAGED == 0)
%undef LMPSKIP
%define LMPSKIP 0               ; LMPSKIP works inside the pre-make pruning of SEEQDEF and on the full list of the stages
%endif
%ifdef ORDSTAT
%undef LMPSKIP
%define LMPSKIP 0               ; ORDSTAT counts the position of a move among the picks of the node
%endif
; ---- -DMCNTVERIFY (test build, needs STAGED; with or without LMPSKIP): at a node (not the root) whose full list ran out without a cutoff,
; ----   every move of gen's list was counted (MCNT) or skipped without counting; a skipped move is illegal (pp_ok, ev_ok, the make, the pass
; ----   of LMPSKIP) or legal (the excluded move, a hopeless capture: their legality is tested by a make).  With L the legal moves of the list
; ----   (make / unmake each): MCNT + legal skipped = L and illegal skipped = n - L, else exit code 27 (tests/t_lmpskip.py).  Checks every
; ----   place that counts a move, and that only legal moves are counted.
%ifdef MCNTVERIFY
%if STAGED == 0
%error "MCNTVERIFY needs STAGED"
%endif
%ifdef WIN
%error "MCNTVERIFY is a Linux test build"
%endif
%endif
%ifdef LMPSKIPVERIFY
%if LMPSKIP == 0
%error "LMPSKIPVERIFY needs LMPSKIP=1 (with SEE_PQD, STAGED, and without PPVERIFY or ORDSTAT)"
%endif
%ifdef WIN
%error "LMPSKIPVERIFY is a Linux test build"
%endif
%endif
%if STAGED
%undef TTFIRST
%define TTFIRST 1               ; stage 1 is the TT move of TTFIRST
%ifdef TTFEAGER
%error "TTFEAGER is a test of TTFIRST alone (STAGED=0)"
%endif
%endif
%if CONTHIST == 0                    ; the batch 2 feedback writes continuation rows: off without them
%undef B2_TTH
%define B2_TTH 0
%undef B2_BEST
%define B2_BEST 0
%undef B2_PRM
%define B2_PRM 0
%endif
%if BB == 0                         ; tt_pseudo is a function of the bitboard generator
%undef B2_TTH
%define B2_TTH 0
%endif
%ifdef STAGEVERIFY
%if STAGED == 0
%error "STAGEVERIFY needs STAGED=1"
%endif
%ifdef WIN
%error "STAGEVERIFY is a Linux test build"
%endif
%endif
%ifdef TTFEAGER
%if TTFIRST == 0
%error "TTFEAGER needs TTFIRST=1"
%endif
%endif
%ifdef TTFVERIFY
%if TTFIRST == 0
%error "TTFVERIFY needs TTFIRST=1"
%endif
%endif
; CAPIDX / QSSEE act only in the configuration they are written for (the others keep the old code)
%assign CAPIDX_ON 0
%if CAPIDX && SEE_ORD && CAPHIST >= 2
%assign CAPIDX_ON 1
%endif
%assign QSSEE_ON 0
%if QSSEE && SEE_QS && SEE_ORD && CAPHIST >= 2 && CAP_SEEPOS == 1
%ifndef TUNE
%assign QSSEE_ON 1
%assign CAPIDX_ON 1             ; the mark uses the table value that CAPIDX keeps in ebp
%endif
%endif
%ifdef PPVERIFY
%if PREPRUNE == 0
%error "PPVERIFY needs PREPRUNE=1 and BB=1"
%endif
%endif
%if PREPRUNE == 0                   ; EVPRE shares the slider lookup of pp_ok, PPKING and PPFAST are parts of pp_ok
%undef EVPRE
%define EVPRE 0
%undef PPKING
%define PPKING 0
%undef PPFAST
%define PPFAST 0
%endif
%ifdef EVPREVERIFY
%if EVPRE == 0
%error "EVPREVERIFY needs EVPRE=1"
%endif
%endif
%if BB
; BBX piece64, square32, tmp64, tmp32 (same register), bit64: toggle the piece on a 0x88 square in bbp and bbc
%macro BBX 5
    mov %4, %2
    and %4, 7
    add %4, %2
    shr %4, 1                   ; 0x88 square -> 0..63
    xor %5, %5
    bts %5, %3
    xor [bbp+%1*8], %5
    mov %3, %1
    and %4, 8
    xor [bbc+%3], %5
%endmacro
%endif

%define MAXPLY   128
%define MATE     30000
%define MATEB    29800
%define INF      32000
%define MAXGAME  4096
%define LINEMAX  32768
%define PENDMAX  131072             ; queue for commands that arrive while a search runs
; ---- TT_HUGE 1 (speed only): the transposition table on large pages (fewer TLB misses).  Linux: a table of 2 MB or more is 2 MB aligned and
; ---- marked madvise(MADV_HUGEPAGE), so the kernel can back it with transparent huge pages.  Acts when
; ---- /sys/kernel/mm/transparent_hugepage/enabled is "always" or "madvise".  Windows: VirtualAlloc with MEM_LARGE_PAGES, for an account that
; ---- holds the right "Lock pages in memory" (lp_tt, p6_win.asm).  0 = the plain mmap.
%ifndef TT_HUGE
%define TT_HUGE 1
%endif
%ifdef WIN
%if TT_HUGE || BSS_HUGE
%define WINLP                      ; the large page code of p6_win.asm is there
%endif
%endif
%define HASHDEF  32                 ; default transposition table size, MB
%define MOVEOH   12                 ; default 'Move Overhead', ms
%define HASHMAX  32768              ; Linux and Windows (zeval.exe is large-address-aware: the table may live above 4 GB)
%define HASHMAXS "32768"
; ---- SYZYGY 1: Syzygy endgame tablebases of up to TB_MEN men (src/p8_tb.asm; UCI options SyzygyPath, SyzygyProbeDepth,
; ---- Syzygy50MoveRule, SyzygyProbeLimit).  Default: on in the bitboard build (SYZYGY = BB; the tablebase code reads the bitboards),
; ---- off with BB 0.  Without SyzygyPath the search is the one of SYZYGY 0.  0: no tablebase code and no option.
%ifndef SYZYGY
%define SYZYGY BB
%endif
%define TB_MEN   5                  ; most men (kings included) of the tables looked for
%ifdef EVBOUND
%ifndef EVBOUND_LIM
%define EVBOUND_LIM (MATEB - MAXPLY - 1)  ; DECB: test build EVBOUND (src/eval.asm), the lowest decided score of the tablebase build
%endif
%ifdef EVALPROF
%error "EVBOUND and EVALPROF both wrap eval: build them apart"
%endif
%endif
%ifdef TBVERIFY
%if !SYZYGY
%error "TBVERIFY needs SYZYGY 1"
%endif
%endif
%ifdef TBPROF
%if !SYZYGY
%error "TBPROF needs SYZYGY 1"
%endif
%define TBF_PROBE 0                 ; (test build TBPROF) counters of the main thread, offsets in tbprof (src/p8_tb.asm):
                                    ;   probes in the search (tbp_wdl at .nott of src/p4_search.asm)
%define TBF_FAIL  8                 ;   ... of them with a missing table
%define TBF_CYC   16                ;   rdtsc cycles of those probes
%define TBF_CTCYC 24                ;   rdtsc cycles of the check_time calls after slow probes (TBF_SLOW)
%define TBF_MOVES 32                ;   moves made by tbp_srch (every legal move tried; the search's probes and tb_root)
%define TBF_READS 40                ;   table reads by tbp_srch (tb_raw)
%define TBF_ROOT  48                ;   root rankings (tb_root that ranked)
%define TBF_RCYC  56                ;   rdtsc cycles of tb_root
%define TBF_SLOW  64                ;   probes of TB_SLOWCYC cycles or more (then check_time is called)
%endif
%ifndef TB_SLOWCYC
%define TB_SLOWCYC 100000            ; a probe of the main thread that takes this many rdtsc cycles (about 25 .. 50 us: a page of a
                                    ; table read from the disk; a probe from memory takes about 2000) is followed by check_time
%endif
%if SYZYGY && !BB
%error "SYZYGY needs BB=1 (the tablebase code reads the bitboards)"
%endif
; ---- DECB: from this score on a result is decided (a mate; with tables also a tablebase win or loss, TBW - ply).  The search compares
; ---- scores with DECB where it asks "decided?" (the TT stores such scores relative to the node; no pruning, static cutoff or eval
; ---- estimate from them) and with MATEB where it means a mate (mate distance, the "mate" output, the stop on a proven mate).  Every
; ---- MATEB in the search carries a comment "MATEB:mate" or "DECB" (tools/check_decb.py).
; ----   SYZYGY 0: DECB = MATEB, the code is that of the build before DECB.
; ----   SYZYGY 1: the shared variables tb_decb / tb_decbn (= -tb_decb, src/p8_tb.asm): MATEB while no table can be probed, so that the
; ----   search without tables compares with the same numbers as the SYZYGY 0 build; TB_DECB = MATEB - MAXPLY - 1 with tables (the band
; ----   TBW - ply, TBW = MATEB - 1, lies between TB_DECB and MATEB).
;   DECB_P / DECB_N        the operand +DECB / -DECB of a cmp with a register
;   DECB_CMPM mem, var     cmp dword mem, [var] (var = tb_decb or tb_decbn) through eax, saved (pop keeps the flags); SYZYGY 1 only
%if SYZYGY
%define TB_DECB  (MATEB - MAXPLY - 1)
%define TBW      (MATEB - 1)
%define DECB_P   [tb_decb]
%define DECB_N   [tb_decbn]
%macro DECB_CMPM 2
    push rax
    mov eax, %1
    cmp eax, [%2]
    pop rax
%endmacro
%else
%define DECB_P   MATEB
%define DECB_N   -MATEB
%endif
%define TB_MENS  "5"

%if UNIT == 0
section .data
align 16
knightoff:  db 33,31,18,14,-14,-18,-31,-33
kingoff:    db 1,-1,16,-16,15,17,-15,-17
bishoff:    db 15,17,-15,-17
rookoff:    db 1,-1,16,-16
ptab:       dq 0,0,knightoff,bishoff,rookoff,kingoff,kingoff
pcnt:       dd 0,0,8,4,4,8,8
phasew:     db 0,0,1,1,2,4,0,0, 0,0,1,1,2,4,0,0
%if EV_PAIRS
; 0..63 -> 0x88 square (rank * 16 + file): the bit scan of pair_sum / pair_move gives 0..63
sq88tab:    db 0,1,2,3,4,5,6,7,16,17,18,19,20,21,22,23,32,33,34,35,36,37,38,39,48,49,50,51,52,53,54,55,64,65,66,67,68,69,70,71,80,81,82,83,84,85,86,87,96,97,98,99,100,101,102,103,112,113,114,115,116,117,118,119
; piece code -> row offsets of the pair lookup pairtab[a][b][256] (dword entries): a: index * 12 * 1024 bytes, b: index * 1024 bytes.
; index = piece type - 1 (White 0..5), + 6 for Black; the codes that are no piece (0, 7, 8, 15) are never looked up
pairra:     dd 0, 0*12288, 1*12288, 2*12288, 3*12288, 4*12288, 5*12288, 0, 0, 6*12288, 7*12288, 8*12288, 9*12288, 10*12288, 11*12288, 0
pairrb:     dd 0, 0*1024, 1*1024, 2*1024, 3*1024, 4*1024, 5*1024, 0, 0, 6*1024, 7*1024, 8*1024, 9*1024, 10*1024, 11*1024, 0
%endif
pchars:     db ".PNBRQK..pnbrqk."
pvalue:     dd 0,PV_P,PV_N,PV_B,PV_R,PV_Q,0,0, 0,PV_P,PV_N,PV_B,PV_R,PV_Q,0,0
%if QT_HIST
sq64:                               ; QT_HIST: 0x88 square -> 0..63
%assign i 0
%rep 128
            db ((i >> 4) << 3) | (i & 7)
%assign i i+1
%endrep
%endif
ch_pofs:    dw 0,0,64,128,192,256,320,0, 0,384,448,512,576,640,704,0   ; CONTHIST: piece code -> (piece index 0..11) * 64
%if CONTHIST
align 8
chbase:     dq chtab            ; CH_SHARED: the continuation table of the main thread (unit 0), used by the helper threads too
%endif

; castling-rights mask indexed by square (applied for from and to squares)
cmask:      db 13,15,15,15,12,15,15,14, 15,15,15,15,15,15,15,15
            times 96 db 15
            db 7,15,15,15,3,15,15,11, 15,15,15,15,15,15,15,15

startfen:   db "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",0
s_banner:   db "Zeval 1.3 by Hasan CALISIR - x86-64 assembly chess engine. Type moves like e2e4 (promotion: e7e8q), 'go' = engine moves, 'new', 'time <ms>', 'quit'.",10
s_banner_l  equ $-s_banner
s_uciok:    db "id name Zeval 1.3",10,"id author Hasan CALISIR",10
            db "option name Hash type spin default ", "32" ," min 1 max ", HASHMAXS, 10
            db "option name Clear Hash type button",10
            db "option name Threads type spin default 1 min 1 max ", SMPMAX_S, 10
%if NUMA && SMP
            db "option name NumaPolicy type combo default auto var auto var system var none",10
%endif
            db "option name Move Overhead type spin default 12 min 0 max 5000",10
            db "option name Ponder type check default false",10
%if SYZYGY
            db "option name SyzygyPath type string default <empty>",10
            db "option name SyzygyProbeDepth type spin default 1 min 1 max 100",10
            db "option name Syzygy50MoveRule type check default true",10
            db "option name SyzygyProbeLimit type spin default ", TB_MENS, " min 0 max ", TB_MENS, 10
%endif
%ifndef TUNE
            db "uciok",10
%endif
s_uciok_l   equ $-s_uciok
%ifdef TUNE
s_uciend:   db "uciok",10                ; -DTUNE: the T options (tune_options) come between the options above and uciok
s_uciend_l  equ $-s_uciend
s_topt1:    db "option name T"
s_topt1_l   equ $-s_topt1
s_topt2:    db " type spin default "
s_topt2_l   equ $-s_topt2
s_topt3:    db " min -1000000000 max 1000000000",10
s_topt3_l   equ $-s_topt3
%endif
s_readyok:  db "readyok",10
s_readyok_l equ $-s_readyok
s_illegal:  db "Illegal move, try again.",10
s_illegal_l equ $-s_illegal
s_foot:     db "  a b c d e f g h",10
s_foot_l    equ $-s_foot
s_eng:      db "Engine: "
s_eng_l     equ $-s_eng
s_mate_w:   db "Checkmate - White wins.",10
s_mate_w_l  equ $-s_mate_w
s_mate_b:   db "Checkmate - Black wins.",10
s_mate_b_l  equ $-s_mate_b
s_stale:    db "Stalemate - draw.",10
s_stale_l   equ $-s_stale
s_rep:      db "Draw by repetition.",10
s_rep_l     equ $-s_rep
s_50:       db "Draw by the fifty-move rule.",10
s_50_l      equ $-s_50
s_insuf:    db "Draw - insufficient material.",10
s_insuf_l   equ $-s_insuf
s_prompt:   db "> "
s_bestmove: db "bestmove "
s_info:     db "info depth "
s_score_cp: db " score cp "
s_score_mt: db " score mate "
s_nodes:    db " nodes "
s_nps:      db " nps "
s_time:     db " time "
s_pv:       db " pv "
s_seldepth: db " seldepth "
s_hashfull: db " hashfull "
s_tbhits:   db " tbhits 0"
s_currmove: db " currmove "
s_cmnum:    db " currmovenumber "
s_ponder:   db " ponder "
%if ROOT_INFO
s_info0m:   db S_INFO0M,10
s_info0d:   db S_INFO0D,10
%endif
s_nodes_srch: db "Nodes searched: "
s_fenlbl:   db "Fen: "
s_verfail:  db "VERIFY FAILED",10
s_verfail_l equ $-s_verfail
s_evallbl:  db "eval "
s_hashfail: db "info string Hash allocation failed, now using "
s_hashfail_l equ $-s_hashfail
s_hashmb:   db " MB",10

section .bss
alignb 64
; ---- the HOT line (64 bytes, a cache line of its own): what every search thread reads at (almost) every node.  It is written only when a search
; ---- starts (ttage, stopflag), when it is stopped (stopflag, hstop) and when the table is resized (ttbase, ttmaskv), never by a helper thread and
; ---- never together with unrelated variables, so the helper threads do not lose it to false sharing.  stopflag = the stop request of the main thread
; ---- (GUI stop / quit / EOF, time, node limit); hstop (the dword right behind it) stops only the helper threads.  A helper tests
; ---- cmp qword [stopflag], 0  = either of the two; unit 0 (and every unit of a build without SMP) tests the dword stopflag only.
stopflag:   resd 1
hstop:      resd 1
ttmaskv:    resd 1              ; (entries - 1) & ~1  : bucket index mask of the current table
ttage:      resd 1              ; age of the current search, 1..63
ttbase:     resq 1              ; transposition table (mmap / VirtualAlloc, or ttfb as a last resort)
cpu_sse41:  resb 1              ; 1 = the CPU has SSE4.1 (set at start-up; selects pick() with SIMDPICK 5)
            resb 39
alignb 8                            ; unit masks: bit k = unit k, on 8 bytes (locked operations)
unitran:    resq 1              ; bit k = helper unit k has searched since the last clear_tables, which clears only these units (written as chdirty)
chdirty:    resq 1              ; CONTHIST: bit k = unit k has searched since the last clear of its chtab (written only by the main thread)
alignb 64
; ---- shared state (unit 0 only): read by every unit.  Written only by the main thread while no search is running, except the
; ---- transposition table contents and the hot line above.
bestmv:     resd 1
canstop:    resd 1
quitflag:   resd 1
verifyflag: resd 1
uci_mode:   resd 1
hardlim:    resq 1
softlim:    resq 1
starttime:  resq 1
maxdepth:   resd 1
golimd:     resd 1              ; 1 = "go depth N" was given (smp_vote leaves a fixed-depth search to the main thread)
movetime_def: resd 1
fullm0:     resd 1
istty:      resd 1
pollfd:     resb 8
pendflag:   resd 1              ; 1: pendq holds command lines read during a search, to be run afterwards
pendlen:    resd 1              ; bytes used in pendq (NUL-terminated lines, oldest first)
nsm:        resd 1              ; go searchmoves: number of listed root moves (0 = unrestricted)
moveoh:     resd 1              ; option 'Move Overhead' (ms)
ttmb:       resd 1              ; current table size in MB (power of two)
nodelim:    resq 1              ; go nodes (all ones = no limit)
ttbytes:    resq 1
%if SYZYGY
smoves:     resd 256            ; go searchmoves list (move codes as produced by gen; up to 64 from go, every legal move from tb_root)
%else
smoves:     resd 64             ; go searchmoves list (move codes as produced by gen)
%endif
infflag:    resd 1              ; go infinite: do not report bestmove before stop
polltmo:    resd 1              ; poll() timeout in ms (0 while searching)
tmon:       resd 1              ; time management: 1 = this go uses a real clock (wtime / btime): the TM_* switches may act
tm_prev:    resd 1              ; score of the previous search of this game (TM_FALL); tm_prevok = 0 after ucinewgame / Clear Hash
tm_prevok:  resd 1
ponderflag: resd 1              ; go ponder, no ponderhit yet: no time / node limit, no bestmove
stoponhit:  resd 1              ; the time rule fired while pondering: ponderhit ends the search at once
%ifdef TUNE
tunetab:    resd TUNEN
%endif
zobp:       resq 2048
zobc:       resq 16
zobe:       resq 8
zobs:       resq 1
%if CYCLE
cyc_key:    resq 8192               ; CYCLE: cuckoo table of the reversible piece moves: zob(piece, a) ^ zob(piece, b) ^ zob(side)
cyc_mv:     resd 8192               ; ... bits 0-7 square a, 8-15 square b, 16-31 the step from a to b (0: no square between them)
%endif
mgt:        resw 2048
egt:        resw 2048
%if EV_PAIRS
alignb 64
pairtab:    resd 12*12*256      ; EV_PAIRS: value of a pair (piece a, piece b), packed mg + 65536 * eg, [a*12+b][(t - s) + 119] with 0x88 squares s, t
%endif
%if EV_KZONE
alignb 64
kztab:      resd 24*16*128      ; EV_KZONE: [zone + 12 * mirrored][piece code][0x88 square] for the white king, packed mg + 65536 * eg, White's view
kzoff:      resd 128            ; 0x88 square of the white king -> byte offset of its part of kztab
%endif
lmrtab:     resb 64*64
optr:       resq 1
obuf:       resb 16384
linebuf:    resb LINEMAX
pendq:      resb PENDMAX
ibuf:       resb 65536
ipos:       resq 1
ilen:       resq 1
tsbuf:      resq 2
%if SMP
nthreads:   resd 1              ; option Threads (1 .. SMPMAX): search threads, the main thread included
alignb 8                            ; unit masks: bit k = unit k
smp_run:    resq 1              ; bit k set = the helper thread of unit k was started by the current search and is not joined yet
smp_last:   resq 1              ; the helpers of the search that smp_stop ended last (smp_vote reads and clears it)
%ifdef WIN
smp_hnd:    resq NUNITS         ; thread handle of every helper (CreateThread; closed by smp_stop after the wait)
%else
smp_ctid:   resd NUNITS         ; thread id word of every helper (the kernel clears it and wakes the waiter when the thread ends)
smp_stk:    resq NUNITS         ; stack mapping of every helper: mapped on first use, kept (1 MB + guard page; only the pages used become resident)
%endif
%if SMP_POOL
pool_alive: resq 1              ; bit k set = the pool thread of unit k exists (it searches or waits)
%ifdef WIN
pool_evgo:  resq NUNITS         ; auto-reset event: smp_start -> thread k, "search"
pool_evdone: resq NUNITS        ; auto-reset event: thread k -> smp_stop, "search finished"
%else
pool_gen:   resd NUNITS         ; futex word: search generation of thread k (raised by smp_start)
pool_busy:  resd NUNITS         ; futex word: 1 while thread k searches (cleared by the thread)
%endif
%endif
%endif
alignb 64
ttfb:       resb 1<<20          ; 1 MB table, used only if the operating system refuses every allocation
%endif                          ; UNIT == 0

; ---- thread-local state block (every unit has its own; the symbols are local to the unit's object file).
; ---- Layout notes: [pos_start, pos_end) is what a helper unit copies from unit 0 in one go (unit_import); [rootbest, rpv_end)
; ---- is what it hands back (unit_export); bbp and bbc must stay adjacent (rep stosq in recompute_all).  The layout is the
; ---- same in every unit, so an offset measured in one unit is valid in all of them.
%define TLBL tlb_ %+ UNIT
section .bss
alignb 64
%ifndef WIN
%if BSS_HUGE && NUMA && SMP && UNIT == 0
alignb 4096                         ; unit 0 begins at 0 mod 4 KB, unit k at UNIT * 0xAC0 (see section .bss above)
%endif
%endif
TLBL:
global TLBL
pos_start:
board:      resb 128
stm:        resd 1
castle:     resd 1
epsq:       resd 1
halfm:      resd 1
ksq:        resd 2
hashk:      resq 1
mgsc:       resd 1
egsc:       resd 1
phase:      resd 1
gply:       resd 1
%if PAIRS_LAZY
pend:       resq 1              ; PAIRS_LAZY: byte 0 = 1 while the pair sum of the last move is not in mgsc / egsc yet (pair_flush adds it); a qword keeps the block a multiple of 8
%endif
cnt:        resb 16
%if BB
bbp:        resq 16             ; bitboard of each piece code (1..6 white, 9..14 black)
bbc:        resq 2              ; occupancy of each colour, indexed by the colour bits (0 = white at +0, 8 = black at +8)
%endif
pos_end:
ply:        resd 1
seldep:     resd 1                  ; deepest ply reached (search + quiescence) in the current iteration
%if QSSEE_ON
smq:        resd 1                  ; QSSEE: 1 while quiescence calls score_moves (it then marks the captures that quiescence prunes)
%endif
itdepth:    resd 1                  ; depth of the current iteration (for "info ... currmove")
alignb 8
nodes:      resq 1
%if SYZYGY
tbhits:     resq 1                  ; positions the search found in the tablebases (unit 0 adds the helpers' counters: smp_tbhits)
%endif
rootbest:   resd 1
rootscore:  resd 1
rpvlen:     resd 1
sexcl:      resd 1                  ; SING: the move the next search() call excludes (read and cleared at its entry)
%if TM_EFFORT == 2
effn:       resd 1                  ; TM_EFFORT 2: root moves searched so far in this search (used by the main thread; every unit has the same layout)
effmv:      resd 256                ; ... the moves (a position has at most 218)
alignb 8
effnd:      resq 256                ; ... the nodes spent on each of them
%endif
%if SE_DBL
dexts:      resd MAXPLY+4           ; SE_DBL: [p + 1] = double extensions on the path before ply p
%endif
%if ASP_RD
aspred:     resd 1                  ; ASP_RD: plies taken off the root search of this iteration
%endif
%ifdef SEVERIFY
alignb 8
sevhk:      resq 1                  ; SEVERIFY: hash key of the node that started the exclusion search
%endif
rpvgen:     resd 1                  ; PV_FINAL: raised by pv_saveroot every time the root line changes
lastpvgen:  resd 1                  ; PV_FINAL: rpvgen at the last "info ... pv" line printed (print_info)
rpv:        resd MAXPLY             ; root line belonging to [rootbest] (what "info ... pv" and "ponder" use)
rpv_end:
%if SEEKM
sevals:     resd MAXPLY+17          ; [MAXPLY .. MAXPLY+16]: scratch of the search switches (nmpmin, time management state, SEEKM), see S_* in p4_search.asm
%else
sevals:     resd MAXPLY+16          ; [MAXPLY .. MAXPLY+15]: scratch of the search switches (nmpmin, time management state), see S_* in p4_search.asm
%endif
; principal variation: triangular table, row p holds the line found at ply p in absolute indices p..pvlen[p]-1
pvlen:      resd MAXPLY+4
killers:    resd MAXPLY*2
alignb 64
histtab:    resw 2*128*128          ; [side][from][to] on 0x88 squares; QT_HIST: [side][from attacked][to attacked][from][to] on 0..63
%if QT_HIST
alignb 64
qtm:        resq MAXPLY             ; QT_HIST: attack set of the side not to move at each ply (qt_cur)
qtk:        resq MAXPLY             ; ... and the position key it belongs to
qtcur:      resq 1                  ; score_moves: the attack set of the node being scored
qtsm:       resq 1                  ; score_moves: 1 once qtcur holds it (dword)
%endif
%if ORD_CHK
qcsq:       resq 8                  ; score_moves: [type] = the squares from which a piece of that type of the side to move gives direct check
qcsm:       resq 1                  ; score_moves: 1 once qcsq holds them (dword)
%endif
%if CAPHIST
alignb 64
captab:     resw 16*128*8           ; capture history [piece code * 1024 + to * 8 + victim type] (CAPHIST); CAPT_HIST: + 64 = to attacked
%endif
alignb 64
pvtab:      resd (MAXPLY+2)*MAXPLY
alignb 64
ustack:     resb 32*MAXGAME
%ifdef PAIRVERIFY
alignb 64
pvsave:     resb 2*(pos_end - pos_start)    ; PAIRVERIFY: the block as it was, the block with the pending pair sum added
%endif
alignb 64
%if EV_CORR
corrtab:    resw (2 << CORR_BITS) * CORR_NT   ; correction history of this unit (EV_CORR): [side to move][pawn index]; CORR_X: then the minor piece and the two other-piece tables
alignb 64
%endif
%if CONTHIST
%if CORR_CC & 2
chpm:       resq 1                  ; CORR_CC bit 1: chp[-1] (chdummy), the move of ply - 4 at ply 1 (at ply 0 the last move is missing)
%endif
chp:        resq MAXPLY+4           ; chp[ply + 2] = row of chtab of the move made at ply on the current path (CONTHIST)
%if B2_TTH || B2_PRM
b2mv:       resd MAXPLY+8           ; B2: [p + 2] = the move made at ply p on the current path (0 = a null move or a ProbCut capture)
b2q:        resd MAXPLY+8           ; B2: [p + 2] bit 0 = that move is quiet, bit 1 = the node at ply p had a TT move
b2mc:       resd MAXPLY+8           ; B2: [p + 2] = its move number at the node at ply p
%endif
alignb 64
chtab:      resw 768*768            ; continuation history [prev piece * 64 + prev to][piece * 64 + to], piece 0..11 (CONTHIST)
chdummy:    resw 768                ; the row of "no previous move" (plies -2 / -1, after a null move): stays 0, never updated
alignb 64
%if CORR_CC
cctab:      resw 768*768            ; continuation correction [earlier piece * 64 + to][last piece * 64 + to] (CORR_CC), 1/256 cp
alignb 64
%endif
%if PAWN_HIST
phtab:      resw (1 << PH_BITS) * 768   ; pawn history [bucket][piece * 64 + to] (PAWN_HIST)
phcur:      resq 1                  ; score_moves: the bucket of the node being scored
phsm:       resq 1                  ; score_moves: 1 once phcur holds it (dword)
alignb 64
%endif
%endif
tlb_end:

; ---- Shared symbols: defined once in unit 0 (global) and referenced by the other units (extern).  A helper unit contains only the
; ---- search code, so this is the list of everything that code reads from the front end: tables, limits, flags, the output routines,
; ---- the transposition table pointers.  A symbol missing here is an assembler error ("symbol not defined") in the unit k >= 1 objects.
%if UNIT == 0
%define SHARED global
%else
%define SHARED extern
%endif
SHARED bestmv, canstop, hardlim, infflag, maxdepth, nodelim, nsm, polltmo, quitflag, smoves, softlim, starttime, stopflag
SHARED tmon, tm_prev, tm_prevok, ponderflag, stoponhit
%ifdef TUNE
SHARED tunetab
%endif
%if CONTHIST
SHARED chbase
%endif
SHARED ttage, ttbase, ttmaskv, cpu_sse41, ch_pofs, chdirty, unitran, uci_mode, lmrtab, mgt, egt, zobp, zobc, zobe, zobs, cmask, phasew, pvalue
%if CYCLE
SHARED cyc_key, cyc_mv
%endif
%if QT_HIST
SHARED sq64
%endif
%if EV_PAIRS
SHARED pairtab, pairra, pairrb, sq88tab
%endif
%if EV_KZONE
SHARED kztab, kzoff
%endif
SHARED gettime_ms, ob_ch, ob_flush, ob_move, ob_num, ob_str, poll_input
%ifdef WIN
%if NUMA && SMP && SMP_POOL == 0 && UNIT != 0
extern numa_bind                    ; (p9_numa.asm) a new helper thread places itself on the node of its unit
%endif
%endif
%if SMP == 0
SHARED ob_move_pc
%endif
SHARED s_cmnum, s_currmove, s_hashfull, s_info, s_nodes, s_nps, s_pv, s_score_cp, s_score_mt, s_seldepth, s_tbhits, s_time
%if ROOT_INFO
SHARED s_info0m, s_info0d
%endif
%if SYZYGY
SHARED tb_raw, tb_rawz, tb_decb, tb_decbn, tb_card, tb_pdx, tb_r50, tb_scard, tb_rin, tb_rsc, tb_root
%ifdef TBVERIFY
%ifdef WIN
SHARED os_syscall                   ; (test build) the probe check of every unit ends the process through the Windows layer
%endif
%endif
%endif
%ifdef TTR50VERIFY
%ifndef TBVERIFY
%ifdef WIN
SHARED os_syscall                   ; (test build) the TT_R50 check of every unit ends the process through the Windows layer
%endif
%endif
%endif
%ifdef PAIRVERIFY
%ifndef TBVERIFY
%ifndef TTR50VERIFY
%ifdef WIN
SHARED os_syscall                   ; (test build) pair_verify of every unit ends the process through the Windows layer
%endif
%endif
%endif
%endif
%if BB
SHARED atab, rtab, btab, knight_att, king_att, patt_to, to7, k_nfa, k_nfh, k_r1, k_r3, k_r6, k_r8, k_nr1, k_nr8
%if PPFAST
SHARED qline
%endif
%else
SHARED knightoff, kingoff, bishoff, rookoff, ptab, pcnt
%endif

section .text                   ; everything that follows (all units) is code
