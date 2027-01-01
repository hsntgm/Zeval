
; ---- STOPTEST: "has the search been stopped?".  Unit 0 (and every unit of a build without SMP) looks at the dword stopflag only: the stop request of
; ---- the main thread (GUI stop / quit / EOF, time, node limit).  A helper thread looks at the qword [stopflag] = stopflag OR hstop (the dword right
; ---- behind it, same cache line): the main thread sets hstop when it ends the search itself or stops the helper threads.  Both flags only ever go
; ---- 0 -> 1 while a search runs (they are cleared when no helper thread exists).
%ifdef ORDSTAT
; ---- ORDSTAT (test build, tests/t_ordering.py): move-ordering statistics of the MAIN thread (unit 0); console command "ordstat" prints ordc[0..79].
; ---- Counters only: the search does not read them, the plain build has none of this code (same machine code, same node counts).
; ----   ordc[0]      fail-high nodes of search()               ordc[1..8]   position of the cutoff move among the moves picked: 1 2 3 4 5 6-8 9-16 17+
; ----   ordc[9..12]  cutoff move: TT move / capture or promotion / killer / other quiet move
; ----   ordc[13..19] rank among the quiet moves picked (pruned ones count) of a killer / other quiet cutoff move: 1 2 3 4 5-8 9-16 17+
; ----   ordc[20]     search() nodes with a TT move that pick a first move    ordc[21] of them: the first move picked is the TT move
; ----   ordc[24]     fail-high nodes of qsearch()              ordc[25..28] position of the cutoff move: 1 2 3 4+
; ----   ordc[29]     qsearch() fail-highs in check (evasions)  ordc[62]     of them on the first move
; ----   ordc[30]     fail-highs of search() at depth >= 5      ordc[31]     of them on the first move
; ----   depth classes b = 0..5 for depth 1 2 3 4 5-7 8+:
; ----   ordc[32+b]   fail-highs                                ordc[38+b]   of them on the first move
; ----   ordc[44+b]   fail-highs at a node with a TT move       ordc[50+b]   of them on the first move
; ----   node types t = 0 PV, 1 cut, 2 all (neither):  ordc[56+t] fail-highs, ordc[59+t] of them on the first move
; ----   L_ORDQ (frame slot 132, ORDSTAT only) counts the quiet moves picked at the node.
; ---- ORDCAP (ORDSTAT): the captures at a cutoff.  The scores of the moves picked so far are L_SCORES[0 .. L_IDX - 1] (the cutoff move last;
; ----   with STAGED the counts L_OPOS / L_OGC of ORDFIRST);
; ----   good capture or queen promotion: ORD_GOODLO .. below ORD_TT; bad capture: at most ORD_BADLIM (p1_data.asm).
; ----   64 cutoffs by a good capture   65 ... by the first good capture picked   66 ... sum of the good captures tried before it
; ----   67 cutoffs by a bad capture    68 ... sum of their positions
; ----   69 other cutoffs (killer, quiet, under-promotion) after at least one good capture   70 ... sum of the good captures tried before them
; ----   71 depth >= 5: cutoffs by a good capture   72 ... by the first good capture
%macro ORDCAP 0
%if UNIT == 0
    push rax
    push rcx
    push rdx
    push rsi
    push rdi
%if STAGED
    mov esi, [rbp+L_IDX]            ; STAGED: the earlier picks are not in this list; L_OGC counts the good captures picked
    mov esi, [rbp+rsi*4+L_SCORES-4]
    mov ecx, [rbp+L_OPOS]
    mov edx, [rbp+L_OGC]
    cmp esi, ORD_GOODLO
    jl %%e
    cmp esi, ORD_TT
    jge %%e
    dec edx                         ; not the cutoff move itself
    jmp %%e
%endif
    mov ecx, [rbp+L_IDX]
    mov esi, [rbp+rcx*4+L_SCORES-4]
    xor edx, edx
    xor eax, eax
%%l:lea edi, [rcx-1]
    cmp eax, edi
    jge %%e
    mov edi, [rbp+rax*4+L_SCORES]
    cmp edi, ORD_GOODLO
    jl %%n
    cmp edi, ORD_TT
    jge %%n
    inc edx
%%n:inc eax
    jmp %%l
%%e:cmp esi, ORD_TT
    je %%x
    cmp esi, ORD_GOODLO
    jl %%b
    inc qword [ordc+64*8]
    add [ordc+66*8], rdx
    xor edi, edi
    test edx, edx
    sete dil
    add [ordc+65*8], rdi
    cmp dword [rbp+L_DEPTH], 5
    jl %%x
    inc qword [ordc+71*8]
    add [ordc+72*8], rdi
    jmp %%x
%%b:cmp esi, ORD_BADLIM
    jg %%q
    inc qword [ordc+67*8]
    add [ordc+68*8], rcx
    jmp %%x
%%q:test edx, edx
    jz %%x
    inc qword [ordc+69*8]
    add [ordc+70*8], rdx
%%x:pop rdi
    pop rsi
    pop rdx
    pop rcx
    pop rax
%endif
%endmacro
%macro ORDREC 0
%if UNIT == 0
    push rax
    push rcx
    push rdx
    push rsi
    inc qword [ordc]
%if STAGED
    mov eax, [rbp+L_OPOS]           ; the position of the cutoff move in the order of the node
%else
    mov eax, [rbp+L_IDX]
%endif
    mov ecx, eax
    cmp eax, 5
    jbe %%h
    mov ecx, 6
    cmp eax, 8
    jbe %%h
    mov ecx, 7
    cmp eax, 16
    jbe %%h
    mov ecx, 8
%%h:inc qword [ordc+rcx*8]
    xor esi, esi                    ; esi = 1 for a first-move cutoff
%if STAGED
    cmp dword [rbp+L_OPOS], 1
%else
    cmp dword [rbp+L_IDX], 1
%endif
    sete sil
    cmp dword [rbp+L_DEPTH], 5
    jl %%nd
    inc qword [ordc+30*8]
    add [ordc+31*8], rsi
%%nd:
    mov eax, [rbp+L_DEPTH]          ; depth class
    lea ecx, [rax-1]
    cmp eax, 1
    jge %%d1
    xor ecx, ecx
%%d1:cmp eax, 5
    jl %%d2
    mov ecx, 4
    cmp eax, 8
    jl %%d2
    mov ecx, 5
%%d2:inc qword [ordc+32*8+rcx*8]
    add [ordc+38*8+rcx*8], rsi
    cmp dword [rbp+L_TTMV], 0
    je %%nt
    inc qword [ordc+44*8+rcx*8]
    add [ordc+50*8+rcx*8], rsi
%%nt:
    xor ecx, ecx                    ; node type
    cmp dword [rbp+L_PV], 0
    jne %%ty
    mov ecx, 1
    cmp dword [rbp+L_CUT], 0
    jne %%ty
    mov ecx, 2
%%ty:inc qword [ordc+56*8+rcx*8]
    add [ordc+59*8+rcx*8], rsi
    mov eax, [rbp+L_MV]
    mov ecx, 9
    cmp eax, [rbp+L_TTMV]
    je %%c
    mov ecx, 10
    cmp dword [rbp+L_ISQ], 0
    je %%c
    mov edx, [ply]
    lea rdx, [killers+rdx*8]
    mov ecx, 11
    cmp eax, [rdx]
    je %%c
    cmp eax, [rdx+4]
    je %%c
    mov ecx, 12
%%c:inc qword [ordc+rcx*8]
    cmp ecx, 11
    jb %%done
    mov eax, [rbp+L_ORDQ]
    mov ecx, eax
    cmp eax, 4
    jbe %%q
    mov ecx, 5
    cmp eax, 8
    jbe %%q
    mov ecx, 6
    cmp eax, 16
    jbe %%q
    mov ecx, 7
%%q:inc qword [ordc+12*8+rcx*8]
%%done:
    pop rsi
    pop rdx
    pop rcx
    pop rax
%endif
%endmacro
; ORDFIRST: after the pick of a move in search() (eax = the move, L_IDX already counts it): the first move of a node with a TT move should be the TT move.
; With STAGED it reads L_OPOS, the picks of the node (counted with the good captures among them, L_OGC, right after pick(): the list restarts
; with each stage, and an exclusion search skips its first pick before ORDFIRST).
%macro ORDFIRST 0
%if UNIT == 0
%if STAGED
    cmp dword [rbp+L_OPOS], 1
%else
    cmp dword [rbp+L_IDX], 1
%endif
    jne %%x
    cmp dword [rbp+L_TTMV], 0
    je %%x
    inc qword [ordc+20*8]
    cmp eax, [rbp+L_TTMV]
    jne %%x
    inc qword [ordc+21*8]
%%x:
%endif
%endmacro
%macro ORDQ 0
%if UNIT == 0
    push rax
    push rcx
    inc qword [ordc+24*8]
    mov eax, [rbp+Q_IDX]
    mov ecx, eax
    cmp eax, 4
    jbe %%h
    mov ecx, 4
%%h:inc qword [ordc+24*8+rcx*8]
    cmp dword [rbp+Q_INCHK], 0      ; 0 / not 0 once the move loop runs
    je %%x
    inc qword [ordc+29*8]
    cmp dword [rbp+Q_IDX], 1
    jne %%x
    inc qword [ordc+62*8]
%%x:pop rcx
    pop rax
%endif
%endmacro
%endif
; ---- SESTAT (test build, tests/t_singular.py): counters of the singular test of the main thread, console command "sestat" prints sestc[0..23].
; ----   0 TT move first at a node that may test   1 + depth >= SE_MIND   2 + lower / exact bound   3 + TT depth   4 + no mate score, ply limit
; ----   5 exclusion searches (TT move legal)   6 singular   7 multi-cut   8 neither   9 nodes of the exclusion searches
; ----   12 + 3 * c + k: depth class c (6-7, 8-9, 10-12, 13+), k = 0 searches, 1 singular, 2 multi-cut
; ---- PCVERIFY (test build, ProbCut): counters of the main thread, console command "pcstat" prints pcstc[0..15]:
; ----   0 nodes that tried ProbCut   1 captures searched   2 captures past the quiescence check   3 cuts (would-be cuts in PCVERIFY)
; ----   4 would-be cuts confirmed by the full search   5 refuted (the node did not fail high)   8 + 2 * c / 9 + 2 * c: cuts / refuted by depth
; ----   class c (5-6, 7-8, 9-11, 12+)
%macro PCCNT 1
%ifdef PCVERIFY
%if UNIT == 0
    inc qword [pcstc+%1*8]
%endif
%endif
%endmacro
%macro PCDCNT 1
%ifdef PCVERIFY
%if UNIT == 0
    push rax
    push rcx
    mov eax, [rbp+L_DEPTH]
    xor ecx, ecx
    cmp eax, 7
    jl %%c
    inc ecx
    cmp eax, 9
    jl %%c
    inc ecx
    cmp eax, 12
    jl %%c
    inc ecx
%%c:lea ecx, [rcx*2+%1]
    inc qword [pcstc+rcx*8]
    pop rcx
    pop rax
%endif
%endif
%endmacro
; ---- HSTAT (test build): history-pruning counters of the main thread, console command "hstat" prints hstc[0..17].
; ----   0 CH_PRUNE tests   1 CH_PRUNE prunes   2 .. 8 row(ply - 1) + row(ply - 2) at the test: < -16000, < -8000, < -3000, < 0, < 3000,
; ----   < 8000, >= 8000   9 LMR_HIST steps tested   10 history step -1   11 history step +1   12 .. 17 histtab at that step: < -8000,
; ----   < -2000, < 0, < 2000, < 8000, >= 8000
%macro HSCNT 1
%ifdef HSTAT
%if UNIT == 0
    inc qword [hstc+%1*8]
%endif
%endif
%endmacro
%macro HSB7 1                       ; HSTAT: counter 2 + class of %1 (-16000 -8000 -3000 0 3000 8000)
%ifdef HSTAT
%if UNIT == 0
    push rcx
    mov ecx, 2
    cmp %1, -16000
    jl %%d
    inc ecx
    cmp %1, -8000
    jl %%d
    inc ecx
    cmp %1, -3000
    jl %%d
    inc ecx
    cmp %1, 0
    jl %%d
    inc ecx
    cmp %1, 3000
    jl %%d
    inc ecx
    cmp %1, 8000
    jl %%d
    inc ecx
%%d:inc qword [hstc+rcx*8]
    pop rcx
%endif
%endif
%endmacro
%macro HSB6 1                       ; HSTAT: counter 12 + class of %1 (-8000 -2000 0 2000 8000)
%ifdef HSTAT
%if UNIT == 0
    push rcx
    mov ecx, 12
    cmp %1, -8000
    jl %%d
    inc ecx
    cmp %1, -2000
    jl %%d
    inc ecx
    cmp %1, 0
    jl %%d
    inc ecx
    cmp %1, 2000
    jl %%d
    inc ecx
    cmp %1, 8000
    jl %%d
    inc ecx
%%d:inc qword [hstc+rcx*8]
    pop rcx
%endif
%endif
%endmacro
%macro SECNT 1
%ifdef SESTAT
%if UNIT == 0
    inc qword [sestc+%1*8]
%endif
%endif
%endmacro
%macro SEDCNT 1
%ifdef SESTAT
%if UNIT == 0
    push rax
    push rcx
    mov eax, [rbp+L_DEPTH]
    xor ecx, ecx
    cmp eax, 8
    jl %%c
    mov ecx, 1
    cmp eax, 10
    jl %%c
    mov ecx, 2
    cmp eax, 13
    jl %%c
    mov ecx, 3
%%c:lea ecx, [rcx*2+rcx+12+%1]
    inc qword [sestc+rcx*8]
    pop rcx
    pop rax
%endif
%endif
%endmacro
%macro STOPTEST 0
%if HELPER
    cmp qword [stopflag], 0
%else
    cmp dword [stopflag], 0
%endif
%endmacro
; ---- NODES_ALL: rax = nodes searched so far by ALL threads (the main thread adds the counters of the running helper threads).  Clobbers rax only.
%macro NODES_ALL 0
%if SMP && UNIT == 0
    call smp_nodes
%else
    mov rax, [nodes]
%endif
%endmacro

%if UNIT == 0
; ============================================================
; time control / stdin polling
; ============================================================
poll_input:
    mov rax, [ipos]
    cmp rax, [ilen]
    jb .have
    mov dword [pollfd], 0
    mov word [pollfd+4], 1
    mov word [pollfd+6], 0
    mov eax, 7
    mov edi, pollfd
    mov esi, 1
    mov edx, [polltmo]
    syscall
    test eax, eax
    jle .no
    movzx eax, word [pollfd+6]
    test eax, 1
    jnz .have
    test eax, 0x18              ; POLLERR/POLLHUP without data: finish this search, then exit
    jz .no
    jmp .eof
.no:ret
.have:
    call readline
    cmp eax, -1
    je .eof
    cmp dword [linebuf], 'isre'
    je .rdy
    mov rcx, 'ponderhi'
    cmp [linebuf], rcx
    je .hit
    cmp dword [pendflag], 0     ; script order: once a command is waiting, stop/quit wait behind it ...
    je .imm
    mov ecx, [infflag]          ; ... unless an infinite or ponder search could never end without them
    or ecx, [ponderflag]
    jz .enq
.imm:
    cmp dword [linebuf], 'stop'
    je .stop
    cmp dword [linebuf], 'quit'
    je .quit
.enq:
    test eax, eax               ; empty line: ignore
    jz .no
    ; any other command (position, go, ...) must not be lost: append it to the queue for the main loop.
    ; The queue is read first-in first-out and never blocks the input: a later "stop" is still seen.
    mov ecx, [pendlen]
    lea edx, [rcx+rax+1]
    cmp edx, PENDMAX
    ja .no                      ; queue full: drop the line
    mov [pendlen], edx
    lea edi, [pendq+rcx]
    lea ecx, [rax+1]
    mov esi, linebuf
    rep movsb
    mov dword [pendflag], 1
    ret
.hit:
    cmp dword [ponderflag], 0   ; a stray ponderhit is dropped (queued, it would make a later stop wait)
    je .no
    mov dword [ponderflag], 0
    cmp dword [stoponhit], 0
    jne .stop
    ret
.rdy:
    OBS s_readyok, s_readyok_l
    call ob_flush
    ret
.eof:
    mov dword [quitflag], 1     ; EOF: let a bounded search finish, then exit ...
    mov ecx, [infflag]
    or ecx, [ponderflag]
    jz .no
    mov dword [stopflag], 1     ; ... but nobody is left to send "stop" after "go infinite"
    ret
.quit:
    mov dword [quitflag], 1
    mov dword [pendflag], 0     ; an explicit quit discards whatever is still queued
    mov dword [pendlen], 0
.stop:
    mov dword [stopflag], 1
    ret
%endif                          ; UNIT == 0 (poll_input)

check_time:
%if HELPER
    ret                         ; a helper thread never looks at the clock, the node limit or stdin: the main thread does, and sets stopflag
%else
    cmp dword [ponderflag], 0   ; pondering: only the input can end the search
    jne .poll
    cmp qword [nodelim], -1     ; no "go nodes" limit: do not read the helpers' node counters
    je .nn
    NODES_ALL                   ; go nodes: the limit is a limit of the TOTAL over all threads
    cmp rax, [nodelim]
    jb .nn
    mov dword [stopflag], 1     ; go nodes
.nn:cmp dword [canstop], 0
    je .poll
    call gettime_ms
    sub rax, [starttime]
    cmp rax, [hardlim]
    jl .poll
    mov dword [stopflag], 1
.poll:
    cmp dword [uci_mode], 0
    je .r
    call poll_input
.r: ret
%endif                          ; HELPER == 0 (check_time)

; ============================================================
; transposition table helpers.  Entry (16 bytes): key field 0, data qword 8: move 8 (16 bits), static eval code 10 (u16: eval + 32768,
; 0 = none; EVCACHE), score(i16) 12, depth(u8) 14, flag(u8) 15 = bound (bits 0-1: 1 lower, 2 upper, 3 exact) | age << 2.
; LOCK-FREE: the key field holds  key XOR data.  A writer stores the data qword first (one aligned 8-byte store), then
; key XOR data.  A reader loads the data qword ONCE, loads the key field and accepts the entry only if  key field XOR data == key;
; an entry whose two halves come from different writes does not match and counts as a miss.  Aligned 8-byte stores / loads are atomic
; on x86-64 and stores are not reordered with other stores.  An empty entry is (0, 0).
; Two entries form a bucket (same 32-byte line): index = key & ttmaskv, entries i and i+1.
; The table (ttbase, ttmaskv) is allocated by tt_init / tt_resize (option Hash).
; ============================================================
; ---- Test-only switches (tests/t_ttrace.py, tests/t_ttfuzz.py; none of them is part of the release, with all of them off the code is the plain lock-free table):
; ----   -DTTRACE  TTWINDOW: between the two stores of tt_store a pause loop and sched_yield, so that the other thread runs exactly there
; ----             (makes the race window big enough to be hit even on a one-core machine)
; ----   -DTTPLAIN the lock-free scheme is replaced by a plain one (key stored plainly, four separate data stores): the comparison that must FAIL
; ----   -DTTFUZZ  tt_probe returns a random 16-bit move instead of the stored one: a corrupt table move must never be played
%macro TTWINDOW 0
%ifdef TTRACE
    push rax
    push rcx
    push r11
    mov ecx, 200
%%s:pause
    dec ecx
    jnz %%s
    mov eax, 24                 ; sched_yield (the Windows shim answers ENOSYS: only the pause loop acts there)
    syscall
    pop r11
    pop rcx
    pop rax
%endif
%endmacro
%ifdef TTFUZZ
section .data
ttfz:       dd 2463534242       ; xorshift32 state (every unit has its own; think resets it, so that searches are reproducible)
section .text
%endif
%ifdef STGFUZZ
section .data
stgfz:      dd 88675123         ; STGFUZZ (test build): xorshift32 state for the garbage killers of stage 3
section .text
%endif

; tt_probe(rax = key) -> eax = 1 on hit with rdx = a COPY of the entry's data qword (taken once; the callers decode it, they never look at the
; table again), eax = 0 on miss (then rdx is undefined).  Data qword layout = the entry bytes 8..15: move bits 0-15, eval code 16-31, score (i16) 32-47, depth (u8) 48-55,
; flag (u8) 56-63 = bound (bits 0-1) | age << 2.  clobbers ecx, rdx, r8
tt_probe:
%ifdef NOTT                      ; test builds only (tests/t_units_conc.py): table off, every probe misses, so concurrent searches are deterministic
    xor eax, eax
    ret
%endif
    mov ecx, eax
    and ecx, [ttmaskv]
    shl rcx, 4
    add rcx, [ttbase]           ; rcx = first entry of the bucket
%ifdef TTPLAIN
    cmp [rcx], rax              ; (test build) plain scheme: plain key, the data is read after the key matched
    jne .p1
    mov rdx, [rcx+8]
    jmp .hit
.p1:cmp [rcx+16], rax
    jne .miss
    mov rdx, [rcx+24]
    jmp .hit
%else
    mov rdx, [rcx+8]            ; data qword, loaded ONCE: the check and the copy returned to the caller come from this register
    mov r8, [rcx]
    xor r8, rdx
    cmp r8, rax
    je .hit
    mov rdx, [rcx+24]           ; second entry
    mov r8, [rcx+16]
    xor r8, rdx
    cmp r8, rax
    je .hit
%endif
%ifdef TTPLAIN
.miss:
%endif
    xor eax, eax
    ret
.hit:
%ifdef TTFUZZ
    mov r8d, [ttfz]             ; (test build) replace the move by garbage (16 bits, the range of real moves), keep score / depth / flag
    mov ecx, r8d
    shl ecx, 13
    xor r8d, ecx
    mov ecx, r8d
    shr ecx, 17
    xor r8d, ecx
    mov ecx, r8d
    shl ecx, 5
    xor r8d, ecx
    mov [ttfz], r8d
    shr rdx, 32
    shl rdx, 32
    movzx r8d, r8w
    or rdx, r8
%endif
    mov eax, 1
    ret

%ifdef TTR50VERIFY
; ttr50_v(edi = 1: TT_R50 dropped the score / 0: kept it, esi = the score read, relative to the node) (test build): the decision is
; recomputed from the slack of the fifty-move rule, slack = limit - halfm - distance (a mate: TT_R50M and MATE - |score|; a
; tablebase score: 100 and TBW - |score|); dropped exactly when slack < 0, kept when the score is not decided.  A difference ends
; the process with exit code 21.  Unit 0 counts in ttr50c: decided mates, decided tablebase scores, dropped, kept at slack 0,
; dropped at slack -1, all calls.  Preserves every register.
ttr50_v:
    push rax
    push rcx
    push rdx
    push r8
    mov ecx, esi
    neg ecx
    cmovs ecx, esi                  ; ecx = |score|
    xor r8d, r8d                    ; r8 = the expected decision
%if UNIT == 0
    inc qword [ttr50c+40]
%endif
    cmp ecx, MATEB                  ; MATEB:mate
    jg .mate
%if SYZYGY
    cmp ecx, [tb_decb]              ; DECB: not decided
    jle .judge0
%if UNIT == 0
    inc qword [ttr50c+8]
%endif
    mov eax, 100
    sub eax, [halfm]
    sub eax, TBW
    add eax, ecx                    ; slack = 100 - halfm - (TBW - |score|)
    jmp .judge
%else
    jmp .judge0
%endif
.mate:
%if UNIT == 0
    inc qword [ttr50c]
%endif
    mov eax, TT_R50M
    sub eax, [halfm]
    sub eax, MATE
    add eax, ecx                    ; slack = TT_R50M - halfm - (MATE - |score|)
.judge:
    test eax, eax
    jns .k
    mov r8d, 1
%if UNIT == 0
    inc qword [ttr50c+16]
    cmp eax, -1
    jne .judge0
    inc qword [ttr50c+32]
%endif
    jmp .judge0
.k:
%if UNIT == 0
    jnz .judge0
    inc qword [ttr50c+24]
%endif
.judge0:
    cmp r8d, edi
    jne .bad
    pop r8
    pop rdx
    pop rcx
    pop rax
    ret
.bad:
%ifdef WIN
    mov eax, 60
%else
    mov eax, 231                    ; exit_group
%endif
    mov edi, 21
    syscall
%endif

; tt_store(rax = key, edi = move | eval code << 16, edx = score (mate-adjusted), esi = depth, ecx = bound 1..3)
; same position: keep the old move if the move is 0 and the old eval code if the new one is 0.  TT_KEEP 1: an exact score replaces the entry, another
; one unless the entry is more than 3 plies deeper, whatever its age; the entry that stays takes the new move, eval code and age.  TT_KEEP 0: a deeper
; entry (more than 2 plies) of the current search stays as it is.
; new position: replace the less valuable entry of the bucket (older search / smaller depth).
tt_store:
%ifdef NOTT
    ret
%endif
    push rbx
    push rbp
    mov r8d, eax
    and r8d, [ttmaskv]
    shl r8, 4
    add r8, [ttbase]
    movzx r10d, byte [ttage]
%ifdef TTPLAIN
    cmp [r8], rax               ; (test build) plain scheme: plain key compare
    je .pl0
    lea r9, [r8+16]
    cmp [r9], rax
    jne .victim
    mov r8, r9
.pl0:mov r11, [r8+8]
%else
    mov r11, [r8+8]             ; data qword of the first entry (one load); the key field must be  key XOR data
    mov rbx, [r8]
    xor rbx, r11
    cmp rbx, rax
    je .match
    lea r9, [r8+16]
    mov r11, [r9+8]             ; second entry
    mov rbx, [r9]
    xor rbx, r11
    cmp rbx, rax
    jne .victim
    mov r8, r9
%endif
.match:                         ; r8 = the entry of this position, r11 = its data qword as loaded above
    test di, di
    jnz .m1
    movzx ebx, r11w             ; keep the old move
    or edi, ebx
.m1:test edi, 0xFFFF0000
    jnz .m2
    mov ebx, r11d               ; keep the old eval code
    and ebx, 0xFFFF0000
    or edi, ebx
.m2:
%if TT_KEEP
    cmp ecx, 3                  ; an exact score
    je .write
    mov rbx, r11
    shr rbx, 48
    movzx ebx, bl               ; depth of the entry
    lea ebp, [rsi+3]
    cmp ebx, ebp
    jle .write
    mov r9, r11                 ; the deeper entry stays, with the move and eval code merged above and the age of this search
    shr r9, 56
    and r9d, 3
    shl r10d, 2
    or r9d, r10d
    shl r9, 24
    mov rbx, r11
    shr rbx, 32
    and ebx, 0xFFFFFF           ; score and depth
    or r9, rbx
    shl r9, 32
    mov ebx, edi
    or r9, rbx
    cmp r9, r11
    je .out
    mov [r8+8], r9              ; the data first, then key XOR data (as below)
    TTWINDOW
    xor r9, rax
    mov [r8], r9
    jmp .out
%endif
    mov rbx, r11
    shr rbx, 56                 ; flag byte
    shr ebx, 2                  ; age
    cmp ebx, r10d
    jne .write                  ; entry of an older search: replace
    mov rbx, r11
    shr rbx, 48
    movzx ebx, bl               ; depth
    lea ebp, [rsi+2]
    cmp ebx, ebp
    jle .write
    jmp .out                    ; keep the deeper entry
.victim:
    movzx ebx, byte [r8+14]
    movzx ebp, byte [r8+15]
    shr ebp, 2
    cmp ebp, r10d
    je .v0
    sub ebx, 128
.v0:movzx r11d, byte [r9+14]
    movzx ebp, byte [r9+15]
    shr ebp, 2
    cmp ebp, r10d
    je .v1
    sub r11d, 128
.v1:cmp r11d, ebx
    jge .write
    mov r8, r9
.write:
    shl r10d, 2
    or ecx, r10d                ; flag byte = bound | age << 2
%ifdef TTPLAIN
    mov [r8], rax               ; (test build) plain scheme: the key, then four separate stores of the data
    TTWINDOW
    mov [r8+8], edi
    mov [r8+12], dx
    mov [r8+14], sil
    mov [r8+15], cl
%else
    mov r9d, edi                ; build the data qword: move | score << 32 | depth << 48 | flag << 56
    movzx edx, dx
    shl rdx, 32
    or r9, rdx
    movzx esi, sil
    shl rsi, 48
    or r9, rsi
    shl rcx, 56
    or r9, rcx
    mov [r8+8], r9              ; 1. the data, one aligned 8-byte store ...
    TTWINDOW
    xor r9, rax
    mov [r8], r9                ; 2. ... then key XOR data (a reader that sees only one of the two stores finds no match)
%endif
.out:
    pop rbp
    pop rbx
    ret

%if CONTHIST
; ch_row(edi = move) -> rax = the row of chtab for (piece on from(move), to(move)) in the current position.  clobbers ecx, edx
ch_row:
    mov ecx, edi
    and ecx, 127
    movzx ecx, byte [board+rcx]
    movzx eax, word [ch_pofs+rcx*2]
    mov edx, edi
    shr edx, 7
    and edx, 127
    mov ecx, edx
    and ecx, 7
    add edx, ecx
    shr edx, 1                      ; 0x88 -> 0..63: (to + file) / 2
    add eax, edx
    imul eax, eax, 1536             ; 768 entries of 2 bytes
%if HELPER && CH_SHARED
    add rax, [chbase]               ; CH_SHARED: the helper works in the main thread's table
%else
    add rax, chtab
%endif
    ret

; ch_update(edi = move, esi = bonus): the history update (gravity, +-HIST_LIM) of (piece on from(move), to(move)) in the rows of ply - 1 and
; ply - 2 (chp[ply + 1], chp[ply]); chdummy is left alone.  Keeps esi, edi.  clobbers eax, ecx, edx, r8, r9, r10
%if B2_TTH || B2_PRM
; ch_update_to(edi = move, esi = bonus): ch_update for a move that is already made (the piece on to(move)), in the rows of [ply] as ch_update
; uses them: called with [ply] one lower for the parent's move.  Same registers as ch_update.
ch_update_to:
    mov ecx, edi
    shr ecx, 7
    and ecx, 127
    movzx ecx, byte [board+rcx]
    jmp ch_update.pc
%endif
ch_update:
    mov ecx, edi
    and ecx, 127
    movzx ecx, byte [board+rcx]
%if B2_TTH || B2_PRM
.pc:
%endif
    movzx r9d, word [ch_pofs+rcx*2]
    mov edx, edi
    shr edx, 7
    and edx, 127
    mov ecx, edx
    and ecx, 7
    add edx, ecx
    shr edx, 1
    add r9d, edx                    ; r9 = piece * 64 + sq64(to)
    mov eax, [ply]
    mov r10, [chp+rax*8+8]          ; row of the previous move
    call .one
    mov eax, [ply]
    mov r10, [chp+rax*8]            ; row of the move before it; falls into .one, whose ret returns to the caller
.one:
    cmp r10, chdummy
    je .r
    movsx edx, word [r10+r9*2]
    mov r8d, esi
    test r8d, r8d
    jns .p
    neg r8d
.p: imul r8d, edx
    sar r8d, 14
    mov eax, esi
    sub eax, r8d
    add edx, eax
    cmp edx, HIST_LIM
    jle .c1
    mov edx, HIST_LIM
.c1:cmp edx, -HIST_LIM
    jge .c2
    mov edx, -HIST_LIM
.c2:mov [r10+r9*2], dx
.r: ret
%if PAWN_HIST
; ph_cur -> rax = the pawn history bucket of the position on the board: phtab + bucket * 1536, bucket = the top PH_BITS bits of the hash of
; both pawn bitboards that corr_ptr mixes (black's multiplied first, so that no white and black pawn cancel).  Keeps every other register.
ph_cur:
    push rcx
    mov rax, [bbp+72]               ; black pawns
    mov rcx, 0xC2B2AE3D27D4EB4F
    imul rax, rcx
    xor rax, [bbp+8]                ; white pawns
    mov rcx, 0x9E3779B97F4A7C15
    imul rax, rcx
    shr rax, 64-PH_BITS
    imul eax, eax, 1536
    add rax, phtab
%ifdef PHVERIFY
    call ph_v
%endif
    pop rcx
    ret
; ph_update(edi = move, esi = bonus): the continuation-row update (gravity, +-HIST_LIM) of (piece on from(move), to(move)) in the bucket of
; the position on the board (the move is not made).  Keeps esi, edi.  clobbers eax, ecx, edx, r8, r9, r10
ph_update:
    mov ecx, edi
    and ecx, 127
    movzx ecx, byte [board+rcx]
    movzx r9d, word [ch_pofs+rcx*2]
    mov edx, edi
    shr edx, 7
    and edx, 127
    mov ecx, edx
    and ecx, 7
    add edx, ecx
    shr edx, 1
    add r9d, edx                    ; r9 = piece * 64 + sq64(to)
    call ph_cur
    mov r10, rax
    jmp ch_update.one               ; (its ret returns to the caller)
%ifdef PHVERIFY
; ph_v (test build): rax = a bucket from ph_cur.  The same hash of pawn bitboards built from the mailbox (not from bbp) must give it; else exit
; 39.  Keeps every register.
ph_v:
    push rcx
    push rdx
    push rsi
    push rdi
    push r8
    xor esi, esi                    ; white pawns
    xor edi, edi                    ; black pawns
    xor ecx, ecx                    ; 0x88 square
.l: test ecx, 0x88
    jnz .n
    movzx edx, byte [board+rcx]
    mov r8d, ecx
    and r8d, 7
    add r8d, ecx
    shr r8d, 1                      ; 0 .. 63
    cmp edx, 1                      ; white pawn
    jne .b
    bts rsi, r8
    jmp .n
.b: cmp edx, 9                      ; black pawn
    jne .n
    bts rdi, r8
.n: inc ecx
    cmp ecx, 128
    jb .l
    mov rdx, 0xC2B2AE3D27D4EB4F
    imul rdi, rdx
    xor rdi, rsi
    mov rdx, 0x9E3779B97F4A7C15
    imul rdi, rdx
    shr rdi, 64-PH_BITS
    imul edi, edi, 1536
    add rdi, phtab
    cmp rdi, rax
    jne .bad
    pop r8
    pop rdi
    pop rsi
    pop rdx
    pop rcx
    ret
.bad:
    mov eax, 231                    ; exit_group
    mov edi, 39
    syscall
%endif
%endif
%endif
%if ORD_CHK
; qc_cur: qcsq[type] = the squares from which a pawn, knight, bishop, rook or queen (type 1 .. 5) of the side to move attacks the enemy king,
; with the occupancy of the board: a quiet move to such a square gives direct check (the moving piece cannot block its own line: the king
; of the side not to move is not in check).  All 0 when the side to move is in check.  qcsq[0], [6], [7] stay 0.  Keeps every register.
qc_cur:
    push rax
    push rcx
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    mov esi, [stm]
    mov eax, esi
    shr eax, 1
    mov edi, [ksq+rax]              ; own king (0x88)
%if QT_HIST
    call qt_cur                     ; rax = the attack set of the side not to move (kept per ply; score_moves needs it next anyway)
    mov ecx, edi
    and ecx, 7
    add ecx, edi
    shr ecx, 1
    bt rax, rcx
    jc .chk
%else
    xor esi, 8
    call attacked                   ; by the side not to move?
    test eax, eax
    jnz .chk
    mov esi, [stm]
%endif
    mov eax, esi
    xor eax, 8
    shr eax, 1
    mov edi, [ksq+rax]              ; enemy king (0x88)
    mov eax, edi
    and eax, 7
    add edi, eax
    shr edi, 1                      ; 0..63
    shl esi, 6                      ; patt_to[side to move]: where its pawn attacks the square
    mov rax, [patt_to+rsi+rdi*8]
    mov [qcsq+8], rax
    mov rax, [knight_att+rdi*8]
    mov [qcsq+16], rax
    mov r10, [bbc]
    or r10, [bbc+8]                 ; occupancy of both colours
    shl edi, 5                      ; record offset of the square
    mov rax, r10
    and rax, [btab+rdi]
    imul rax, [btab+rdi+8]
    mov ecx, [btab+rdi+24]
    shr rax, cl
    mov rdx, [btab+rdi+16]
    mov r8, [rdx+rax*8]
    mov [qcsq+24], r8
    mov rax, r10
    and rax, [rtab+rdi]
    imul rax, [rtab+rdi+8]
    mov ecx, [rtab+rdi+24]
    shr rax, cl
    mov rdx, [rtab+rdi+16]
    mov rax, [rdx+rax*8]
    mov [qcsq+32], rax
    or rax, r8
    mov [qcsq+40], rax
    jmp .out
.chk:
    xor eax, eax
    mov [qcsq+8], rax
    mov [qcsq+16], rax
    mov [qcsq+24], rax
    mov [qcsq+32], rax
    mov [qcsq+40], rax
.out:
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rdx
    pop rcx
    pop rax
    ret
%ifdef QCVERIFY
%if UNIT == 0
; qc_v (test build, unit 0): edi = -1 / 0, the answer of qcsq for the quiet move of the piece of type ebp from ecx to edx (0x88).  The mailbox
; must give the same: 0 when the side to move is in check (attacked_88), else whether the piece standing on the destination, with the origin
; empty, attacks the enemy king (pawn and knight offsets, rays for the sliders).  Else exit 42.  Keeps every register.
qc_v:
    push rax
    push rcx
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    push rbx
    push rcx
    push rdx
    mov esi, [stm]
    mov eax, esi
    shr eax, 1
    mov edi, [ksq+rax]
    xor esi, 8
    call attacked_88
    pop rdx
    pop rcx
    xor ebx, ebx                    ; the answer of the mailbox
    test eax, eax
    jnz .cmp
    mov esi, [stm]
    mov eax, esi
    xor eax, 8
    shr eax, 1
    mov r8d, [ksq+rax]              ; enemy king (0x88)
    cmp ebp, 1
    jne .nopw
    lea eax, [rdx+15]               ; a white pawn attacks to + 15 and to + 17, a black one to - 15 and to - 17
    lea r9d, [rdx+17]
    test esi, esi
    jz .pw
    lea eax, [rdx-15]
    lea r9d, [rdx-17]
.pw:cmp eax, r8d
    je .yes
    cmp r9d, r8d
    je .yes
    jmp .cmp
.nopw:
    cmp ebp, 6
    je .cmp                         ; a king move gives no direct check
    mov r9, [ptab+rbp*8]            ; offsets of the type
    mov r10d, [pcnt+rbp*4]
    xor r11d, r11d
.dir:
    movsx eax, byte [r9+r11]
    mov esi, edx
.ray:
    add esi, eax
    test esi, 0x88
    jnz .ndir
    cmp esi, r8d
    je .yes
    cmp ebp, 2
    je .ndir                        ; a knight: one step
    cmp esi, ecx
    je .ray                         ; the origin is empty after the move
    cmp byte [board+rsi], 0
    je .ray
.ndir:
    inc r11d
    cmp r11d, r10d
    jb .dir
    jmp .cmp
.yes:
    mov ebx, -1
.cmp:
    cmp ebx, [rsp+8*5]              ; the pushed edi (the caller's answer, -1 / 0)
    jne .bad
    pop rbx
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rdx
    pop rcx
    pop rax
    ret
.bad:
    mov eax, 231                    ; exit_group
    mov edi, 42                     ; QCVERIFY: a check square of score_moves differs from the mailbox
    syscall
%endif
%endif
%endif
; ============================================================
; move ordering helpers
; ============================================================
; score_moves(rdi = moves, rsi = scores, edx = n, ecx = ttmove)
%if CAPHIST
; caph_add: esi += captab of the move [r8 + rbx * 4] (score_moves).  Clobbers eax ecx edx edi.
caph_add:
    mov edi, [r8+rbx*4]
    call cap_index
    test eax, eax
    js .n
    movsx eax, word [captab+rax*2]
    add esi, eax
.n: ret
%endif
%if STAGED
; stg_kok(edi = killer, esi = TT move) -> eax = 1: STAGED searches the killer in stage 3.  It is not 0, not the TT move, a quiet move here
; (empty destination, no promotion, no en passant: the moves that score_moves gives a killer score) and in gen's list (tt_pseudo, which
; rejects castling: a castling killer is searched in stage 4 with its killer score).  Clobbers what tt_pseudo clobbers.
stg_kok:
    xor eax, eax
    test edi, edi
    jz .r
    cmp edi, esi
    je .r
    test edi, 0xFFFFC000
    jnz .r                          ; a promotion field (or more than 16 bits)
    mov ecx, edi
    and ecx, 127                    ; from
    mov edx, edi
    shr edx, 7
    and edx, 127                    ; to
    cmp byte [board+rdx], 0
    jne .r                          ; a capture: stage 2
    movzx r8d, byte [board+rcx]
    and r8d, 7
    cmp r8d, 1
    jne .t
    mov r9d, ecx
    xor r9d, edx
    and r9d, 7
    jnz .r                          ; a pawn that moves diagonally onto an empty square: en passant, stage 2
    mov r9d, edx
    and r9d, 0x70
    jz .r                           ; a pawn on the last rank: a promotion
    cmp r9d, 0x70
    je .r
.t: jmp tt_pseudo
.r: ret
%endif
%if QT_HIST
; QTIDX mask, from, to, index, tmp (64-bit registers): index (in: side << 14, side = 0 / 8 shifted left by 11) += from attacked << 13 +
; to attacked << 12 + from64 << 6 + to64, the histtab entry of QT_HIST.  from / to come in as 0x88 squares and leave as 0..63.
%macro QTIDX 5
    movzx %2, byte [sq64+%2]
    movzx %3, byte [sq64+%3]
    xor %5, %5
    bt %1, %2
    adc %5, %5                      ; from attacked
    bt %1, %3
    adc %5, %5                      ; * 2 + to attacked
    shl %5, 12
    add %4, %5
    shl %2, 6
    add %4, %2
    add %4, %3
%endmacro
%endif
score_moves:
    push rbx
    push rbp
    push r12
    push r13
%if CONTHIST
    push r14
    push r15
%endif
    mov r8, rdi
    mov r9, rsi
    mov r10d, edx
    mov r11d, ecx
    mov eax, [ply]
    mov r12d, [killers+rax*8]
    mov r13d, [killers+rax*8+4]
%if QT_HIST
    mov dword [qtsm], 0             ; the attack set is fetched at the first quiet move (CAPT_HIST: or capture)
%endif
%if PAWN_HIST
    mov dword [phsm], 0             ; the pawn history bucket too
%endif
%if ORD_CHK
    mov dword [qcsm], 0             ; and the check squares
%endif
%if CONTHIST
    mov r14, [chp+rax*8+8]          ; row of the previous move (ply - 1)
    mov r15, [chp+rax*8]            ; row of the move before it (ply - 2)
%endif
    xor ebx, ebx
.l: cmp ebx, r10d
    jge .done
    mov edi, [r8+rbx*4]
    cmp edi, r11d
    jne .nott
    mov dword [r9+rbx*4], ORD_TT
    jmp .next
.nott:
    mov ecx, edi
    and ecx, 127                ; from
    mov edx, edi
    shr edx, 7
    and edx, 127                ; to
    movzx eax, byte [board+rcx]
    movzx esi, byte [board+rdx] ; victim code
    mov ebp, eax
    and ebp, 7                  ; mover type
    test esi, esi
    jnz .cap
    cmp ebp, 1
    jne .quiet
    mov eax, edx
    and eax, 0xF0
    cmp eax, 0x70
    je .promo
    test eax, eax
    jz .promo
    mov eax, ecx
    and eax, 7
    mov esi, edx
    and esi, 7
    cmp eax, esi
    je .quiet
    mov esi, 1                  ; en passant: victim = pawn
    jmp .cap
.promo:
    mov eax, edi
    shr eax, 14
    cmp eax, 3
    jne .under
    mov dword [r9+rbx*4], ORD_QPROMO
    jmp .next
.under:
    mov dword [r9+rbx*4], ORD_UNDER
    jmp .next
.cap:
    cmp ebp, 1
    jne .cap2
    mov eax, edx
    and eax, 0xF0
    cmp eax, 0x70
    je .pc
    test eax, eax
    jnz .cap2
.pc:mov eax, edi
    shr eax, 14
    cmp eax, 3
    jne .under
.cap2:
%if CAPT_HIST
    cmp dword [qtsm], 0
    jne .cts
    call qt_cur                     ; the attack set of this node, for the captures (cap_index) and the quiet moves below
    mov [qtcur], rax
    mov dword [qtsm], 1
.cts:
%endif
    movzx eax, byte [board+rcx]
    mov eax, [pvalue+rax*4]     ; attacker value
    mov edx, [pvalue+rsi*4]     ; victim value
%ifdef TUNE
    TUSE 99
    mov esi, [tunetab+99*4]
    imul esi, edx               ; victim * T99 (CAP_MVW)
%elif CAP_MVW == 16
    lea esi, [rdx*8]
    add esi, esi                ; victim * CAP_MVW
%else
    imul esi, edx, CAP_MVW
%endif
    sub esi, eax                ; MVV-LVA
%if SEE_ORD && CAPHIST >= 2
    push r8                     ; CAPHIST 2: good / bad by SEE >= CAP_SEEB - (captab >> CAP_SEESH)
    push r9
    push r10
    push r11
    push rsi
    mov r11d, eax               ; attacker value (r8 .. r11 are saved above)
    mov r10d, edx               ; victim value
    mov edi, [r8+rbx*4]
    call cap_index
    xor esi, esi
    test eax, eax
    js .ch0
    movsx esi, word [captab+rax*2]
.ch0:
%if CAPIDX_ON
    mov ebp, esi                ; CAPIDX: the captab value of this move, added to the score below (see_ge keeps rbp)
%endif
%if CAP_SEEPOS == 0
    mov eax, esi                ; only bad history moves the threshold
    sar eax, 31
    and esi, eax
%endif
    cmp r11d, r10d
    jg .chs
    test esi, esi
    jns .chg                    ; attacker worth no more than the victim and no bad history: good without SEE
.chs:
%ifdef TUNE
    TUSE 78
    TUSE 79
    mov ecx, [tunetab+79*4]     ; T79 CAP_SEESH, T78 CAP_SEEB
    sar esi, cl
    neg esi
    add esi, [tunetab+78*4]
%else
    sar esi, CAP_SEESH
    neg esi
    add esi, CAP_SEEB           ; good history lowers the threshold, bad history raises it
%endif
    mov edi, [r8+rbx*4]
    call see_ge
    pop rsi
    pop r11
    pop r10
    pop r9
    pop r8
    test eax, eax
    jz .bad
    jmp .good
.chg:
    pop rsi
    pop r11
    pop r10
    pop r9
    pop r8
    jmp .good
%elif SEE_ORD
    cmp eax, edx
    jle .good                   ; attacker worth no more than the victim: the capture cannot lose material
    push r8
    push r9
    push r10
    push r11
    push rsi
    mov edi, [r8+rbx*4]
    xor esi, esi
    call see_ge                 ; static exchange >= 0 ?
    pop rsi
    pop r11
    pop r10
    pop r9
    pop r8
    test eax, eax
    jz .bad
%else
    add edx, 50
    cmp eax, edx
    jg .bad
%endif
.good:
%if CAPIDX_ON
    add esi, ebp                ; the value kept at .ch0 (= what caph_add would look up)
%elif CAPHIST
    call caph_add
%endif
    add esi, ORD_GOOD
    mov [r9+rbx*4], esi
    jmp .next
.bad:
%if QSSEE_ON
    ; QSSEE: SEE < t = CAP_SEEB - (captab >> CAP_SEESH).  With t <= -QS_SEEM the capture is one that quiescence prunes (SEE < -QS_SEEM): mark it
    ; (bit 16 of its list entry)
    cmp dword [smq], 0
    je .nmk
    mov eax, ebp
    sar eax, CAP_SEESH
    cmp eax, CAP_SEEB + QS_SEEM
    jl .nmk                     ; captab >> CAP_SEESH < CAP_SEEB + QS_SEEM: t > -QS_SEEM, SEE < -QS_SEEM is not known
    or dword [r8+rbx*4], 0x10000
.nmk:
%endif
%if CAPIDX_ON
    add esi, ebp
%elif CAPHIST
    call caph_add
%endif
%if SEE_BADLAST
    sub esi, -ORD_BAD           ; behind every quiet move
%else
    add esi, ORD_BAD
%endif
    mov [r9+rbx*4], esi
    jmp .next
.quiet:
    cmp edi, r12d
    jne .k2
    mov dword [r9+rbx*4], ORD_KILL1
    jmp .next
.k2:cmp edi, r13d
    jne .hist
    mov dword [r9+rbx*4], ORD_KILL2
    jmp .next
.hist:
%if ORD_CHK
    cmp dword [qcsm], 0             ; ecx = from, edx = to (0x88), ebp = type of the moved piece
    jne .qch
    call qc_cur                     ; the check squares of this node (keeps every register)
    mov dword [qcsm], 1
.qch:
    mov eax, edx
    and eax, 7
    add eax, edx
    shr eax, 1                      ; to, 0..63
    mov rdi, [qcsq+rbp*8]
    bt rdi, rax                     ; CF: the move gives direct check
%ifdef QCVERIFY
%if UNIT == 0
    sbb edi, edi
    call qc_v
    bt edi, 0
%endif
%endif
    mov dword [r9+rbx*4], 0         ; the check bonus of the move, added to its score below
    jc .qcy
.qcn:
%endif
%if PAWN_HIST
    cmp dword [phsm], 0
    jne .phh
    call ph_cur                     ; the bucket of this node (keeps every other register)
    mov [phcur], rax
    mov dword [phsm], 1
.phh:
%ifdef PHVERIFY
    call ph_cur                     ; test build: the kept bucket is the one of this position
    cmp rax, [phcur]
    jne .phvf
%endif
%endif
%if CONTHIST
    movzx esi, byte [board+rcx]     ; continuation: row(ply - 1)[piece][to] + row(ply - 2)[piece][to]
    movzx esi, word [ch_pofs+rsi*2]
    mov edi, edx
    and edi, 7
    add edi, edx
    shr edi, 1
    add esi, edi
    movsx edi, word [r14+rsi*2]
%if PAWN_HIST
    mov rax, [phcur]                ; + phtab[bucket][piece][to]
    movsx eax, word [rax+rsi*2]
    add edi, eax
%endif
    movsx esi, word [r15+rsi*2]
    add esi, edi
%endif
%if QT_HIST
    cmp dword [qtsm], 0
    jne .qth
    call qt_cur                     ; the attack set of this node (keeps every other register)
    mov [qtcur], rax
    mov dword [qtsm], 1
.qth:
    mov rbp, [qtcur]
    mov eax, [stm]
    shl eax, 11
    QTIDX rbp, rcx, rdx, rax, rdi
%ifdef QTVERIFY
    push rsi
    mov edi, [r8+rbx*4]
    mov esi, [stm]
    call qtv_idx
    pop rsi
%endif
%else
    mov eax, [stm]
    shl eax, 11
    shl ecx, 7
    add eax, ecx
    add eax, edx
%endif
    movsx eax, word [histtab+rax*2]
%if CONTHIST
%if PAWN_HIST
%define ORD_FIX 1
%elifdef TUNE
%define ORD_FIX 0
%else
%define ORD_FIX (ORD_HW == 128)
%endif
%if ORD_FIX
    add eax, eax                    ; 2 * history + the two continuation values: within +-ORD_QMAX (p1_data.asm)
    add eax, esi
%else
    LOADT edx, 96, ORD_HW           ; (2 * T96 * history + (256 - T96) * the two continuation values) / 128
    imul eax, edx
    add eax, eax
    neg edx
    add edx, 256
    imul esi, edx
    add eax, esi
    sar eax, 7
%endif
%endif
%if ORD_CHK
    add eax, [r9+rbx*4]             ; + ORD_CHK for a direct check
%endif
    mov [r9+rbx*4], eax
.next:
    inc ebx
    jmp .l
%if ORD_CHK
.qcy:
%if ORD_CHKSEE
    push rcx                        ; a direct check: the bonus only when its SEE is at least -ORD_CHKM
    push rdx
    push r8
    push r9
    push r10
    push r11
    mov edi, [r8+rbx*4]
    mov esi, -ORD_CHKM
    call see_ge                     ; (keeps rbx, rbp)
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdx
    pop rcx
    test eax, eax
    jz .qcn
%endif
    mov dword [r9+rbx*4], ORD_CHK
    jmp .qcn
%endif
%ifdef PHVERIFY
.phvf:
    mov eax, 231                    ; exit_group
    mov edi, 41                     ; PHVERIFY: score_moves read another bucket than the one of its position
    syscall
%endif
.done:
%ifdef BANDVERIFY
    call band_v
%endif
    lea rax, [r9+r10*4]
    mov dword [rax], 0x80000000   ; pick() reads up to 3 entries past n
    mov dword [rax+4], 0x80000000
    mov dword [rax+8], 0x80000000
    mov dword [rax+12], 0x80000000
%if CONTHIST
    pop r15
    pop r14
%endif
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

%ifdef BANDVERIFY
; band_v (test build, at the end of score_moves: r8 = moves, r9 = scores, r10d = n, r11d = TT move, r12d / r13d = killers): every score lies
; in the band of its class (p1_data.asm, move ordering scores): the TT move ORD_TT; a quiet move (empty destination, no promotion, no en
; passant) the killer score of its killer slot, else within +-ORD_QMAX; any other move ORD_QPROMO, ORD_UNDER, ORD_GOODLO .. ORD_GOODHI or
; ORD_BADLO .. ORD_BADHI.  Else exit 38.  Keeps every register.
band_v:
    push rax
    push rbx
    push rcx
    push rdx
    push rsi
    xor ebx, ebx
.l: cmp ebx, r10d
    jge .ok
    mov edi, [r8+rbx*4]
    and edi, 0xFFFF                 ; (bit 16: the QSSEE mark)
    mov esi, [r9+rbx*4]
    cmp edi, r11d
    jne .ntt
    cmp esi, ORD_TT
    jne .bad
    jmp .n
.ntt:
    mov ecx, edi
    and ecx, 127                    ; from
    mov edx, edi
    shr edx, 7
    and edx, 127                    ; to
    cmp byte [board+rdx], 0
    jne .nq                         ; a capture
    movzx eax, byte [board+rcx]
    and eax, 7
    cmp eax, 1
    jne .q                          ; a piece other than a pawn onto an empty square
    mov eax, edx
    and eax, 0x70
    jz .nq                          ; a promotion
    cmp eax, 0x70
    je .nq
    mov eax, ecx
    xor eax, edx
    test eax, 7
    jnz .nq                         ; en passant
.q: cmp edi, r12d
    jne .q2
    cmp esi, ORD_KILL1
    jne .bad
    jmp .n
.q2:cmp edi, r13d
    jne .q3
    cmp esi, ORD_KILL2
    jne .bad
    jmp .n
.q3:cmp esi, ORD_QMAX
    jg .bad
    cmp esi, -ORD_QMAX
    jl .bad
    jmp .n
.nq:cmp esi, ORD_QPROMO
    je .n
    cmp esi, ORD_UNDER
    je .n
    cmp esi, ORD_GOODLO
    jl .nb
    cmp esi, ORD_GOODHI
    jle .n
.nb:cmp esi, ORD_BADLO
    jl .bad
    cmp esi, ORD_BADHI
    jg .bad
.n: inc ebx
    jmp .l
.ok:pop rsi
    pop rdx
    pop rcx
    pop rbx
    pop rax
    ret
.bad:
    mov eax, 231                    ; exit_group
    mov edi, 38
    syscall
%endif
%if SIMDPICK >= 3
; pick(rdi = moves, rsi = scores, edx = idx, ecx = n) -> eax = best remaining move (swapped into idx)
; PICK1P name, sse41: SSE2 (0) or SSE4.1 pmaxsd / pminsd (1).  ONE pass over scores[idx..n) that carries, per lane, the running maximum and the index
; where it was first reached (strict '>' keeps the first one); then the maximum over the four lanes and the LOWEST index among the lanes
; that hold it = the first index holding the global maximum, the result of the scalar loop (no second scan loop).
; Needs scores[n .. n+2] = INT_MIN (written by score_moves).  Clobbers r8-r11, xmm0-xmm5 only (volatile in the Win64 ABI too:
; a Windows helper thread returns to the system, which expects xmm6-xmm15 unchanged).
%macro PICK1P 2
%1:
    lea r9, [rsi+rdx*4]
    lea r10, [rsi+rcx*4]
    movdqu xmm0, [r9]               ; running maximum per lane
    movd xmm3, edx
    pshufd xmm3, xmm3, 0
    paddd xmm3, [.c0123]            ; index of the maximum per lane
    movdqa xmm4, xmm3               ; index of the vector being examined
    lea r11, [r9+16]
.m: cmp r11, r10
    jae .h
    paddd xmm4, [.c4]
    movdqu xmm1, [r11]
    movdqa xmm2, xmm1
    pcmpgtd xmm2, xmm0              ; lanes where the new score is larger
%if %2
    pmaxsd xmm0, xmm1
%else
    pxor xmm1, xmm0                 ; maximum: xmm0 ^= (xmm0 ^ new) & mask
    pand xmm1, xmm2
    pxor xmm0, xmm1
%endif
    movdqa xmm5, xmm4               ; index: xmm3 ^= (xmm3 ^ xmm4) & mask
    pxor xmm5, xmm3
    pand xmm5, xmm2
    pxor xmm3, xmm5
    add r11, 16
    jmp .m
.h:
%if %2
    pshufd xmm1, xmm0, 0x4E
    pmaxsd xmm1, xmm0
    pshufd xmm2, xmm1, 0xB1
    pmaxsd xmm2, xmm1               ; all four lanes = maximum
    pcmpeqd xmm2, xmm0              ; lanes that hold it
    pandn xmm2, [.cbig]             ; the other lanes: index + 0x40000000
    paddd xmm3, xmm2
    pshufd xmm1, xmm3, 0x4E
    pminsd xmm1, xmm3
    pshufd xmm2, xmm1, 0xB1
    pminsd xmm2, xmm1               ; lowest candidate index
%else
    pshufd xmm1, xmm0, 0x4E
    movdqa xmm2, xmm1
    pcmpgtd xmm2, xmm0
    pxor xmm1, xmm0
    pand xmm1, xmm2
    pxor xmm1, xmm0                 ; max of the lane pairs
    pshufd xmm2, xmm1, 0xB1
    movdqa xmm4, xmm2
    pcmpgtd xmm4, xmm1
    pxor xmm2, xmm1
    pand xmm2, xmm4
    pxor xmm2, xmm1                 ; all four lanes = maximum
    pcmpeqd xmm2, xmm0              ; lanes that hold it
    pandn xmm2, [.cbig]             ; the other lanes: index + 0x40000000
    paddd xmm3, xmm2
    pshufd xmm1, xmm3, 0x4E
    movdqa xmm2, xmm3
    pcmpgtd xmm2, xmm1              ; lanes where the other half is smaller
    pxor xmm1, xmm3
    pand xmm1, xmm2
    pxor xmm1, xmm3                 ; min of the lane pairs
    pshufd xmm2, xmm1, 0xB1
    movdqa xmm4, xmm1
    pcmpgtd xmm4, xmm2
    pxor xmm2, xmm1
    pand xmm2, xmm4
    pxor xmm2, xmm1                 ; lowest candidate index
%endif
    movd r8d, xmm2
%ifdef PICKVERIFY
    push rbx                    ; test build: the scalar loop must find the same index
    push rax
    mov eax, [r9]
    mov rbx, r9
    lea r11, [r9+4]
.vl:cmp r11, r10
    jae .vd
    cmp [r11], eax
    jle .vn
    mov eax, [r11]
    mov rbx, r11
.vn:add r11, 4
    jmp .vl
.vd:sub rbx, rsi
    shr ebx, 2
    cmp ebx, r8d
    jne .pickfail
    pop rax
    pop rbx
%endif
    mov eax, [rdi+r8*4]
    mov r10d, [rdi+rdx*4]
    mov [rdi+rdx*4], eax
    mov [rdi+r8*4], r10d
    mov r11d, [rsi+rdx*4]
    mov r10d, [rsi+r8*4]
    mov [rsi+rdx*4], r10d
    mov [rsi+r8*4], r11d
    ret
align 16
.c0123: dd 0, 1, 2, 3
.c4:    dd 4, 4, 4, 4
.cbig:  dd 0x40000000, 0x40000000, 0x40000000, 0x40000000
%ifdef PICKVERIFY
.pickfail:
%ifdef WIN
%error "PICKVERIFY is a Linux test build"
%endif
    mov eax, 231                ; exit_group
    mov edi, 6
    syscall
%endif
%endmacro
%if SIMDPICK == 5
; SIMDPICK 5: both copies; cpu_sse41 (CPUID leaf 1, ECX bit 19, set once at start-up) selects one.  The branch has the same outcome in
; every call, so it costs next to nothing.
pick:
    cmp byte [cpu_sse41], 0
    jne pick_s41
PICK1P pick_s2, 0
PICK1P pick_s41, 1
%else
PICK1P pick, SIMDPICK == 4
%endif

%elif SIMDPICK
; pick(rdi = moves, rsi = scores, edx = idx, ecx = n) -> eax = best remaining move (swapped into idx)
; SSE2: max over scores[idx..n) four at a time, then the FIRST index holding that max (same result as the scalar loop with strict '>').
; Needs scores[n .. n+3] = INT_MIN (written by score_moves).  Clobbers r8-r11, xmm0-xmm2.
pick:
    lea r9, [rsi+rdx*4]
    lea r10, [rsi+rcx*4]
    movdqu xmm0, [r9]
    lea r11, [r9+16]
%if SIMDPICK >= 2
.m: cmp r11, r10                ; SSE4.1: pmaxsd = the whole compare / blend sequence in one instruction
    jae .h
    movdqu xmm1, [r11]
    pmaxsd xmm0, xmm1
    add r11, 16
    jmp .m
.h: pshufd xmm1, xmm0, 0x4E
    pmaxsd xmm0, xmm1
    pshufd xmm1, xmm0, 0xB1
    pmaxsd xmm0, xmm1           ; all four lanes = max
%else
.m: cmp r11, r10
    jae .h
    movdqu xmm1, [r11]
    movdqa xmm2, xmm1
    pcmpgtd xmm2, xmm0
    pand xmm1, xmm2
    pandn xmm2, xmm0
    por xmm1, xmm2
    movdqa xmm0, xmm1
    add r11, 16
    jmp .m
.h: pshufd xmm1, xmm0, 0x4E
    movdqa xmm2, xmm1
    pcmpgtd xmm2, xmm0
    pand xmm1, xmm2
    pandn xmm2, xmm0
    por xmm1, xmm2
    pshufd xmm0, xmm1, 0xB1
    movdqa xmm2, xmm0
    pcmpgtd xmm2, xmm1
    pand xmm0, xmm2
    pandn xmm2, xmm1
    por xmm0, xmm2              ; all four lanes = max
%endif
    mov r11, r9
.f: movdqu xmm1, [r11]
    pcmpeqd xmm1, xmm0
    pmovmskb eax, xmm1
    test eax, eax
    jnz .got
    add r11, 16
    jmp .f
.got:
    tzcnt eax, eax              ; mask is not 0; destination = source, so no false dependency
    shr eax, 2
    sub r11, rsi
    shr r11d, 2
    lea r8d, [rax+r11]
%ifdef PICKVERIFY
    push rbx                    ; test build: the scalar loop must find the same index
    push rax
    mov eax, [r9]
    mov rbx, r9
    lea r11, [r9+4]
.vl:cmp r11, r10
    jae .vd
    cmp [r11], eax
    jle .vn
    mov eax, [r11]
    mov rbx, r11
.vn:add r11, 4
    jmp .vl
.vd:sub rbx, rsi
    shr ebx, 2
    cmp ebx, r8d
    jne .pickfail
    pop rax
    pop rbx
%endif
    mov eax, [rdi+r8*4]
    mov r10d, [rdi+rdx*4]
    mov [rdi+rdx*4], eax
    mov [rdi+r8*4], r10d
    mov r11d, [rsi+rdx*4]
    mov r10d, [rsi+r8*4]
    mov [rsi+rdx*4], r10d
    mov [rsi+r8*4], r11d
    ret
%ifdef PICKVERIFY
.pickfail:
%ifdef WIN
%error "PICKVERIFY is a Linux test build"
%endif
    mov eax, 231                ; exit_group
    mov edi, 6
    syscall
%endif

%else
; pick(rdi = moves, rsi = scores, edx = idx, ecx = n) -> eax = best remaining move (swapped into idx)   [SIMDPICK = 0: the scalar loop]
pick:
    mov r8d, edx
    mov eax, [rsi+rdx*4]
    lea r9d, [rdx+1]
.l: cmp r9d, ecx
    jge .sw
    cmp [rsi+r9*4], eax
    jle .n
    mov eax, [rsi+r9*4]
    mov r8d, r9d
.n: inc r9d
    jmp .l
.sw:
    mov eax, [rdi+r8*4]
    mov r10d, [rdi+rdx*4]
    mov [rdi+rdx*4], eax
    mov [rdi+r8*4], r10d
    mov r11d, [rsi+rdx*4]
    mov r10d, [rsi+r8*4]
    mov [rsi+rdx*4], r10d
    mov [rsi+r8*4], r11d
    ret

%endif
%if B2_TTH || B2_BEST || LMPSKIP
; b2_isq(edi = move, the board before it) -> eax = 1 when the move is quiet: a piece on from, an empty destination, no promotion and no en
; passant (castling counts as quiet, as at a cutoff).  The move must be well formed (from the move list); a TT move also needs tt_pseudo.
; Keeps edi.  clobbers eax, ecx, edx
b2_isq:
    xor eax, eax
    mov ecx, edi
    shr ecx, 7
    and ecx, 127                    ; to
    cmp byte [board+rcx], 0
    jne .r
    mov edx, edi
    and edx, 127
    movzx edx, byte [board+rdx]
    test edx, edx
    jz .r
    and edx, 7
    cmp edx, 1
    jne .q
    mov edx, ecx
    and edx, 0x70
    cmp edx, 0x70
    je .r                           ; a pawn to the last rank: a promotion
    test edx, edx
    jz .r
    mov edx, edi
    xor edx, ecx
    and edx, 7
    jnz .r                          ; a pawn that moves diagonally onto an empty square: en passant
.q: mov eax, 1
.r: ret
%endif
%if B2_TTH || B2_BEST || B2_PRM
; B2HB / B2CB: eax = the quiet history bonus / the continuation bonus of a cutoff at the depth of this node (the formulas of .cutoff)
%macro B2HB 0
    mov eax, [rbp+L_DEPTH]
    imul eax, eax
%ifdef TUNE
    TUSE 67
    imul eax, [tunetab+67*4]
%else
    imul eax, eax, HIST_BA
%endif
    TCMP eax, 68, HIST_BMAX
    jle %%b
    LOADT eax, 68, HIST_BMAX
%%b:
%endmacro
%macro B2CB 0
%if CH_BL
%ifdef TUNE
    mov eax, [rbp+L_DEPTH]
    TUSE 65
    imul eax, [tunetab+65*4]
%else
    imul eax, [rbp+L_DEPTH], CH_BA
%endif
    TCMP eax, 66, CH_BMAX
    jle %%b
    LOADT eax, 66, CH_BMAX
%%b:
%else
    B2HB
%endif
%endmacro
%endif
%if QT_HIST
; qt_mask -> rax = the squares that the side not to move attacks (pawns, knights, bishops, rooks, queens and the king; full occupancy).
; Clobbers rcx rdx rsi rdi r8 r9 r10 r11.
qt_mask:
    mov esi, [stm]
    xor esi, 8                      ; attacking colour
    mov r10, [bbc]
    or r10, [bbc+8]                 ; occupancy
    lea ecx, [rsi+1]
    mov rdx, [bbp+rcx*8]            ; pawns
    mov rax, rdx
    mov r9, rdx
    test esi, esi
    jnz .bp
    shl rax, 7                      ; white: towards file a
    shl r9, 9                       ; towards file h
    jmp .pw
.bp:shr rax, 9                      ; black: towards file a
    shr r9, 7                       ; towards file h
.pw:and rax, [k_nfh]
    and r9, [k_nfa]
    or rax, r9
    lea ecx, [rsi+2]
    mov rdx, [bbp+rcx*8]            ; knights
.kn:test rdx, rdx
    jz .kd
    xor ecx, ecx
    tzcnt rcx, rdx
    or rax, [knight_att+rcx*8]
    lea r9, [rdx-1]
    and rdx, r9
    jmp .kn
.kd:lea ecx, [rsi+6]
    mov rdx, [bbp+rcx*8]            ; king
    test rdx, rdx
    jz .nk
    xor ecx, ecx
    tzcnt rcx, rdx
    or rax, [king_att+rcx*8]
.nk:lea ecx, [rsi+5]
    mov r11, [bbp+rcx*8]            ; queens
    lea ecx, [rsi+3]
    mov rdx, [bbp+rcx*8]
    or rdx, r11                     ; bishops and queens
.bi:test rdx, rdx
    jz .bd
    xor edi, edi
    tzcnt rdi, rdx
    shl edi, 5                      ; magic record
    mov r8, r10
    and r8, [btab+rdi]
    imul r8, [btab+rdi+8]
    mov ecx, [btab+rdi+24]
    shr r8, cl
    mov r9, [btab+rdi+16]
    or rax, [r9+r8*8]
    lea r9, [rdx-1]
    and rdx, r9
    jmp .bi
.bd:lea ecx, [rsi+4]
    or r11, [bbp+rcx*8]             ; rooks and queens
.ro:test r11, r11
    jz .rd
    xor edi, edi
    tzcnt rdi, r11
    shl edi, 5
    mov r8, r10
    and r8, [rtab+rdi]
    imul r8, [rtab+rdi+8]
    mov ecx, [rtab+rdi+24]
    shr r8, cl
    mov r9, [rtab+rdi+16]
    or rax, [r9+r8*8]
    lea r9, [r11-1]
    and r11, r9
    jmp .ro
.rd:ret
; qt_cur -> rax = qt_mask of the position on the board, whose ply is [ply]; kept per ply under the position key (qtm / qtk), so a node
; builds it once.  Keeps every other register.
qt_cur:
    push rcx
    mov ecx, [ply]
    mov rax, [hashk]
    cmp rax, [qtk+rcx*8]
    jne .new
    mov rax, [qtm+rcx*8]
%ifdef QTVERIFY
    call qt_v
%endif
    pop rcx
    ret
.new:
    mov [qtk+rcx*8], rax
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    call qt_mask
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rdx
    mov ecx, [ply]                  ; (qt_mask used rcx)
    mov [qtm+rcx*8], rax
%ifdef QTVERIFY
    call qt_v
%endif
    pop rcx
    ret
%ifdef QTVERIFY
; qt_v (test build): rax = an attack set of the position on the board.  It must equal a fresh qt_mask and, in unit 0, attacked_88 on every
; square; else exit 32.  Keeps every register.
qt_v:
    push rax
    push rcx
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    push rbx
    push r12
    mov r12, rax
    call qt_mask
    cmp rax, r12
    jne .bad
%if UNIT == 0
    xor ebx, ebx
.sq:mov edi, ebx
    and edi, 0x38
    add edi, ebx                    ; 0x88 square of square ebx
    mov esi, [stm]
    xor esi, 8
    call attacked_88
    bt r12, rbx
    setc cl
    cmp al, cl
    jne .bad
    inc ebx
    cmp ebx, 64
    jb .sq
%endif
    pop r12
    pop rbx
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rdx
    pop rcx
    pop rax
    ret
.bad:
    mov eax, 231                    ; exit_group
    mov edi, 32
    syscall
; qtv_idx (test build, unit 0): eax = the histtab index QTIDX gave the move edi of side esi (0 / 8) in the position on the board.
; Checked against the mailbox (attacked by the other side) and the move code; else exit 34.  Keeps every register.
qtv_idx:
%if UNIT == 0
    push rax
    push rcx
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    push rbx
    push r12
    push r13
    mov r12d, eax
    mov r13d, esi
    mov ebx, edi
    mov eax, ebx
    and eax, 127
    mov ecx, eax
    and ecx, 7
    add eax, ecx
    shr eax, 1                      ; from 0..63
    shl eax, 6
    mov edx, ebx
    shr edx, 7
    and edx, 127
    mov ecx, edx
    and ecx, 7
    add edx, ecx
    shr edx, 1                      ; to 0..63
    add eax, edx
    mov edx, r13d
    shl edx, 11
    add eax, edx
    mov edx, r12d
    and edx, ~(3 << 12)
    cmp eax, edx
    jne .bad
    mov edi, ebx
    and edi, 127
    mov esi, r13d
    xor esi, 8
    call attacked_88
    mov edx, r12d
    shr edx, 13
    and edx, 1
    cmp eax, edx
    jne .bad
    mov edi, ebx
    shr edi, 7
    and edi, 127
    mov esi, r13d
    xor esi, 8
    call attacked_88
    mov edx, r12d
    shr edx, 12
    and edx, 1
    cmp eax, edx
    jne .bad
    pop r13
    pop r12
    pop rbx
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rdx
    pop rcx
    pop rax
    ret
.bad:
    mov eax, 231                    ; exit_group
    mov edi, 34
    syscall
%else
    ret
%endif
%endif
; hist_update(edi = move, esi = bonus)  side = stm (side that made the move); QT_HIST: the entry of the move's threat class in the
; position on the board (qt_cur).  hist_update_m: the same with the attack set in rax (EVALDIFF_HIST: the parent's).
hist_update:
    call qt_cur
%ifdef QTVERIFY
    mov r8d, 1                      ; the board holds the position of the move: check the index
    jmp hist_update_c
%endif
hist_update_m:
%ifdef QTVERIFY
    xor r8d, r8d
hist_update_c:
%endif
    mov ecx, edi
    and ecx, 127
    mov edx, edi
    shr edx, 7
    and edx, 127
    mov r9, rax
    mov eax, [stm]
    shl eax, 11
    QTIDX r9, rcx, rdx, rax, r10
%ifdef QTVERIFY
    test r8d, r8d
    jz .nv
    push rsi
    mov esi, [stm]
    call qtv_idx
    pop rsi
.nv:
%endif
    movsx edx, word [histtab+rax*2]
%else
; hist_update(edi = move, esi = bonus)  side = stm (side that made the move)
hist_update:
    mov eax, edi
    and eax, 127
    shl eax, 7
    mov ecx, edi
    shr ecx, 7
    and ecx, 127
    add eax, ecx
    mov edx, [stm]
    shl edx, 11
    add eax, edx
    movsx edx, word [histtab+rax*2]
%endif
    mov r8d, esi
    test r8d, r8d
    jns .p
    neg r8d
.p: imul r8d, edx
    sar r8d, 14
    sub esi, r8d
    add edx, esi
    cmp edx, HIST_LIM
    jle .c1
    mov edx, HIST_LIM
.c1:cmp edx, -HIST_LIM
    jge .c2
    mov edx, -HIST_LIM
.c2:mov [histtab+rax*2], dx
    ret
%if CAPHIST
; cap_index(edi = move) -> eax = index into captab, -1 when the move is no capture (quiet, push promotion, under-promotion).  The board is the
; position before the move.  CAPT_HIST: [qtcur] is the attack set of that position (the caller fetches it).  Clobbers eax ecx edx edi only.
cap_index:
    mov ecx, edi
    shr ecx, 7
    and ecx, 127                    ; to
    movzx eax, byte [board+rcx]
    and eax, 7                      ; victim type
    mov edx, edi
    and edx, 127                    ; from
    movzx edx, byte [board+rdx]     ; mover code
    test eax, eax
    jnz .vic
    mov eax, edx                    ; empty target: en passant only (a pawn changing its file)
    and eax, 7
    cmp eax, 1
    jne .no
    mov eax, edi
    xor eax, ecx
    and eax, 7
    jz .no
    mov eax, 1
.vic:
    push rdx
    and edx, 7
    cmp edx, 1                      ; a pawn reaching the last rank promotes: only the queen promotion has an entry
    jne .vq
    mov edx, ecx
    and edx, 0x70
    jz .vp
    cmp edx, 0x70
    jne .vq
.vp:mov edx, edi
    shr edx, 14
    cmp edx, 3
    je .vq
    pop rdx
.no:mov eax, -1
    ret
.vq:pop rdx
    shl edx, 10
%if CAPT_HIST
    add edx, eax
    movzx eax, byte [sq64+rcx]
    mov rdi, [qtcur]
    bt rdi, rax
    sbb eax, eax
    and eax, 8                      ; bit 3 of the 0x88 square: 1 = the destination is attacked
    lea eax, [rax+rcx]
    lea eax, [rdx+rax*8]
%ifdef CTVERIFY
%if UNIT == 0
    call ct_v
%endif
%endif
    ret
%else
    shl ecx, 3
    add eax, ecx
    add eax, edx
    ret
%endif
%ifdef CTVERIFY
%if UNIT == 0
; ct_v (test build, unit 0): eax = an index of cap_index.  Its threat bit must be the answer of the mailbox for its square, else exit 43.
; Keeps every register.
ct_v:
    push rax
    push rcx
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    mov edi, eax
    shr edi, 3
    and edi, 0x77                   ; to
    mov esi, [stm]
    xor esi, 8
    call attacked_88
    mov ecx, [rsp+64]
    shr ecx, 6
    and ecx, 1
    cmp ecx, eax
    jne .bad
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rdx
    pop rcx
    pop rax
    ret
.bad:
    mov eax, 231                    ; exit_group
    mov edi, 43
    syscall
%endif
%endif
; cap_update(edi = move, esi = bonus): the gravity update of hist_update with its own shift and bounds.  Keeps esi; clobbers eax ecx edx edi r8.
cap_update:
%if CAPT_HIST
    call qt_cur                     ; (keeps every other register)
    mov [qtcur], rax
%endif
    call cap_index
    test eax, eax
    js .r
    movsx edx, word [captab+rax*2]
    mov r8d, esi
    test r8d, r8d
    jns .p
    neg r8d
.p: imul r8d, edx
    sar r8d, CAP_SH
    mov ecx, esi
    sub ecx, r8d
    add edx, ecx
    cmp edx, CAP_LIM
    jle .c1
    mov edx, CAP_LIM
.c1:cmp edx, -CAP_LIM
    jge .c2
    mov edx, -CAP_LIM
.c2:mov [captab+rax*2], dx
.r: ret
%endif

; ============================================================
; quiescence search: qsearch(edi = alpha, esi = beta, edx = in-check hint: 0 / 1, -1 = not known) -> eax
; ============================================================
%define Q_ALPHA  0
%define Q_BETA   4
%define Q_BEST   8
%define Q_INCHK  12
%define Q_N      16
%define Q_IDX    20
%define Q_MV     24
%define Q_STAND  28
%define Q_SC     32
%define Q_OALPHA 36
%define Q_TTMV   40
%define Q_BMV    44
%define Q_TTEV   48             ; eval code of this position from the table (EVCACHE): eval + 32768, 0 = unknown
%define Q_LOSE   52             ; QSSEE: the move picked last is marked "SEE < -QS_SEEM" by score_moves (quiescence skips its see_ge)
%define Q_TTD    56             ; QS_TTSP: the data qword of the TT hit, 0 = none (bound 0)
; EVGET slot: eax = static eval of the node; with EVCACHE taken from the code in [rbp+slot] if known, else computed (and its code kept in the slot)
%macro EVGET 1
%if EVCACHE
    mov eax, [rbp+%1]
    test eax, eax
    jz %%c
    sub eax, 32768
    jmp %%h
%%c:call eval
    lea ecx, [rax+32768]
    mov [rbp+%1], ecx
%%h:
%else
    call eval
%endif
%endmacro
%if EV_CORR
; SDIVCL: eax = trunc(eax / CORR_LIMIT), signed and towards zero like idiv, for |eax| <= CORR_BMAX * CORR_LIMIT (|bonus| * |entry|).
; CORR_LIMIT a power of two (CORR_CAP 1, 2, 4 .. 64; the default 16): a shift with the rounding fix for a negative eax, clobbers ecx;
; otherwise idiv.  Keeps edx.
%assign SD_SH 0
%rep 16
%if (1 << SD_SH) == CORR_LIMIT
%exitrep
%endif
%assign SD_SH SD_SH + 1
%endrep
%macro SDIVCL 0
%if (1 << SD_SH) == CORR_LIMIT
    mov ecx, eax
    sar ecx, 31
    and ecx, CORR_LIMIT - 1         ; eax < 0: add CORR_LIMIT - 1 so that the shift truncates towards zero
    add eax, ecx
    sar eax, SD_SH
%else
    push rdx
    cdq
    mov ecx, CORR_LIMIT
    idiv ecx
    pop rdx
%endif
%endmacro
; CORRUPD ptr, rate[, 1]: the entry of the table that the routine %1 points to moves towards the error: [rsp] = (best - eval) * min(depth, 8); bonus =
; clamp(error << (5 - %2), +-CORR_BMAX), entry += bonus - entry * |bonus| / CORR_LIMIT, within +-CORR_LIMIT.  With a third argument the routine
; may return rdi = 0 (no entry): nothing is updated.  clobbers eax, ecx, edx, esi, rdi
%macro CORRUPD 2-3
    mov edx, [rsp]
%if %2 < 5
    shl edx, 5 - %2                 ; in 1/256 cp: at depth 8, 2^-rate of the error
%endif
    mov eax, CORR_BMAX
    cmp edx, eax
    cmovg edx, eax
    neg eax
    cmp edx, eax
    cmovl edx, eax                  ; bonus
    call %1
%if %0 > 2
    test rdi, rdi
    jz %%z
%endif
    movsx esi, word [rdi]
    mov eax, edx
    neg eax
    cmovs eax, edx
    imul eax, esi
    SDIVCL                          ; eax = trunc(eax / CORR_LIMIT); keeps edx
    add esi, edx
    sub esi, eax
    mov eax, CORR_LIMIT
    cmp esi, eax
    cmovg esi, eax
    neg eax
    cmp esi, eax
    cmovl esi, eax
    mov [rdi], si
%if %0 > 2
%%z:
%endif
%endmacro
%endif
; EVADJ: eax = static eval -> the eval the search uses (EV_CORR: + the correction history of EV_CORR, CORR_X and CORR_CC; EV_R50: fifty-move
; fade).  clobbers rcx, rdx, rsi
%macro EVADJ 0
%if EV_CORR
    push rdi
    call corr_ptr
%if CORR_X || CORR_CC
    movsx esi, word [rdi]           ; the entries add up (1/256 cp)
%if CORR_X & 1
    call corr_ptr_m
    movsx ecx, word [rdi]
    add esi, ecx
%endif
%if CORR_X & 2
    call corr_ptr_w
    movsx ecx, word [rdi]
    add esi, ecx
    call corr_ptr_b
    movsx ecx, word [rdi]
    add esi, ecx
%endif
%if CORR_CC & 1
    call cc_ptr2                    ; 0: a move of the pair is missing
    test rdi, rdi
    jz %%cc2
    movsx ecx, word [rdi]
    add esi, ecx
%%cc2:
%endif
%if CORR_CC & 2
    call cc_ptr4
    test rdi, rdi
    jz %%cc4
    movsx ecx, word [rdi]
    add esi, ecx
%%cc4:
%endif
    SHARE esi, 97, CORR_SC          ; scale and limit of the sum
%ifdef TUNE
    LOADT ecx, 98, CORR_TOT
    shl ecx, 8
%else
    mov ecx, CORR_TOT * 256
%endif
    cmp esi, ecx
    cmovg esi, ecx
    neg ecx
    cmp esi, ecx
    cmovl esi, ecx
    add esi, 128
    sar esi, 8                      ; rounded to cp
    add eax, esi
%else
    movsx ecx, word [rdi]
    add ecx, 128
    sar ecx, 8                      ; the entry (1/256 cp) rounded to cp
    add eax, ecx
%endif
    pop rdi
%endif
%if EV_R50
    mov esi, eax
    imul eax, [halfm]
    cdq
    LOADT ecx, 30, EV_R50C
%ifdef TUNE
    test ecx, ecx                   ; T30 0 would divide by zero
    jnz %%r50d
    mov ecx, 1
%%r50d:
%endif
    idiv ecx
    sub esi, eax
    mov eax, esi
%endif
%endmacro
%if EV_CORR
; corr_ptr -> rdi = address of the correction entry of the side to move and the pawn structure.  clobbers rcx
corr_ptr:
    mov rdi, [bbp+72]               ; black pawns, mixed first: a plain rotation let a white and a black pawn four ranks apart cancel
    mov rcx, 0xC2B2AE3D27D4EB4F
    imul rdi, rcx
    xor rdi, [bbp+8]                ; white pawns
    mov rcx, 0x9E3779B97F4A7C15
    imul rdi, rcx
    shr rdi, 64-CORR_BITS
    mov ecx, [stm]
    shl ecx, CORR_BITS-3            ; 0 / 8 -> 0 / 2^CORR_BITS
    add edi, ecx
    lea rdi, [corrtab+rdi*2]
    ret
%if CORR_X
; corr_ptr_m / _w / _b -> rdi = the entry of the side to move in the table of the minor pieces (knights and bishops of both sides) / of the pieces of White
; / of Black other than pawns (knights, bishops, rooks, queens, king).  A polynomial hash of the bitboards (bbp: code * 8).  clobbers rcx
%macro CORRHASH 1                   ; rdi = the hash of the boards in the list, shifted to CORR_BITS bits, plus the side to move; %1 = table number
    mov rcx, 0x9E3779B97F4A7C15
    imul rdi, rcx
    shr rdi, 64-CORR_BITS
    mov ecx, [stm]
    shl ecx, CORR_BITS-3            ; 0 / 8 -> 0 / 2^CORR_BITS
    add edi, ecx
    lea rdi, [corrtab+(%1)*(4 << CORR_BITS)+rdi*2]
%endmacro
%if CORR_X & 1
corr_ptr_m:
    mov rdi, [bbp+16]               ; white knights
    mov rcx, 0xC2B2AE3D27D4EB4F
    imul rdi, rcx
    add rdi, [bbp+24]               ; white bishops
    imul rdi, rcx
    add rdi, [bbp+80]               ; black knights
    imul rdi, rcx
    add rdi, [bbp+88]               ; black bishops
    imul rdi, rcx
    CORRHASH 1
    ret
%endif
%if CORR_X & 2
corr_ptr_w:
    mov rdi, [bbp+16]               ; N B R Q K of White
    mov rcx, 0xC2B2AE3D27D4EB4F
    imul rdi, rcx
    add rdi, [bbp+24]
    imul rdi, rcx
    add rdi, [bbp+32]
    imul rdi, rcx
    add rdi, [bbp+40]
    imul rdi, rcx
    add rdi, [bbp+48]
    imul rdi, rcx
    CORRHASH 2
    ret
corr_ptr_b:
    mov rdi, [bbp+80]               ; N B R Q K of Black
    mov rcx, 0xC2B2AE3D27D4EB4F
    imul rdi, rcx
    add rdi, [bbp+88]
    imul rdi, rcx
    add rdi, [bbp+96]
    imul rdi, rcx
    add rdi, [bbp+104]
    imul rdi, rcx
    add rdi, [bbp+112]
    imul rdi, rcx
    CORRHASH 3
    ret
%endif
%endif
%if CORR_CC
; CCREL reg: reg -= the start of the table that the rows of chp point into (a CH_SHARED helper: the main thread's chtab)
%macro CCREL 1
%if HELPER && CH_SHARED
    sub %1, [chbase]
%else
    sub %1, chtab
%endif
%endmacro
; CCPTR ofs, k: rdi = the entry of cctab for the pair (the move whose row is [chp + ply * 8 + ofs], the last move, row chp[ply + 1]); 0 when
; either row is chdummy.  The column is the index of the last move's row: (row - start) / 1536 = ((row - start) >> 9) / 3, and
; (3c * 43691) >> 16 = 2c (the byte offset of column c) for every c < 65536.  k: the pair for CCVERIFY.  clobbers rcx
%macro CCPTR 2
    mov ecx, [ply]
    mov rdi, [chp+rcx*8+8]          ; the row of the last move
    cmp rdi, chdummy
    je %%z
    mov rcx, [chp+rcx*8+(%1)]       ; the row of the earlier move
    cmp rcx, chdummy
    je %%z
    CCREL rdi
    shr edi, 9
    imul edi, edi, 43691
    shr edi, 16                     ; 2 * column
    CCREL rcx                       ; row * 1536
    lea rdi, [rcx+rdi+cctab]
%ifdef CCVERIFY
    jmp %%v
%else
    ret
%endif
%%z:xor edi, edi
%ifdef CCVERIFY
%%v:push rsi
    mov esi, %2
    call cc_v
    pop rsi
%endif
    ret
%endmacro
%if CORR_CC & 1
cc_ptr2:                            ; the pair (move of ply - 2, move of ply - 1)
    CCPTR 0, 2
%endif
%if CORR_CC & 2
cc_ptr4:                            ; the pair (move of ply - 4, move of ply - 1): chp[ply - 2], at ply 1 chpm
    CCPTR -16, 4
%endif
; cc_pf(rax = the row just stored in chp[ply + 2], ecx = ply): prefetch the entries that the child's EVADJ will read (the table is 1.2 MB,
; most reads would miss the cache).  A hint only: the search is the same without it.  Keeps rax; clobbers rcx, rdx
cc_pf:
    mov rdx, rax
    CCREL rdx
    shr edx, 9
    imul edx, edx, 43691
    shr edx, 16                     ; 2 * column: this move is the child's last move
%if CORR_CC & 1
    mov rcx, [chp+rcx*8+8]          ; the child's move of ply - 2 = this node's last move
    cmp rcx, chdummy
    je .p4
    CCREL rcx
    prefetcht0 [cctab+rcx+rdx]
.p4:
%endif
%if CORR_CC & 2
    mov ecx, [ply]
    mov rcx, [chp+rcx*8-8]          ; the child's move of ply - 4: chp[ply - 1] (chpm at ply 0)
    cmp rcx, chdummy
    je .r
    CCREL rcx
    prefetcht0 [cctab+rcx+rdx]
.r:
%endif
    ret
%ifdef CCVERIFY
; cc_v (test build): rdi = what CCPTR found for the pair of plies esi (2 or 4) and 1.  Rebuilt from ustack, independently of chp: 0 when the
; node is less than esi plies from the root or either move is a null move (move 0, CYCLE); else cctab + index(move of ply - esi) * 1536 +
; index(last move) * 2, index = piece index * 64 + to (0 .. 63), the mover from ustack +28, to from the move at +16.  A difference: exit 36.
; Keeps every register.
cc_v:
    push rax
    push rcx
    push rdx
    push r8
    push r9
    xor r9d, r9d                    ; the expected entry
    cmp [ply], esi
    jl .cmp
    mov eax, [gply]
    lea ecx, [rax-1]
    shl ecx, 5                      ; the ustack offset of the last move
    sub eax, esi
    shl eax, 5                      ; ... of the move esi plies back
    movzx edx, word [ustack+rcx+16]
    test edx, edx
    jz .cmp                         ; a null move
    movzx r8d, word [ustack+rax+16]
    test r8d, r8d
    jz .cmp
    shr edx, 7
    and edx, 127
    mov r9d, edx
    and r9d, 7
    add edx, r9d
    shr edx, 1                      ; to of the last move, 0 .. 63
    movzx r9d, byte [ustack+rcx+28]
    movzx r9d, word [ch_pofs+r9*2]
    add edx, r9d                    ; its index
    shr r8d, 7
    and r8d, 127
    mov r9d, r8d
    and r9d, 7
    add r8d, r9d
    shr r8d, 1
    movzx r9d, byte [ustack+rax+28]
    movzx r9d, word [ch_pofs+r9*2]
    add r8d, r9d                    ; the index of the earlier move
    imul r8d, r8d, 1536
    lea r9, [cctab+r8+rdx*2]
.cmp:
    cmp r9, rdi
    jne .bad
    pop r9
    pop r8
    pop rdx
    pop rcx
    pop rax
    ret
.bad:
    mov eax, 231                    ; exit_group
    mov edi, 36
    syscall
%endif
%endif
%endif
%define Q_MOVES  64
%define Q_SCORES 1088
%define QFRAME   2144
%if QS_MCP
; MCPV code: MCPVERIFY (test build) checks the decision of QS_MCP (0 not searched, 1 promotion, 2 recapture, 3 check) with mcp_v; keeps edx
%macro MCPV 1
%ifdef MCPVERIFY
    push rdx
    mov edi, %1
    mov esi, [rbp+Q_MV]
    call mcp_v
    pop rdx
    test eax, eax
    jnz .mcpfail
%endif
%endmacro
%endif
%if QS_EVQ
; EVQUIET label: eax = a move (16 bits) of the position, in check; jumps to the label when the move is quiet (no capture, en passant or
; queen promotion; an under-promotion that captures nothing is quiet), else falls through.  clobbers ecx, edx, r8d
%macro EVQUIET 1
    mov ecx, eax
    shr ecx, 7
    and ecx, 127                    ; to
    cmp byte [board+rcx], 0
    jne %%n                         ; a capture
    mov edx, eax
    and edx, 127                    ; from
    movzx r8d, byte [board+rdx]
    and r8d, 7
    cmp r8d, 1
    jne %1                          ; a piece other than a pawn onto an empty square
    xor edx, ecx
    test edx, 7
    jnz %%n                         ; a pawn that changes file onto an empty square: en passant
    cmp ecx, 0x70
    jae %%p                         ; to the eighth rank
    test ecx, 0x70
    jnz %1                          ; a push that does not reach the first or the eighth rank
%%p:cmp eax, 3 << 14
    jb %1                           ; an under-promotion (the move holds nothing above bit 15)
%%n:
%endmacro
%endif

qsearch:
    push rbp
    push rbx
    push r12
    push r13
    push r14
    push r15
    sub rsp, QFRAME
    mov rbp, rsp
    mov [rbp+Q_ALPHA], edi
    mov [rbp+Q_BETA], esi
    mov [rbp+Q_OALPHA], edi
%if INCHKHINT
    mov [rbp+Q_INCHK], edx          ; in-check hint (-1 = not known)
%else
    mov dword [rbp+Q_INCHK], -1
%endif
    mov dword [rbp+Q_TTMV], 0
    mov dword [rbp+Q_TTEV], 0
    mov dword [rbp+Q_BMV], 0
%if QS_TTSP
    mov qword [rbp+Q_TTD], 0
%endif
    inc qword [nodes]
    mov eax, [ply]                  ; seldepth: deepest ply reached
    cmp eax, [seldep]
    jle .qsd
    mov [seldep], eax
.qsd:
    mov rax, [nodes]
    test eax, 2047
    jnz .nt
    call check_time
.nt:STOPTEST
    jne .ret0
    cmp dword [halfm], 100          ; 50-move rule (after a quiet evasion): a draw unless the side to move is checkmated, as in search
    jl .nr50
%if R50MATE
    call in_check
    test eax, eax
    jz .ret0
    call has_legal
    test eax, eax
    jnz .ret0
    mov eax, -MATE
    add eax, [ply]
    jmp .retv
%else
    jmp .ret0
%endif
.nr50:
    cmp dword [ply], MAXPLY-2
    jge .retstatic
    ; ---- transposition table probe (cutoffs only in null-window nodes)
    mov rax, [hashk]
    call tt_probe
    test eax, eax
    jz .nottq
    movzx ecx, dx                   ; rdx = copy of the data qword: move = bits 0-15
    mov [rbp+Q_TTMV], ecx
%if QS_TTSP
    mov [rbp+Q_TTD], rdx            ; for the stand pat from the table (also at a node with a wide window)
%endif
%if EVCACHE
    mov eax, edx                    ; eval code = bits 16-31
    shr eax, 16
    mov [rbp+Q_TTEV], eax
%endif
    mov eax, [rbp+Q_BETA]
    sub eax, [rbp+Q_ALPHA]
    cmp eax, 1
    jg .nottq
%if TT_R50
    mov rax, rdx                    ; TT_R50 (p1_data.asm): a decided score too far away for the fifty-move counter is not used
    shr rax, 32
    movsx eax, ax
    mov ecx, eax
    neg ecx
    cmovs ecx, eax                  ; ecx = |score| (relative to the node)
    cmp ecx, DECB_P                 ; DECB
    jle .qr50
    mov r8d, [halfm]
%if SYZYGY
    cmp ecx, MATEB                  ; MATEB:mate (else a tablebase score)
    jg .qr50m
    add r8d, TBW - 100              ; halfm + (TBW - |score|) > 100: the tablebase position is out of reach
    jmp .qr50c
.qr50m:
%endif
    add r8d, MATE - TT_R50M         ; halfm + (MATE - |score|) > TT_R50M: the mate is out of reach
.qr50c:
    cmp r8d, ecx
%ifdef TTR50VERIFY
    jle .qr50
    mov edi, 1                      ; (test build) not used: checked by ttr50_v
    mov esi, eax
    call ttr50_v
    jmp .nottq
.qr50:
    xor edi, edi                    ; (test build) used
    mov esi, eax
    call ttr50_v
%else
    jg .nottq
.qr50:
%endif
%endif
    mov rax, rdx                    ; score = bits 32-47 (i16)
    shr rax, 32
    movsx eax, ax
    cmp eax, DECB_P                 ; DECB: a decided score is stored relative to the node
    jle .qm1
    sub eax, [ply]
    jmp .qm2
.qm1:cmp eax, DECB_N
    jge .qm2
    add eax, [ply]
.qm2:mov rcx, rdx                    ; flag = bits 56-63, bound = its low 2 bits
    shr rcx, 56
    and ecx, 3
    cmp ecx, 3
    je .retv
    cmp ecx, 1
    jne .qup
    cmp eax, [rbp+Q_BETA]
    jge .retv
    jmp .nottq
.qup:
    cmp eax, [rbp+Q_ALPHA]
    jle .retv
.nottq:
    mov eax, [rbp+Q_INCHK]
    test eax, eax
    jns .qichave
    call in_check
    mov [rbp+Q_INCHK], eax
    jmp .qicdone
.qichave:
%ifdef INCHKVERIFY
    call in_check
    cmp eax, [rbp+Q_INCHK]
    jne .qicfail
%endif
    mov eax, [rbp+Q_INCHK]
.qicdone:
    test eax, eax
    jnz .evasion
    EVGET Q_TTEV
    EVADJ
    mov [rbp+Q_STAND], eax
%if QS_TTSP
    mov rdx, [rbp+Q_TTD]            ; stand pat from the table when its bound allows it (Q_STAND keeps the eval for delta pruning)
    mov rcx, rdx
    shr rcx, 32
    movsx ecx, cx                   ; TT score = bits 32-47
    cmp ecx, DECB_P                 ; DECB: a decided score is no stand-pat value
    jg .sp0
    cmp ecx, DECB_N
    jl .sp0
    shr rdx, 56
    and edx, 3                      ; bound: 1 lower, 2 upper, 3 exact, 0 no entry
    cmp ecx, eax
    je .sp0
    jl .spu
    test edx, 1
    jz .sp0
    mov eax, ecx                    ; a lower bound above the eval
    jmp .sp0
.spu:
    test edx, 2
    jz .sp0
    mov eax, ecx                    ; an upper bound below the eval
.sp0:
%endif
    mov [rbp+Q_BEST], eax
    cmp eax, [rbp+Q_BETA]
    jge .done
    cmp eax, [rbp+Q_ALPHA]
    jle .g
    mov [rbp+Q_ALPHA], eax
.g: lea rdi, [rbp+Q_MOVES]
    mov esi, 1
    call gen
    jmp .gd
.evasion:
    mov eax, -MATE
    add eax, [ply]
    mov [rbp+Q_BEST], eax
    lea rdi, [rbp+Q_MOVES]
    xor esi, esi
    call gen
.gd:lea rcx, [rbp+Q_MOVES]
    sub rax, rcx
    shr eax, 2
    mov [rbp+Q_N], eax
    lea rdi, [rbp+Q_MOVES]
    lea rsi, [rbp+Q_SCORES]
    mov edx, [rbp+Q_N]
    mov ecx, [rbp+Q_TTMV]
%if QSSEE_ON
    mov dword [smq], 1
    call score_moves
    mov dword [smq], 0
%else
    call score_moves
%endif
    mov dword [rbp+Q_IDX], 0
.loop:
    mov edx, [rbp+Q_IDX]
    cmp edx, [rbp+Q_N]
    jge .done
    lea rdi, [rbp+Q_MOVES]
    lea rsi, [rbp+Q_SCORES]
    mov ecx, [rbp+Q_N]
    call pick
%if QSSEE_ON
    mov edx, eax
    shr edx, 16                     ; the mark of score_moves (bit 16; the list holds nothing else above bit 15)
    mov [rbp+Q_LOSE], edx
    movzx eax, ax
%endif
    mov [rbp+Q_MV], eax
    inc dword [rbp+Q_IDX]
    cmp dword [rbp+Q_INCHK], 0
%if QS_EVSEE || QS_EVQ
    je .nevp
%ifdef EVQVERIFY
    mov eax, [rbp+Q_MV]             ; test build: the answer of EVQUIET for every evasion, checked by evq_v
    mov esi, 1
    EVQUIET .evqv
    xor esi, esi
.evqv:
    mov edi, [rbp+Q_MV]
    call evq_v
    test eax, eax
    jnz .evqfail
%endif
%if SYZYGY
    DECB_CMPM [rbp+Q_BEST], tb_decbn ; every evasion so far loses a decided result: no pruning
%else
    cmp dword [rbp+Q_BEST], -MATEB  ; DECB (SYZYGY 0)
%endif
    jle .make
%if QS_EVQ
    mov eax, [rbp+Q_MV]
    EVQUIET .loop                   ; a quiet evasion is not searched
%endif
%if QS_EVSEE
    mov edi, [rbp+Q_MV]
%ifdef TUNE
    TUSE 90
    mov esi, [tunetab+90*4]
    neg esi
%else
    mov esi, -QS_SEEM               ; the SEE limit of quiescence
%endif
    call see_ge
    test eax, eax
    jz .loop
%endif
    jmp .make
.nevp:
%else
    jne .make
%endif
    ; delta pruning
    mov eax, [rbp+Q_MV]
    mov ecx, eax
    shr ecx, 7
    and ecx, 127
    movzx edx, byte [board+rcx]
    mov edx, [pvalue+rdx*4]
    test edx, edx
    jnz .dp0
    mov edx, 100
.dp0:
    and eax, 127
    movzx eax, byte [board+rax]
    and eax, 7
    cmp eax, 1
    jne .dp2
    mov eax, ecx
    and eax, 0xF0
    cmp eax, 0x70
    je .dpr
    test eax, eax
    jnz .dp2
.dpr:
    add edx, 800
.dp2:
%ifdef TUNE
    TUSE 58
    add edx, [tunetab+58*4]         ; delta margin (T58)
%else
    add edx, DELTA_M
%endif
    add edx, [rbp+Q_STAND]
    cmp edx, [rbp+Q_ALPHA]
    jle .loop
%if SEE_QS
%if QSSEE_ON
    cmp dword [rbp+Q_LOSE], 0
%ifdef QSSEEVERIFY
    je .qsee                    ; test build: ask see_ge anyway; a marked move must get "no", else exit code 14
    mov edi, [rbp+Q_MV]
%if QS_SEEM
%ifdef TUNE
    TUSE 90
    mov esi, [tunetab+90*4]     ; T90
    neg esi
%else
    mov esi, -QS_SEEM           ; the SEE limit of quiescence
%endif
%else
    xor esi, esi
%endif
    call see_ge
    test eax, eax
    jnz .qsvf
    jmp .loop
.qsee:
%else
    jne .loop                   ; score_moves found SEE < t <= -QS_SEEM: the answer of see_ge below would be "no"
%endif
%endif
    mov edi, [rbp+Q_MV]         ; static exchange: a capture that loses more than QS_SEEM is not searched
%if QS_SEEM
%ifdef TUNE
    TUSE 90
    mov esi, [tunetab+90*4]     ; T90
    neg esi
%else
    mov esi, -QS_SEEM           ; the SEE limit of quiescence
%endif
%else
    xor esi, esi
%endif
    call see_ge
    test eax, eax
    jz .loop
%endif
.make:
%if CONTHIST
    mov edi, [rbp+Q_MV]             ; chp[ply + 2] = row of this move (a check evasion below orders quiet moves with it)
    call ch_row
    mov ecx, [ply]
    mov [chp+rcx*8+16], rax
%if CORR_CC
    call cc_pf
%endif
%endif
%if EVPRE
    cmp dword [rbp+Q_INCHK], 0
    je .evq0
    mov edi, [rbp+Q_MV]
    call ev_ok                      ; evasion: dropped without make and unmake when it leaves the own king attacked
%ifdef EVPREVERIFY
    push rax
%else
    test eax, eax
    jz .loop
%endif
.evq0:
%endif
    mov edi, [rbp+Q_MV]
    call domove
%if EVPRE
%ifdef EVPREVERIFY
    cmp dword [rbp+Q_INCHK], 0
    je .evqv0
    pop rcx
    cmp ecx, 2
    je .evqv0
    xor edx, edx
    test eax, eax
    setnz dl
    cmp ecx, edx
    jne .evqfail
.evqv0:
%endif
%endif
    test eax, eax
    jz .ill
%if QS_MCP
    mov edx, -1                     ; in-check hint of the child: not known
    cmp dword [rbp+Q_INCHK], 0
    jne .mck
    cmp dword [rbp+Q_IDX], QS_MCN
    jle .mck
    mov ecx, [gply]
    shl ecx, 5
    lea r8, [ustack+rcx-32]         ; the entry of this move (the make has advanced gply)
    movzx eax, word [r8+16]
    shr eax, 7
    and eax, 127                    ; to
    movzx ecx, byte [r8+28]
    and ecx, 7
    cmp ecx, 1
    jne .mc1
    test eax, 0x70
    jz .mcp1                        ; a pawn onto the first or the eighth rank: a promotion
    cmp eax, 0x70
    jae .mcp1
.mc1:movzx ecx, word [r8-32+16]     ; the move before it (0: a null move)
    test ecx, ecx
    jz .mc2
    shr ecx, 7
    and ecx, 127
    cmp ecx, eax
    je .mcp2                        ; a recapture
.mc2:call in_check
    mov edx, eax                    ; the in-check hint of the child
    test eax, eax
    jnz .mcp3                       ; the move gives check
    MCPV 0
    call undomove                   ; a late move that gives no check: not searched
    jmp .loop
.mcp1:
    MCPV 1
    jmp .mck
.mcp2:
    MCPV 2
    jmp .mck
.mcp3:
    MCPV 3
.mck:
%endif
    inc dword [ply]
    mov edi, [rbp+Q_BETA]
    neg edi
    mov esi, [rbp+Q_ALPHA]
    neg esi
%if QS_MCP == 0
    mov edx, -1
%endif
    call qsearch
    dec dword [ply]
    neg eax
    mov [rbp+Q_SC], eax
    call undomove
    STOPTEST
    jne .ret0
    mov eax, [rbp+Q_SC]
    cmp eax, [rbp+Q_BEST]
    jle .loop
    mov [rbp+Q_BEST], eax
    cmp eax, [rbp+Q_ALPHA]
    jle .loop
    mov ecx, [rbp+Q_MV]
    mov [rbp+Q_BMV], ecx
    mov [rbp+Q_ALPHA], eax
    cmp eax, [rbp+Q_BETA]
%ifdef ORDSTAT
    jl .ordqnc
    ORDQ
    jmp .done
.ordqnc:
%else
    jge .done
%endif
    jmp .loop
.ill:
    call undomove
    jmp .loop
%ifdef EVPREVERIFY
.evqfail:
%ifdef WIN
%error "EVPREVERIFY is a Linux test build"
%endif
    mov eax, 231                    ; exit_group
    mov edi, 25
    syscall
%endif
%ifdef INCHKVERIFY
.qicfail:
    mov eax, 231
    mov edi, 5
    syscall
%endif
%ifdef MCPVERIFY
.mcpfail:
%ifdef WIN
%error "MCPVERIFY is a Linux test build"
%endif
    mov eax, 231                    ; exit_group
    mov edi, 31                     ; a decision of QS_MCP that the check of mcp_v does not confirm
    syscall
%endif
%ifdef EVQVERIFY
.evqfail:
%ifdef WIN
%error "EVQVERIFY is a Linux test build"
%endif
    mov eax, 231                    ; exit_group
    mov edi, 30                     ; EVQUIET and the generator disagree on an evasion
    syscall
%endif
%ifdef QSSEEVERIFY
.qsvf:
%ifdef WIN
%error "QSSEEVERIFY is a Linux test build"
%endif
    mov eax, 231                    ; exit_group
    mov edi, 14                     ; a move marked "SEE < -QS_SEEM" that see_ge accepts
    syscall
%endif
.done:
    mov eax, [rbp+Q_BEST]
    mov ecx, 1
    cmp eax, [rbp+Q_BETA]
    jge .qfl
    mov ecx, 3
    cmp eax, [rbp+Q_OALPHA]
    jg .qfl
    mov ecx, 2
.qfl:mov edx, eax
    cmp edx, DECB_P                 ; DECB
    jle .qs1
    add edx, [ply]
    jmp .qs2
.qs1:cmp edx, DECB_N
    jge .qs2
    sub edx, [ply]
.qs2:mov rax, [hashk]
    mov edi, [rbp+Q_BMV]
%if EVCACHE
    mov esi, [rbp+Q_TTEV]
    shl esi, 16
    or edi, esi
%endif
    xor esi, esi
    call tt_store
    mov eax, [rbp+Q_BEST]
    jmp .retv
.retstatic:
    call eval
    EVADJ
    jmp .retv
.ret0:
    xor eax, eax
.retv:
    add rsp, QFRAME
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbx
    pop rbp
    ret
%ifdef MCPVERIFY
; mcp_v (test build, QS_MCP): after the make of the move esi, edi = the decision of QS_MCP (0 .. 3, see MCPV).  The expected decision from other
; data: a promotion when the move code holds the queen or the piece on the destination is not the one that moved, a recapture when the
; destination of the move code is that of the move before it (none after a null move), a check when the mailbox finds the king of the side to move attacked; the
; first of these that holds, else 0.  eax = 0 when they agree, 1 when not.  Keeps rbx, rbp, r12 .. r15.
mcp_v:
    push rbx
    push r12
    push r13
    push r14                        ; (keeps the stack aligned for the call below: MCPV pushed rdx)
    mov ebx, esi                    ; the move
    mov r12d, edi                   ; the decision
    mov r13d, 1
    mov ecx, ebx
    shr ecx, 7
    and ecx, 127                    ; to
    cmp ebx, 3 << 14
    jae .c
    mov eax, [gply]
    shl eax, 5
    movzx edx, byte [board+rcx]
    xor dl, [ustack+rax-32+28]
    test edx, 7
    jnz .c                          ; another piece on the destination than the one that moved
    inc r13d
%if CONTHIST
    mov edx, [ply]
    cmp qword [chp+rdx*8+8], chdummy ; the row of the move before it: a null move has none, whatever its undo record holds
    je .k
%endif
    movzx edx, word [ustack+rax-64+16]
    test edx, edx
    jz .k
    shr edx, 7
    and edx, 127
    cmp edx, ecx
    je .c
.k: inc r13d
    mov esi, [stm]
    mov eax, esi
    shr eax, 3
    mov edi, [ksq+rax*4]
    xor esi, 8
%if BB
    call attacked_88
%else
    call attacked
%endif
    test eax, eax
    jnz .c
    xor r13d, r13d
.c: xor eax, eax
    cmp r13d, r12d
    je .r
    mov eax, 1
.r: pop r14
    pop r13
    pop r12
    pop rbx
    ret
%endif
%ifdef EVQVERIFY
; evq_v (test build, QS_EVQ): edi = a move of the position in check, esi = 1 when EVQUIET calls it quiet.  Quiet must mean "not in the list
; of gen mode 1 (captures, en passant, queen promotions)"; a capture outside that list must be an under-promotion, which EVQUIET does not
; call quiet.  eax = 0 when they agree, 1 when not (qsearch then exits with code 30, tests/t_evq.py).  Keeps rbx, rbp, r12 .. r15.
evq_v:
    push rbx
    push r12
    push r13
    mov ebx, edi
    mov r12d, esi
    lea rdi, [evqbuf]
    mov esi, 1
    call gen
    lea rcx, [evqbuf]
    xor r13d, r13d
.l: cmp rcx, rax
    jae .e
    cmp [rcx], ebx
    je .f
    add rcx, 4
    jmp .l
.f: mov r13d, 1                     ; listed
.e: mov ecx, ebx
    shr ecx, 7
    and ecx, 127                    ; to
    cmp byte [board+rcx], 0
    je .c
    test r13d, r13d
    jnz .c
    mov edx, ebx                    ; a capture outside the list: an under-promotion
    and edx, 127
    movzx edx, byte [board+rdx]
    and edx, 7
    cmp edx, 1
    jne .x
    cmp ebx, 3 << 14
    jae .x
    test ecx, 0x70
    jz .u
    cmp ecx, 0x70
    jb .x
.u: mov r13d, 1
.c: xor r13d, 1                     ; 1 = quiet
    xor eax, eax
    cmp r13d, r12d
    je .r
.x: mov eax, 1
.r: pop r13
    pop r12
    pop rbx
    ret
%endif

; ============================================================
; main search: search(edi = depth, esi = alpha, edx = beta, ecx = allow-null, r8d = in-check hint, r9d = cutNode) -> eax
; in-check hint: 0 / 1, -1 = not known, 2 = in check without the extra ply (CHKX).  A depth <= 0 (after that ply) is qsearch.
; ============================================================
%define L_DEPTH  0
%define L_ALPHA  4
%define L_BETA   8
%define L_OALPHA 12
%define L_BEST   16
%define L_BESTMV 20
%define L_TTMV   24
%define L_MCNT   28
%define L_INCHK  32
%define L_SEVAL  36
%define L_PV     40
%define L_IDX    44
%define L_N      48
%define L_MV     52
%define L_NULLOK 56
%define L_NQ     60
%define L_ROOT   64
%define L_GIVES  68
%define L_NEWD   72
%define L_R      76
%define L_ISQ    80
%define L_SC     84
%define L_BONUS  88
%define L_TMP    92
%define L_IMPR   96
%define L_SEEB   100
%define L_PPR    104               ; PPVERIFY only: pp_ok's answer for the current move
%define L_PPL    108               ; PPVERIFY only: domove's answer
%define L_CUT    112               ; cutNode flag of this node (0 / 1; PV nodes and the root: 0)
%define L_TTB    116               ; bound of the TT hit of this node (0 = no hit, 1 lower, 2 upper, 3 exact), only when a switch needs it
%define L_TTSC   120               ; ... its score (mate-adjusted to this ply)
%define L_TTDP   124               ; ... its depth
%define L_TTCAP  128               ; the TT move is a capture or a queen promotion
%define L_ORDQ   132               ; ORDSTAT only: quiet moves picked at this node
%define L_NB     136               ; qword: [nodes] before the child search of a root move (TM_EFFORT)
%define L_TMP2   144               ; CONTHIST with CH_BL: the continuation bonus of a cutoff
%define L_EXCL   148               ; SING: the move this search excludes (0 = a normal search)
%define L_TTEV   152               ; eval code of this position from the table (EVCACHE), see Q_TTEV
%define L_SEXT   156               ; SING 2: added to the depth of the first move: 1 singular, 2 clearly singular (SE_DBL), -1 negative extension (NEG_EXT)
%define NOEVAL   0x40000000
%define L_MOVES  160
%define L_SCORES 1184
%define L_QUIETS 2208
%assign SF_TOP 2480                ; (%assign, not %define: each offset is fixed where it is defined)
%ifdef PCVERIFY
%assign L_PCW    SF_TOP            ; PCVERIFY only: ProbCut would have cut this node
%assign SF_TOP SF_TOP+16
%endif
%if TTFIRST
%assign L_LAZY   SF_TOP            ; TTFIRST: 1 while the list holds only the TT move (the other moves are generated when it does not cut)
%assign L_BAKN   SF_TOP+4          ; TTFEAGER: number of moves of the list kept aside
%assign SF_TOP SF_TOP+16
%ifdef TTFEAGER
%assign L_BAKM   SF_TOP            ; TTFEAGER (test build): the generated list and its scores, kept aside during the TT move
%assign L_BAKS   SF_TOP+1024
%assign SF_TOP SF_TOP+2048
%endif
%endif
%if STAGED
%assign L_STG    SF_TOP            ; STAGED: 0 = no stages at this node; 2 / 3 / 4 = the stage the list holds
%assign L_TTDONE SF_TOP+4          ; STAGED: 1 = the TT move was searched in stage 1
%assign L_NPK    SF_TOP+8          ; STAGED: moves picked in stages 1 .. 3 (in L_PK, in the order of the picks)
%assign L_K1     SF_TOP+12         ; STAGED: killer 1 / 2 of this ply at the start of the node (see stage 3)
%assign L_K2     SF_TOP+16
%assign L_PK     SF_TOP+32         ; STAGED: ... the moves (1 + STG_MAXG + 2)
%assign SF_TOP SF_TOP+32+((4*(STG_MAXG+3)+15)/16)*16
%ifdef ORDSTAT
%assign L_OPOS   SF_TOP            ; ORDSTAT with STAGED: moves picked at the node (L_IDX restarts with each stage)
%assign L_OGC    SF_TOP+4          ; ORDSTAT with STAGED: good captures among them
%assign SF_TOP SF_TOP+16
%endif
%ifdef STAGEVERIFY
%assign L_NLOG   SF_TOP            ; STAGEVERIFY: moves picked at this node
%assign L_LOG    SF_TOP+16         ; STAGEVERIFY: ... the moves
%assign SF_TOP SF_TOP+16+4*STG_LOGN
%endif
%endif
%ifdef MCNTVERIFY
%assign L_MVU    SF_TOP            ; MCNTVERIFY: moves of this node skipped without counting: illegal ...
%assign L_MVL    SF_TOP+4          ; MCNTVERIFY: ... legal (the excluded move, a hopeless capture)
%assign L_MVN    SF_TOP+8          ; MCNTVERIFY: (scratch) the moves of the list, and its legal ones
%assign L_MVG    SF_TOP+12
%assign SF_TOP SF_TOP+16
%endif
%if LMPSKIP
%assign L_LMPS   SF_TOP            ; LMPSKIP: 1 once the rest of the full list has been gone through at this node
%assign L_LVT    SF_TOP+4          ; LMPSKIPVERIFY: index of the first move of that rest (0: not yet)
%assign SF_TOP SF_TOP+16
%ifdef LMPSKIPVERIFY
%assign L_LVP    SF_TOP            ; LMPSKIPVERIFY: predicted, legal without check: count, xor, sum; illegal: count, xor, sum
%assign L_LVA    SF_TOP+32         ; LMPSKIPVERIFY: the same for the moves the pruning dropped one by one
%assign SF_TOP SF_TOP+64
%endif
%endif
%if CAPHIST
%assign L_NCAP   SF_TOP            ; CAPHIST: captures searched so far at this node (at most 16)
%assign L_CAPH   SF_TOP+4          ; CAPHIST: captab of the current move, read before it is made (CAP_LMR; no entry: 0x7FFFFFFF)
%assign L_CAPS   SF_TOP+16         ; CAPHIST: ... the moves
%assign SF_TOP SF_TOP+80
%endif
%if SYZYGY
%assign L_TBV    SF_TOP            ; SYZYGY: the score the tablebase probe gives this PV node when it is a win below beta (else -INF):
                                   ; the node's best score starts there
%assign L_MAXV   SF_TOP+4          ; SYZYGY: the score the probe gives this PV node when it is a loss above alpha (else INF): the
                                   ; node returns no more
%assign SF_TOP SF_TOP+16
%endif
%assign SFRAME   SF_TOP
; scratch in the thread-local array sevals (indices MAXPLY .. MAXPLY+15, MAXPLY+16 with SEEKM; never used as a ply index)
%define S_BASE   sevals+MAXPLY*4
%define S_NMPMIN S_BASE+0           ; dd  NMP verification: no null move below this ply while a verification search runs (0 = off)
%define S_STAB   S_BASE+4           ; dd  iterations the best root move has been the same
%define S_ROOTEFF S_BASE+8          ; dq  nodes of the child search of the best root move of this iteration
%define S_ITSTART S_BASE+16         ; dq  [nodes] at the start of this iteration
%define S_TOTBMC S_BASE+24          ; dd  decaying best-move-change count (x16)
%define S_PREVIT S_BASE+28          ; dd  score of the previous iteration
%define S_ITBEST0 S_BASE+32         ; dd  best root move at the start of this iteration
%define S_PS     S_BASE+36          ; dd  score of the previous SEARCH of the game (copy of tm_prev at the start of think)
%define S_PSOK   S_BASE+40          ; dd
%define S_TMF    S_BASE+44          ; dd  time factor F of the iteration just completed (survives gettime_ms)
%define S_SAC    S_BASE+52          ; dd  TM_INCD: search-again counter (iterations started while the next one was not to go deeper)
%define S_INCD   S_BASE+56          ; dd  TM_INCD: 1 = the next iteration searches one ply deeper (set after every iteration with a real clock)
%define S_SD     S_BASE+60          ; dd  TM_INCD: the depth the current iteration searches with
%define S_SEEKM  S_BASE+64          ; dd  SEEKM: 1 = the last completed iteration of this thread scored |score| >= SEEKM_T (only with SEEKM)
%define S_NMPVP  S_BASE+48          ; dd  NMP verification: ply + 1 of the node that runs the verification search (0 = none); EVALDIFF_HIST must not run for that re-entry of the same node
%assign NEEDTTD (EVAL_TT | NMP_TTG | TTCUT_COND | (SING > 0))
%if (IIR_HIT || IIR_TTD) && NEEDTTD == 0
%error "IIR_HIT and IIR_TTD read the bound and depth of the TT hit: they need EVAL_TT, NMP_TTG, TTCUT_COND or SING"
%endif

; LMPLIM: ecx = depth -> eax = the late move count of the late quiet move pruning (LMP_SF; LMP_B = T76).  clobbers edx.
; Used by the pruning after the make and by the pre-make test (PREPRUNE), which must decide the same.
%macro LMPLIM 0
    mov eax, ecx
    imul eax, ecx
%if LMP_SF
    add eax, 3                      ; (3 + d^2), halved when the eval is not improving
    cmp dword [rbp+L_IMPR], 0
    jne %%d
    shr eax, 1
%else
    TADD eax, 76, LMP_B             ; (d^2 + LMP_B) +- a quarter
    mov edx, eax
    shr edx, 2
    cmp dword [rbp+L_IMPR], 0
    je %%n
    add eax, edx
    jmp %%d
%%n:sub eax, edx
%endif
%%d:
%endmacro
; FUTM: edx = L_SEVAL + FUT_B + FUT_M * ecx   (the futility threshold for 'ecx' plies; -DTUNE: T4 + T5 * ecx; ecx unchanged)
%macro FUTM 0
%ifdef TUNE
    TUSE 5
    mov edx, [tunetab+5*4]
    imul edx, ecx
    TUSE 4
    add edx, [tunetab+4*4]
%else
    imul edx, ecx, FUT_M
    add edx, FUT_B
%endif
    add edx, [rbp+L_SEVAL]
%endmacro
; SEEQTH: ecx = lmrDepth^2  ->  esi = -SEE_QA * lmrDepth^2, the SEE margin of SEE_PQ 2 (T89 in a -DTUNE build).  Clobbers nothing else.
%macro SEEQTH 0
%ifdef TUNE
    TUSE 89
    mov esi, ecx
    imul esi, [tunetab+89*4]
    neg esi
%else
    imul esi, ecx, -SEE_QA
%endif
%endmacro
; LMRD reg: ecx = depth in  ->  ecx = lmrDepth = max(0, depth - 1 - lmrtab[depth][reg]);  reg = move number (32-bit register).  clobbers eax, r8d
%macro LMRD 1
    mov eax, ecx
    cmp eax, 63
    jle %%d
    mov eax, 63
%%d:mov r8d, %1
    cmp r8d, 63
    jle %%m
    mov r8d, 63
%%m:shl eax, 6
    add eax, r8d
    movzx eax, byte [lmrtab+rax]
    sub ecx, eax
    dec ecx
    jns %%o
    xor ecx, ecx
%%o:
%endmacro

; NOPRUNE label: no move loop pruning in this node (a PV node; PR_PV 1: only the root).
%macro NOPRUNE 1
%if PR_PV
    cmp dword [rbp+L_ROOT], 0
%else
    cmp dword [rbp+L_PV], 0
%endif
    jne %1
%endmacro
; CHLOW n, sq, keep: goes on when the quiet move L_MV gets move number n, is no killer, lmrDepth < CHP_LD and both continuation rows
; (ply - 1, ply - 2) are negative for it, else to keep.  sq 0: before the make (the piece stands on "from"), 1: after it (on "to").
; [ply] is this node's ply both times.  Clobbers eax, ecx, edx, r8, r9.
%macro CHLOW 3
    mov ecx, [rbp+L_DEPTH]
    mov r9d, [rbp+L_MCNT]
%if %1
    inc r9d
%endif
    LMRD r9d                        ; ecx = lmrDepth
    cmp ecx, CHP_LD
    jge %3
    mov eax, [rbp+L_IDX]
    cmp dword [rbp+rax*4+L_SCORES-4], ORD_QBAND
    jg %3                           ; killer
    mov eax, [rbp+L_MV]
%if %2 == 0
    mov edx, eax
    and edx, 127
%endif
    shr eax, 7
    and eax, 127                    ; to
%if %2
    mov edx, eax
%endif
    movzx edx, byte [board+rdx]     ; a quiet move is no promotion: the same piece on both squares
    movzx edx, word [ch_pofs+rdx*2]
    mov r8d, eax
    and r8d, 7
    add eax, r8d
    shr eax, 1
    add edx, eax                    ; entry index
    mov eax, [ply]
    mov r8, [chp+rax*8+8]
    cmp word [r8+rdx*2], 0
    jge %3
    mov r8, [chp+rax*8]
    cmp word [r8+rdx*2], 0
    jge %3
%endmacro

search:
    push rbp
    push rbx
    push r12
    push r13
    push r14
    push r15
    sub rsp, SFRAME
    mov rbp, rsp
    mov [rbp+L_DEPTH], edi
    mov [rbp+L_ALPHA], esi
    mov [rbp+L_BETA], edx
    mov [rbp+L_NULLOK], ecx
    mov [rbp+L_CUT], r9d            ; cutNode
%ifdef PCVERIFY
    mov dword [rbp+L_PCW], 0
%endif
%if SING
    mov eax, [sexcl]                ; an exclusion search (SING): the excluded move; the children of this call see 0
    mov [rbp+L_EXCL], eax
    mov dword [sexcl], 0
    mov dword [rbp+L_SEXT], 0
%endif
%if INCHKHINT
    mov [rbp+L_INCHK], r8d          ; in-check hint of the caller (-1 = not known)
%else
    mov dword [rbp+L_INCHK], -1
%endif
    mov dword [rbp+L_BESTMV], 0
    mov dword [rbp+L_MCNT], 0
    mov dword [rbp+L_NQ], 0
%if CAPHIST
    mov dword [rbp+L_NCAP], 0
%endif
    mov dword [rbp+L_ROOT], 0
    cmp dword [ply], 0
    jne .nr
    mov dword [rbp+L_ROOT], 1
.nr:mov eax, edx
    sub eax, esi
    xor ecx, ecx
    cmp eax, 1
    setg cl
    mov [rbp+L_PV], ecx
%ifdef CUTVERIFY
    cmp dword [rbp+L_CUT], 1        ; test build: cutNode is 0 / 1, and a PV node is never a cut node (exit code 7)
    ja .cutfail
    test ecx, ecx
    jz .cutok
    cmp dword [rbp+L_CUT], 0
    jne .cutfail
.cutok:
%endif
    mov eax, [ply]
    mov [pvlen+rax*4], eax          ; this node's line starts empty (absolute index = ply)
    cmp eax, [seldep]               ; seldepth: deepest ply reached
    jle .sd
    mov [seldep], eax
.sd:inc qword [nodes]
    mov rax, [nodes]
    test eax, 2047
    jnz .nt
    call check_time
.nt:STOPTEST
    jne .ret0
    cmp dword [rbp+L_ROOT], 0
    jne .afterdraw
    call isdraw
    test eax, eax
%if R50MATE
    jz .nodraw
    cmp eax, 2
    jne .ret0
    call in_check                   ; 50-move rule: a draw unless the side to move is checkmated
    test eax, eax
    jz .ret0
    call has_legal
    test eax, eax
    jnz .ret0
    mov eax, -MATE
    add eax, [ply]
    jmp .retv
.nodraw:
%else
    jnz .ret0
%endif
    cmp dword [ply], MAXPLY-2
    jge .retstatic
%if CYCLE
    cmp dword [rbp+L_ALPHA], 0      ; a repetition is one move away: the node is worth at least a draw
    jge .ncyc
    cmp dword [halfm], 3
    jl .ncyc
    call has_cycle
%ifdef CYCVERIFY
    call cyc_verify
%endif
    test eax, eax
    jz .ncyc
    xor eax, eax
    mov [rbp+L_ALPHA], eax
    cmp eax, [rbp+L_BETA]
    jge .retv
.ncyc:
%endif
    ; mate distance pruning
    mov eax, -MATE
    add eax, [ply]
    cmp [rbp+L_ALPHA], eax
    jge .mdp1
    mov [rbp+L_ALPHA], eax
.mdp1:
    mov eax, MATE-1
    sub eax, [ply]
    cmp [rbp+L_BETA], eax
    jle .mdp2
    mov [rbp+L_BETA], eax
.mdp2:
    mov eax, [rbp+L_ALPHA]
    cmp eax, [rbp+L_BETA]
    jge .retv
.afterdraw:
    mov eax, [rbp+L_INCHK]
%if CHKX
    mov dword [rbp+L_TMP], 0
    cmp eax, 2                      ; CHKX: hint 2 = in check, no extra ply
    jne .icx
    mov dword [rbp+L_TMP], 1
    mov eax, 1
    mov [rbp+L_INCHK], eax
.icx:
%endif
    test eax, eax
    jns .ichave
    call in_check
    mov [rbp+L_INCHK], eax
    jmp .icdone
.ichave:
%ifdef INCHKVERIFY
    call in_check
    cmp eax, [rbp+L_INCHK]
    jne .icfail
%endif
    mov eax, [rbp+L_INCHK]
.icdone:
%ifdef SEVERIFY
    cmp dword [rbp+L_EXCL], 0       ; test build: an exclusion search is never in check, and it searches its parent's position
    je .sevok
    test eax, eax
    jnz .sevf8
    mov rcx, [hashk]
    cmp rcx, [sevhk]
    jne .sevf11
.sevok:
    mov eax, [rbp+L_INCHK]
%endif
    test eax, eax
    jz .noext
%if CHKX
    cmp dword [rbp+L_TMP], 0        ; CHKX: the parent grants this check no extra ply
    jne .noext
%endif
    inc dword [rbp+L_DEPTH]
.noext:
    cmp dword [rbp+L_DEPTH], 0
    jg .dosearch
    mov edi, [rbp+L_ALPHA]
    mov esi, [rbp+L_BETA]
    mov edx, [rbp+L_INCHK]          ; qsearch need not ask again
    call qsearch
    jmp .retv
.dosearch:
    ; ---- transposition table probe
    mov rax, [hashk]
    mov dword [rbp+L_TTMV], 0
    mov dword [rbp+L_TTEV], 0
%if NEEDTTD
    mov dword [rbp+L_TTB], 0
%ifdef TTDPOISON
    mov dword [rbp+L_TTDP], -1000   ; (test build) the depth of the TT hit is read only with a bound in L_TTB
%endif
%endif
    call tt_probe
    test eax, eax
    jz .nott
    mov r12, rdx                    ; r12 = copy of the data qword (move 0-15, eval code 16-31, score 32-47, depth 48-55, flag 56-63)
    movzx ecx, r12w
    mov [rbp+L_TTMV], ecx
%if EVCACHE
    mov eax, r12d
    shr eax, 16
    mov [rbp+L_TTEV], eax
%endif
%if TT_R50
    mov rax, r12                    ; TT_R50 (p1_data.asm): a decided score too far away for the fifty-move counter is not used:
    shr rax, 32                     ; on to .nott as after a miss (L_TTB stays 0; the TT move and eval code are kept)
    movsx eax, ax
    mov ecx, eax
    neg ecx
    cmovs ecx, eax                  ; ecx = |score| (relative to the node)
    cmp ecx, DECB_P                 ; DECB
    jle .r50
    mov edx, [halfm]
%if SYZYGY
    cmp ecx, MATEB                  ; MATEB:mate (else a tablebase score)
    jg .r50m
    add edx, TBW - 100              ; halfm + (TBW - |score|) > 100: the tablebase position is out of reach
    jmp .r50c
.r50m:
%endif
    add edx, MATE - TT_R50M         ; halfm + (MATE - |score|) > TT_R50M: the mate is out of reach
.r50c:
    cmp edx, ecx
%ifdef TTR50VERIFY
    jle .r50
    mov edi, 1                      ; (test build) not used: checked by ttr50_v
    mov esi, eax
    call ttr50_v
    jmp .nott
.r50:
    xor edi, edi                    ; (test build) used
    mov esi, eax
    call ttr50_v
%else
    jg .nott
.r50:
%endif
%endif
%if NEEDTTD
    mov rax, r12                    ; keep bound / score / depth of the hit for EVAL_TT, NMP_TTG, TTCUT_COND, SING
    shr rax, 32
    movsx eax, ax
    cmp eax, DECB_P                 ; DECB
    jle .tq1
    sub eax, [ply]
    jmp .tq2
.tq1:cmp eax, DECB_N
    jge .tq2
    add eax, [ply]
.tq2:mov [rbp+L_TTSC], eax
    mov rax, r12
    shr rax, 56
    and eax, 3
    mov [rbp+L_TTB], eax
    mov rax, r12
    shr rax, 48
    movzx eax, al
    mov [rbp+L_TTDP], eax
%endif
    cmp dword [rbp+L_ROOT], 0
    jne .nott
    cmp dword [rbp+L_PV], 0
    jne .nott
%if SING
    cmp dword [rbp+L_EXCL], 0       ; exclusion search: the entry belongs to the node WITH the excluded move, no cutoff from it
    jne .nott
%endif
    mov rdx, r12
    shr rdx, 48
    movzx edx, dl                   ; depth
    cmp edx, [rbp+L_DEPTH]
    jl .nott
%if TTCUT_COND
    cmp dword [rbp+L_DEPTH], 4      ; TT cutoff at depth <= 4 only if the node type agrees: cutNode == (ttScore >= beta)
    jg .ttcok
    mov eax, [rbp+L_TTSC]
    xor ecx, ecx
    cmp eax, [rbp+L_BETA]
    setge cl
    cmp ecx, [rbp+L_CUT]
    jne .nott
.ttcok:
%endif
    mov rax, r12
    shr rax, 32
    movsx eax, ax                   ; score
    cmp eax, DECB_P                 ; DECB
    jle .m1
    sub eax, [ply]
    jmp .m2
.m1:cmp eax, DECB_N
    jge .m2
    add eax, [ply]
.m2:mov rcx, r12
    shr rcx, 56                     ; flag -> bound
    and ecx, 3
    cmp ecx, 3
%if B2_TTH
    je .tth
%else
    je .retv
%endif
    cmp ecx, 1
    jne .tup
    cmp eax, [rbp+L_BETA]
%if B2_TTH
    jge .tth
%else
    jge .retv
%endif
    jmp .nott
.tup:
    cmp eax, [rbp+L_ALPHA]
    jle .retv
%if B2_TTH
    jmp .nott
.tth:                               ; B2_TTH: a TT cutoff with ttScore >= beta and a TT move: history feedback
    cmp eax, [rbp+L_BETA]
    jl .retv
    cmp dword [rbp+L_TTMV], 0
    je .retv
    mov [rbp+L_TMP], eax
    mov edi, [rbp+L_TTMV]
    call b2_isq
    test eax, eax
    jz .tth2
    mov edi, [rbp+L_TTMV]
    call tt_pseudo                  ; (a key collision or a damaged entry: no update)
    test eax, eax
    jz .tth2
    B2HB                            ; B2_TTB / 128 (a half) of the cutoff bonus to the quiet TT move
    SHARE eax, 100, B2_TTB
    mov esi, eax
    mov edi, [rbp+L_TTMV]
%if PAWN_HIST
    call ph_update                  ; (keeps esi, edi)
%endif
    call hist_update
    B2CB
    SHARE eax, 100, B2_TTB
    mov esi, eax
    mov edi, [rbp+L_TTMV]
    call ch_update
.tth2:
    mov ecx, [ply]                  ; the parent's quiet move with a move number below B2_TTN: continuation malus
    mov edi, [b2mv+rcx*4+4]
    test edi, edi
    jz .tth4
    test byte [b2q+rcx*4+4], 1
    jz .tth4
%ifdef TUNE
    mov eax, [b2mc+rcx*4+4]
    TCMP eax, 102, B2_TTN
%else
    cmp dword [b2mc+rcx*4+4], B2_TTN
%endif
    jge .tth4
%ifdef TUNE
    LOADT esi, 85, B2_TTM
    neg esi
%else
    mov esi, -B2_TTM
%endif
    dec dword [ply]
    call ch_update_to
    inc dword [ply]
.tth4:
    mov eax, [rbp+L_TMP]
    jmp .retv
%endif
.nott:
%if SYZYGY
    ; ---- tablebase probe (see p8_tb.asm): a position of at most tb_scard men right after a capture or a pawn move, without
    ; ---- castling rights, not at the root and not in an exclusion search; with exactly tb_card men only from depth tb_pdx on.
    ; ---- Score: a win TBW - ply, a loss -(TBW - ply), a draw 0; with Syzygy50MoveRule a cursed win +2 and a blessed loss -2 (a
    ; ---- draw by the rule, but better or worse than a plain one), without it they count as a win and a loss.  An exact score,
    ; ---- a win at or above beta and a loss at or below alpha are stored (depth + 6, at most MAXPLY - 1, no move) and returned.
    ; ---- Otherwise, at a PV node, a win raises the best score and alpha (L_TBV) and a loss caps the result (L_MAXV).
    ; ---- The main thread times each probe (rdtsc): after a probe of TB_SLOWCYC cycles or more (a page of a table file read from
    ; ---- the disk) it calls check_time at once, the node count alone would look at the clock too late.
    mov dword [rbp+L_TBV], -INF
    mov dword [rbp+L_MAXV], INF
    mov ecx, [tb_scard]
    test ecx, ecx
    jz .notb                        ; no table can be probed (or the root moves were ranked: tb_root)
    cmp dword [halfm], 0
    jne .notb
    cmp dword [castle], 0
    jne .notb
    cmp dword [rbp+L_ROOT], 0
    jne .notb
%if SING
    cmp dword [rbp+L_EXCL], 0
    jne .notb
%endif
    mov rax, [cnt]                  ; men on the board, kings included: the sum of the bytes of cnt
    add rax, [cnt+8]
    mov rdx, 0x0101010101010101
    imul rax, rdx
    shr rax, 56
    cmp eax, ecx
    ja .notb
    jb .tbp
    mov edx, [tb_pdx]
    cmp [rbp+L_DEPTH], edx
    jl .notb
.tbp:
%if HELPER == 0
    rdtsc                           ; the main thread times the probe: one that waited for the disk is followed by check_time
    shl rdx, 32
    or rax, rdx
    push rax                        ; [rsp]: the start (two qwords: the stack stays aligned)
    push rax
%endif
    call tbp_wdl                    ; eax = WDL value -2 .. 2, edx = 1: a table is missing
%if HELPER == 0
    push rax
    push rdx
    rdtsc
    shl rdx, 32
    or rax, rdx
    mov rcx, rax
    sub rax, [rsp+16]               ; rax = cycles of the probe
%if UNIT == 0
%ifdef TBPROF
    add [tbprof+TBF_CYC], rax       ; (test build) src/p8_tb.asm: tbprof
    inc qword [tbprof+TBF_PROBE]
    cmp dword [rsp], 1
    jne .tbpf
    inc qword [tbprof+TBF_FAIL]
.tbpf:
%endif
%endif
    cmp rax, TB_SLOWCYC
    jb .tbq
    mov [rsp+16], rcx
    call check_time                 ; a slow probe (a page of a table read from the disk): look at the clock and the input now
%if UNIT == 0
%ifdef TBPROF
    rdtsc
    shl rdx, 32
    or rax, rdx
    sub rax, [rsp+16]
    add [tbprof+TBF_CTCYC], rax
    inc qword [tbprof+TBF_SLOW]
%endif
%endif
.tbq:
    pop rdx
    pop rax
    add rsp, 16
%endif
    cmp edx, 1
    je .notb
    inc qword [tbhits]
    mov ecx, [tb_r50]               ; ecx = 1 with the fifty-move rule (a cursed win or a blessed loss is a draw), else 0
    cmp eax, ecx
    jg .tbw
    neg ecx
    cmp eax, ecx
    jl .tbl
    add eax, eax                    ; a draw: 2 * WDL (-2 .. 2 with the rule, 0 without)
    mov ecx, 3                      ; exact
    jmp .tbs
.tbw:
    mov eax, TBW
    sub eax, [ply]
    mov ecx, 1                      ; lower bound
    cmp eax, [rbp+L_BETA]
    jge .tbs
    cmp dword [rbp+L_PV], 0
    je .notb
    mov [rbp+L_TBV], eax
    cmp eax, [rbp+L_ALPHA]
    jle .notb
    mov [rbp+L_ALPHA], eax
    jmp .notb
.tbl:
    mov eax, -TBW
    add eax, [ply]
    mov ecx, 2                      ; upper bound
    cmp eax, [rbp+L_ALPHA]
    jle .tbs
    cmp dword [rbp+L_PV], 0
    je .notb
    mov [rbp+L_MAXV], eax
    jmp .notb
.tbs:
    mov [rbp+L_TMP], eax
    mov edx, eax                    ; the score relative to the node (DECB, as at the end of the node)
    cmp edx, DECB_P
    jle .tbs1
    add edx, [ply]
    jmp .tbs2
.tbs1:
    cmp edx, DECB_N
    jge .tbs2
    sub edx, [ply]
.tbs2:
    mov esi, [rbp+L_DEPTH]
    add esi, 6
    mov eax, MAXPLY-1
    cmp esi, eax
    cmovg esi, eax
    mov rax, [hashk]
    xor edi, edi                    ; no move, no eval code (an entry of the same position keeps its own)
    call tt_store
    mov eax, [rbp+L_TMP]
    jmp .retv
.notb:
%endif
    ; internal iterative reduction
%if IIR_HIT
    cmp dword [rbp+L_TTB], 0        ; IIR_HIT: a node without a TT entry (an entry TT_R50 rejects counts as none)
%else
    cmp dword [rbp+L_TTMV], 0
%endif
%if IIR_TTD
    je .iirtd
%if IIR_HIT == 0
    cmp dword [rbp+L_TTB], 0        ; a TT move without bound and depth (an entry TT_R50 rejects): as without IIR_TTD
    je .noiir
%endif
    mov eax, [rbp+L_TTDP]           ; IIR_TTD: or an entry more than IIR_TTDO plies shallower than the node
    add eax, IIR_TTDO
    cmp eax, [rbp+L_DEPTH]
    jge .noiir
.iirtd:
%else
    jne .noiir
%endif
%if IIR_CUT
    LOADT eax, 19, IIR_MIND         ; not at all-nodes, depth >= 6
    cmp [rbp+L_DEPTH], eax
    jl .noiir
    cmp dword [rbp+L_PV], 0
    jne .iirok
    cmp dword [rbp+L_CUT], 0
    je .noiir
.iirok:
%else
%ifdef TUNE
    TUSE 77
    mov eax, [tunetab+77*4]         ; IIR from depth T77 (IIR_D) on
    cmp [rbp+L_DEPTH], eax
%else
    cmp dword [rbp+L_DEPTH], IIR_D
%endif
    jl .noiir
%endif
    dec dword [rbp+L_DEPTH]
.noiir:
%if LMR_TTC || RFP_EXT
    mov dword [rbp+L_TTCAP], 0      ; capture or queen promotion TT move (the node's own position, before any move is made)
    mov ecx, [rbp+L_TTMV]
    test ecx, ecx
    jz .ttcd
    cmp ecx, 3 << 14                ; a queen promotion counts as a capture (the move holds nothing above bit 15)
    jae .ttcap
    shr ecx, 7
    and ecx, 127
    cmp byte [board+rcx], 0
    jne .ttcap
    mov ecx, [rbp+L_TTMV]           ; an empty destination: en passant is a pawn that changes file
    and ecx, 127                    ; from
    movzx ecx, byte [board+rcx]
    and ecx, 7
    cmp ecx, 1
    jne .ttcd
    mov ecx, [rbp+L_TTMV]
    shr ecx, 7
    xor ecx, [rbp+L_TTMV]           ; to ^ from
    test ecx, 7
    jz .ttcd
.ttcap:
    mov dword [rbp+L_TTCAP], 1
.ttcd:
%endif
    mov dword [rbp+L_SEVAL], 0
    mov dword [rbp+L_IMPR], 0
    mov ecx, [ply]
    mov dword [sevals+rcx*4], NOEVAL
    cmp dword [rbp+L_INCHK], 0
    jne .gen
    EVGET L_TTEV
    EVADJ
    mov [rbp+L_SEVAL], eax
    ; improving: static eval better than two (else four) plies ago; true if unknown
    mov ecx, [ply]
    mov [sevals+rcx*4], eax
    mov dword [rbp+L_IMPR], 1
    cmp ecx, 2
    jl .impdone
    mov edx, [sevals+rcx*4-8]
    cmp edx, NOEVAL
    jne .impcmp
    cmp ecx, 4
    jl .impdone
    mov edx, [sevals+rcx*4-16]
    cmp edx, NOEVAL
    je .impdone
.impcmp:
    cmp eax, edx
    jg .impdone
    mov dword [rbp+L_IMPR], 0
.impdone:
%if EVALDIFF_HIST
    ; the history of the opponent's last QUIET move is nudged by how much the static eval moved: evalDiff = clamp(-(parentEval + eval), -200, 156) + 58.
    ; Not at the root, not after a null move (nullok = 0), not when the parent was in check (no eval), not after a capture.  [sevals+ply*4] is the static eval of the search (EVADJ applied).
    cmp dword [ply], 0
    je .edh0
    cmp dword [rbp+L_NULLOK], 0
    je .edh0
%if NMP_VER
    mov eax, [ply]
    inc eax
    cmp eax, [S_NMPVP]              ; the verification search of an NMP node re-enters the same node: its parent's move was already counted
    je .edh0
%endif
    mov ecx, [ply]
    mov edx, [sevals+rcx*4-4]
    cmp edx, NOEVAL
    je .edh0
    mov eax, [gply]
    dec eax
    shl eax, 5
    cmp byte [ustack+rax+18], 0
    jne .edh0
    mov esi, [sevals+rcx*4]
    add esi, edx
    neg esi
    cmp esi, 156
    jle .edh1
    mov esi, 156
.edh1:
    cmp esi, -200
    jge .edh2
    mov esi, -200
.edh2:
    add esi, 58
    LOADT edx, 17, EDH_M
    imul esi, edx
    movzx edi, word [ustack+rax+16]
%if QT_HIST
    mov ecx, [ply]
    dec ecx                         ; the parent's ply: its attack set was built before its move loop, in the position the move left
    mov rdx, [qtk+rcx*8]
    cmp rdx, [ustack+rax]
%ifdef QTVERIFY
    je .edhq
    mov eax, 231                    ; exit_group
    mov edi, 33
    syscall
.edhq:
%else
    jne .edh0
%endif
    mov rax, [qtm+rcx*8]
    xor dword [stm], 8              ; hist_update works on the side to move: the side that made the move is the other one
    call hist_update_m
    xor dword [stm], 8
%else
    xor dword [stm], 8              ; hist_update works on the side to move: the side that made the move is the other one
    call hist_update
    xor dword [stm], 8
%endif
.edh0:
%endif
%if EVAL_TT
    ; the eval that razoring / RFP / NMP / futility look at: the TT score when its bound says the true value is on that side of the static eval
%if SING
    cmp dword [rbp+L_EXCL], 0       ; (not in an exclusion search: the TT score includes the excluded move)
    jne .evtt0
%endif
    cmp dword [rbp+L_TTB], 0
    je .evtt0
    mov eax, [rbp+L_TTSC]
    cmp eax, DECB_P                 ; DECB: a decided score is no estimate of the eval
    jge .evtt0
    cmp eax, DECB_N
    jle .evtt0
    cmp eax, [rbp+L_SEVAL]
    jle .evtt1
    test byte [rbp+L_TTB], 1        ; score above the eval: needs a lower (or exact) bound
    jz .evtt0
    jmp .evtt2
.evtt1:
    test byte [rbp+L_TTB], 2        ; score below the eval: needs an upper (or exact) bound
    jz .evtt0
.evtt2:
    mov [rbp+L_SEVAL], eax
.evtt0:
%endif
    cmp dword [rbp+L_PV], 0
    jne .gen
%if SING && SE_NOSP
    cmp dword [rbp+L_EXCL], 0       ; SE_NOSP: no static cutoff in an exclusion search (nullok is 0 there, so no null move either)
    jne .gen
%endif
%if RAZOR
    mov ecx, [rbp+L_DEPTH]
    cmp ecx, RAZOR_MAXD
    jg .nrazor
%if SEEKM
    cmp dword [S_SEEKM], 0          ; SEEKM: the last iteration scored a decided value: no static cutoff (it would hide a mate)
    jne .nrazor
%endif
%if RAZOR_MATE
%if SYZYGY
    DECB_CMPM [rbp+L_ALPHA], tb_decb ; alpha is a decided score: eval + margin is always below it and qsearch cannot reach it
%else
    cmp dword [rbp+L_ALPHA], MATEB  ; DECB (SYZYGY 0): alpha is a mate score: eval + margin is always below it and qsearch cannot reach it
%endif
    jge .nrazor
%endif
    LOADT edx, 9, RAZOR_M
    imul edx, ecx
%if RAZOR_SQ
    imul edx, ecx
%endif
    LOADT eax, 8, RAZOR_B
    add edx, eax
    add edx, [rbp+L_SEVAL]
    cmp edx, [rbp+L_ALPHA]
    jge .nrazor
    mov edi, [rbp+L_ALPHA]
    lea esi, [rdi+1]
    xor edx, edx                    ; not in check here
    call qsearch
    STOPTEST
    jne .ret0
    cmp eax, [rbp+L_ALPHA]
    jle .retv
.nrazor:
%endif
    ; reverse futility pruning
    mov ecx, [rbp+L_DEPTH]
    TCMP ecx, 75, RFP_MAXD
    jg .rfpx
%if SEEKM
    cmp dword [S_SEEKM], 0          ; SEEKM: the last iteration scored a decided value: no static cutoff (it would hide a mate)
    jne .rfpx
%endif
%if RFP_EXT
    cmp dword [rbp+L_TTMV], 0       ; only when there is no TT move or it is a capture / queen promotion
    je .rfpt
    cmp dword [rbp+L_TTCAP], 0
    je .rfpx
.rfpt:
%endif
%ifdef TUNE
    TUSE 0
    mov edx, [tunetab+0*4]
    imul edx, ecx
    TUSE 1
    mov eax, [tunetab+1*4]
    imul eax, [rbp+L_IMPR]
%else
    imul edx, ecx, RFP_M
    mov eax, [rbp+L_IMPR]
    imul eax, eax, RFP_IMP
%endif
    sub edx, eax
    mov eax, [rbp+L_SEVAL]
    sub eax, edx
    cmp eax, [rbp+L_BETA]
    jl .rfpx
%if SYZYGY
    DECB_CMPM [rbp+L_BETA], tb_decbn ; beta a decided score: no static cutoff
    jle .rfpx
    DECB_CMPM [rbp+L_BETA], tb_decb
    jge .rfpx
%else
    cmp dword [rbp+L_BETA], -MATEB  ; DECB (SYZYGY 0)
    jle .rfpx
    cmp dword [rbp+L_BETA], MATEB   ; DECB (SYZYGY 0)
    jge .rfpx
%endif
%if RFP_EXT
%ifdef TUNE
    LOADT ecx, 101, RFP_BB          ; (T101 * beta + (1024 - T101) * eval) / 1024
    mov eax, [rbp+L_BETA]
    imul eax, ecx
    neg ecx
    add ecx, 1024
    mov edx, [rbp+L_SEVAL]
    imul edx, ecx
%else
    mov eax, [rbp+L_BETA]           ; (RFP_BB * beta + (1024 - RFP_BB) * eval) / 1024: never below beta here (eval >= beta + margin)
    imul eax, eax, RFP_BB
    mov edx, [rbp+L_SEVAL]
    imul edx, edx, 1024 - RFP_BB
%endif
    add eax, edx
    sar eax, 10
%endif
    jmp .retv                   ; eax = static eval - margin (RFP_EXT 0) or the blend above (RFP_EXT 1)
.rfpx:
    ; null move pruning
    cmp dword [rbp+L_NULLOK], 0
    je .gen
    cmp dword [rbp+L_DEPTH], 3
    jl .gen
%if SYZYGY
    DECB_CMPM [rbp+L_BETA], tb_decbn ; beta in the band of tablebase losses (-MATEB < beta <= -DECB): no null move (a fail high
    jg .nmpb                        ; there would be an unproven bound against a known loss); empty without tables
    cmp dword [rbp+L_BETA], -MATEB  ; MATEB:mate (the mate band keeps the rule of the SYZYGY 0 build)
    jg .gen
.nmpb:
%endif
%if NMP_CUT
    cmp dword [rbp+L_CUT], 0        ; null move only at cut nodes
    je .gen
%endif
%if NMP_VER
    mov eax, [ply]
    cmp eax, [S_NMPMIN]             ; inside a verification search the null move is off below this ply
    jl .gen
%endif
    mov eax, [rbp+L_SEVAL]
    cmp eax, [rbp+L_BETA]
    jl .gen
    mov eax, [stm]
    movzx ecx, byte [cnt+rax+2]
    add cl, [cnt+rax+3]
    add cl, [cnt+rax+4]
    add cl, [cnt+rax+5]
    jz .gen
    mov eax, [rbp+L_DEPTH]
    shr eax, 2
%ifdef TUNE
    TUSE 2
    add eax, [tunetab+2*4]
%else
    add eax, NMP_RB
%endif
    mov ecx, [rbp+L_SEVAL]
    sub ecx, [rbp+L_BETA]
    cmp ecx, 600
    jl .nr2
    mov ecx, 599
.nr2:
    push rax
    mov eax, ecx
    xor edx, edx
%ifdef TUNE
    TUSE 3
    mov ecx, [tunetab+3*4]
    test ecx, ecx
    jnz .nrdiv
    mov ecx, 1
.nrdiv:
%else
    mov ecx, NMP_EDIV
%endif
    div ecx
    mov ecx, eax
    pop rax
    add eax, ecx
    mov [rbp+L_R], eax
%if NMP_TTG
    cmp dword [rbp+L_TTB], 0        ; the TT already proves "score < beta" for the depth the null search would have: it cannot fail high
    je .nottg
    test byte [rbp+L_TTB], 2
    jz .nottg
    mov eax, [rbp+L_TTSC]
    cmp eax, [rbp+L_BETA]
    jge .nottg
    mov eax, [rbp+L_DEPTH]
    sub eax, [rbp+L_R]
    cmp [rbp+L_TTDP], eax
    jl .nottg
    jmp .gen
.nottg:
%endif
%if CONTHIST
    mov ecx, [ply]
    mov qword [chp+rcx*8+16], chdummy   ; after a null move there is no previous move
%endif
%if B2_TTH || B2_PRM
    mov ecx, [ply]
    mov dword [b2mv+rcx*4+8], 0
%endif
%if SE_DBL
    mov ecx, [ply]
    mov eax, [dexts+rcx*4+4]
    mov [dexts+rcx*4+8], eax
%endif
    call domove_null
    inc dword [ply]
    mov edi, [rbp+L_DEPTH]
    dec edi
    sub edi, [rbp+L_R]
    mov esi, [rbp+L_BETA]
    neg esi
    lea edx, [rsi+1]
    xor ecx, ecx
    xor r8d, r8d                    ; after a null move the side to move is not in check
    xor r9d, r9d                    ; cutNode = 0 for the null move child
    call search
    dec dword [ply]
    neg eax
    mov [rbp+L_TMP], eax
    call undomove_null
    STOPTEST
    jne .ret0
    mov eax, [rbp+L_TMP]
    cmp eax, [rbp+L_BETA]
    jl .gen
    cmp eax, DECB_P                 ; DECB: an unproven decided score from the null move: beta instead
    jl .nmpv
    mov eax, [rbp+L_BETA]
    mov [rbp+L_TMP], eax
.nmpv:
%if NMP_VER
    cmp dword [S_NMPMIN], 0         ; verification search (depth >= NMP_VERD): the same node again, null move disabled for the next
    jne .nmpret                     ; 3/4 of the null-search depth; only when the null move failed high
    LOADT ecx, 18, NMP_VERD
    cmp [rbp+L_DEPTH], ecx
    jl .nmpret
    mov eax, [rbp+L_DEPTH]
    sub eax, [rbp+L_R]
    mov edi, eax
    imul eax, eax, 3
    shr eax, 2
    add eax, [ply]
    mov [S_NMPMIN], eax
%if EVALDIFF_HIST
    mov eax, [ply]
    inc eax
    mov [S_NMPVP], eax              ; the verification search re-enters THIS node at the same ply (EVALDIFF_HIST would count the parent's move twice)
%endif
    mov esi, [rbp+L_BETA]
    mov edx, esi
    dec esi
    mov ecx, 1
    mov r8d, 0                      ; this node is not in check
    xor r9d, r9d
    call search
    mov dword [S_NMPMIN], 0
%if EVALDIFF_HIST
    mov dword [S_NMPVP], 0
%endif
    STOPTEST
    jne .ret0
    cmp eax, [rbp+L_BETA]
    jl .gen                         ; verification failed: search normally
.nmpret:
%endif
    mov eax, [rbp+L_TMP]
    jmp .retv
%if PROBCUT
    ; ---- ProbCut (PROBCUT, see p1_data.asm): a capture that wins enough by exchange and holds pcBeta = beta + PC_M at reduced depth cuts
.gen:
%if QT_HIST && EVALDIFF_HIST
    call qt_cur                     ; QT_HIST: also for a child of a ProbCut move (EVALDIFF_HIST, see below)
%endif
    cmp dword [rbp+L_PV], 0
    jne .gen2
    cmp dword [rbp+L_ROOT], 0
    jne .gen2
    cmp dword [rbp+L_INCHK], 0
    jne .gen2
%if SING
    cmp dword [rbp+L_EXCL], 0
    jne .gen2
%endif
    cmp dword [rbp+L_DEPTH], PC_MIND
    jl .gen2
    mov eax, [rbp+L_BETA]
    cmp eax, DECB_N                 ; DECB
    jle .gen2
%if SYZYGY
    push rcx
    mov ecx, [tb_decb]
    sub ecx, PC_M
    cmp eax, ecx                    ; DECB - PC_M
    pop rcx
%else
    cmp eax, MATEB - PC_M           ; DECB (SYZYGY 0)
%endif
    jge .gen2
    add eax, PC_M
    mov [rbp+L_OALPHA], eax         ; pcBeta (L_OALPHA is set again after the move generation)
%if NEEDTTD
    test byte [rbp+L_TTB], 2        ; an upper bound (or exact) below pcBeta, deep enough: the captures will not hold it
    jz .pc0
    cmp [rbp+L_TTSC], eax
    jge .pc0
    mov ecx, [rbp+L_DEPTH]
    sub ecx, 3
    cmp [rbp+L_TTDP], ecx
    jge .gen2
.pc0:
%endif
    PCCNT 0
    lea rdi, [rbp+L_MOVES]
    mov esi, 1                      ; captures (and promotions)
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    mov [rbp+L_N], eax
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    mov edx, [rbp+L_N]
    mov ecx, [rbp+L_TTMV]
    call score_moves
    mov dword [rbp+L_IDX], 0
.pcl:
    mov edx, [rbp+L_IDX]
    cmp edx, [rbp+L_N]
    jge .gen2
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    mov ecx, [rbp+L_N]
    call pick
    mov [rbp+L_MV], eax
    inc dword [rbp+L_IDX]
    mov edi, eax
    mov ecx, [ply]
    mov esi, [rbp+L_OALPHA]
    sub esi, [sevals+rcx*4]         ; the capture must win at least pcBeta - eval by exchange (the raw static eval, not the TT-adjusted one)
    call see_ge
    test eax, eax
    jz .pcl
%if CONTHIST
    mov edi, [rbp+L_MV]
    call ch_row
    mov ecx, [ply]
    mov [chp+rcx*8+16], rax
%endif
%if B2_TTH || B2_PRM
    mov ecx, [ply]
    mov dword [b2mv+rcx*4+8], 0     ; a ProbCut capture: no feedback to it
%endif
%if SE_DBL
    mov ecx, [ply]                  ; the double extensions on the path, as at every other make
    mov eax, [dexts+rcx*4+4]
    mov [dexts+rcx*4+8], eax
%endif
    mov edi, [rbp+L_MV]
    call domove
    test eax, eax
    jz .pcill
    PCCNT 1
    call in_check
    mov [rbp+L_GIVES], eax
    inc dword [ply]
    xor edi, edi                    ; quiescence first
    mov esi, [rbp+L_OALPHA]
    neg esi
    lea edx, [rsi+1]
    xor ecx, ecx
    mov r8d, [rbp+L_GIVES]
    mov r9d, [rbp+L_CUT]
    xor r9d, 1
    call search
    neg eax
    cmp eax, [rbp+L_OALPHA]
    jl .pcu
    PCCNT 2
    mov edi, [rbp+L_DEPTH]          ; then the reduced search
    sub edi, PC_R
    mov esi, [rbp+L_OALPHA]
    neg esi
    lea edx, [rsi+1]
    mov ecx, 1
    mov r8d, [rbp+L_GIVES]
    mov r9d, [rbp+L_CUT]            ; cutNode of the child: !cutNode, as for the first move
    xor r9d, 1
    call search
    neg eax
.pcu:
    mov [rbp+L_TMP], eax
    dec dword [ply]
    call undomove
    STOPTEST
    jne .ret0
    mov eax, [rbp+L_TMP]
    cmp eax, [rbp+L_OALPHA]
    jl .pcl
    cmp eax, DECB_P                 ; DECB: a decided score from a reduced search: no cut, the normal search decides
    jge .pcl
    PCCNT 3
    PCDCNT 8
%ifdef PCVERIFY
    mov dword [rbp+L_PCW], 1        ; test build: no cut; the normal search runs and .store counts whether the node really fails high
    jmp .gen2
%else
    mov rax, [hashk]                ; lower bound at depth - PC_R + 1 with the capture as move
    mov edi, [rbp+L_MV]
%if EVCACHE
    mov esi, [rbp+L_TTEV]
    shl esi, 16
    or edi, esi
%endif
    mov edx, [rbp+L_TMP]
    mov esi, [rbp+L_DEPTH]
    sub esi, PC_R - 1
    mov ecx, 1
    call tt_store
    mov eax, [rbp+L_TMP]
    sub eax, PC_M                   ; value - (pcBeta - beta): still >= beta
    jmp .retv
%endif
.pcill:
    call undomove
    jmp .pcl
.gen2:
%else
    ; ---- move generation
.gen:
%endif
%if QT_HIST && EVALDIFF_HIST
    call qt_cur                     ; QT_HIST: the children's EVALDIFF_HIST update takes this node's attack set from the cache
%endif
%if TTFIRST
    ; ---- TTFIRST (see p1_data.asm): a TT move that tt_pseudo accepts is searched before anything is generated.  The list holds only that move
    ; ---- (score ORD_TT, as score_moves would give it); .tfgen below fills in the rest when the loop runs out of moves.
    mov dword [rbp+L_LAZY], 0
%ifdef MCNTVERIFY
    mov dword [rbp+L_MVU], 0
    mov dword [rbp+L_MVL], 0
%endif
%if LMPSKIP
    mov dword [rbp+L_LMPS], 0
    mov dword [rbp+L_LVT], 0
%ifdef LMPSKIPVERIFY
    lea rdi, [rbp+L_LVP]
    xor eax, eax
    mov ecx, 16
    rep stosd                       ; L_LVP and L_LVA (two blocks of 8 dwords, 6 used each)
%endif
%endif
%if STAGED
    mov dword [rbp+L_STG], 0
    mov dword [rbp+L_TTDONE], 0
    mov dword [rbp+L_NPK], 0
    mov eax, [ply]                  ; the killers as score_moves would see them at the start of the node (an exclusion search of the TT
    mov ecx, [killers+rax*8]        ; move in stage 1 may store new ones at this ply)
    mov [rbp+L_K1], ecx
    mov ecx, [killers+rax*8+4]
    mov [rbp+L_K2], ecx
%ifdef STGFUZZ
    mov eax, [stgfz]                ; test build: both killers replaced by garbage (16 bits, the range of real moves)
    mov ecx, eax
    shl ecx, 13
    xor eax, ecx
    mov ecx, eax
    shr ecx, 17
    xor eax, ecx
    mov ecx, eax
    shl ecx, 5
    xor eax, ecx
    mov [stgfz], eax
    movzx ecx, ax
    mov [rbp+L_K1], ecx
    shr eax, 16
    mov [rbp+L_K2], eax
%endif
%ifdef STAGEVERIFY
    mov dword [rbp+L_NLOG], 0
%endif
%endif
%ifdef TTFVERIFY
    lea rdi, [rbp+L_MOVES]          ; test build: tt_pseudo against gen for the moves of this node, their bit flips and random values
    xor esi, esi
    call gen
    mov rsi, rax
    lea rdi, [rbp+L_MOVES]
    call ttf_selfcheck
%endif
    cmp dword [rbp+L_ROOT], 0
    jne .tfn
%if SING
    cmp dword [rbp+L_EXCL], 0       ; (an exclusion search leaves the TT move out)
    jne .tfn
%endif
    mov edi, [rbp+L_TTMV]
    test edi, edi
    jz .tfn
    call tt_pseudo
%ifdef TTFVERIFY
    mov [rbp+L_TMP], eax            ; the answer of tt_pseudo
    lea rdi, [rbp+L_MOVES]
    xor esi, esi
    call gen
    lea rcx, [rbp+L_MOVES]
    mov edx, [rbp+L_TTMV]
    xor esi, esi                    ; esi = 1: the TT move is in gen's list
.tfv1:
    cmp rcx, rax
    jae .tfv2
    cmp [rcx], edx
    jne .tfv0
    mov esi, 1
.tfv0:
    add rcx, 4
    jmp .tfv1
.tfv2:
    cmp dword [rbp+L_TMP], 0
    je .tfv3
    test esi, esi
    jz .tfvf12                      ; accepted, but gen does not write it: unsound
    jmp .tfvd
.tfv3:
    test esi, esi
    jz .tfvd                        ; rejected and not generated: right
    mov ecx, edx                    ; rejected, but generated: only a castle may be (the king moves two files)
    and ecx, 127
    movzx eax, byte [board+rcx]
    and eax, 7
    cmp eax, 6
    jne .tfvf13
    mov eax, edx
    shr eax, 7
    and eax, 127
    sub eax, ecx
    cmp eax, 2
    je .tfvd
    cmp eax, -2
    jne .tfvf13
.tfvd:
    mov eax, [rbp+L_TMP]
%endif
    test eax, eax
    jz .tfn
%ifdef TTFEAGER
    ; test build: the list and its scores as a node without TTFIRST has them NOW (before the subtree of the TT move), kept aside
    lea rdi, [rbp+L_MOVES]
    xor esi, esi
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    mov [rbp+L_N], eax
    mov [rbp+L_BAKN], eax
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    mov edx, [rbp+L_N]
    mov ecx, [rbp+L_TTMV]
    call score_moves
    lea rsi, [rbp+L_MOVES]
    lea rdi, [rbp+L_BAKM]
    mov ecx, 256
    rep movsd
    lea rsi, [rbp+L_SCORES]
    lea rdi, [rbp+L_BAKS]
    mov ecx, 256
    rep movsd
%endif
    mov eax, [rbp+L_TTMV]
    mov [rbp+L_MOVES], eax
    mov dword [rbp+L_SCORES], ORD_TT
    mov dword [rbp+L_SCORES+4], 0x80000000      ; pick() reads up to 3 entries past n
    mov dword [rbp+L_SCORES+8], 0x80000000
    mov dword [rbp+L_SCORES+12], 0x80000000
    mov dword [rbp+L_SCORES+16], 0x80000000
    mov dword [rbp+L_N], 1
    mov dword [rbp+L_LAZY], 1
%if STAGED
    mov dword [rbp+L_TTDONE], 1
%endif
    jmp .tfset
.tfn:
%if STAGED
    cmp dword [rbp+L_ROOT], 0       ; STAGED: a node without a TT move starts with stage 2 (an empty list that runs out at once)
    jne .stn
%if SING
    cmp dword [rbp+L_EXCL], 0
    jne .stn
%endif
    cmp dword [rbp+L_TTMV], 0       ; a TT move that tt_pseudo rejects (castling, or a damaged entry): no stages, everything at once,
    jne .stn                        ; so that a castling TT move is still searched first
    mov dword [rbp+L_N], 0
    mov dword [rbp+L_LAZY], 1
    jmp .tfset
.stn:
%endif
%endif
    lea rdi, [rbp+L_MOVES]
    xor esi, esi
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    cmp dword [rbp+L_ROOT], 0
    je .norf
    cmp dword [nsm], 0
    je .norf
    lea rdi, [rbp+L_MOVES]      ; go searchmoves: keep only the listed moves
    mov ecx, eax
    call root_filter
.norf:
    mov [rbp+L_N], eax
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    mov edx, [rbp+L_N]
    mov ecx, [rbp+L_TTMV]
    call score_moves
%if TTFIRST
.tfset:
%endif
    mov dword [rbp+L_IDX], 0
%ifdef ORDSTAT
    mov dword [rbp+L_ORDQ], 0
%if STAGED
    mov dword [rbp+L_OPOS], 0
    mov dword [rbp+L_OGC], 0
%endif
%endif
%if SYZYGY
    mov eax, [rbp+L_TBV]            ; -INF, or the tablebase win of a PV node
    mov [rbp+L_BEST], eax
%else
    mov dword [rbp+L_BEST], -INF
%endif
    mov eax, [rbp+L_ALPHA]
    mov [rbp+L_OALPHA], eax
.mloop:
    mov edx, [rbp+L_IDX]
    cmp edx, [rbp+L_N]
    jge .mdone
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    mov ecx, [rbp+L_N]
    call pick
    mov [rbp+L_MV], eax
    inc dword [rbp+L_IDX]
%ifdef ORDSTAT
%if STAGED
    inc dword [rbp+L_OPOS]          ; ORDSTAT: the picks of the node, and the good captures among them (see ORDFIRST)
    mov ecx, [rbp+L_IDX]
    mov ecx, [rbp+rcx*4+L_SCORES-4]
    cmp ecx, ORD_GOODLO
    jl .og0
    cmp ecx, ORD_TT
    jge .og0
    inc dword [rbp+L_OGC]
.og0:
%endif
%endif
%ifdef STAGEVERIFY
    mov ecx, [rbp+L_NLOG]           ; test build: every pick of the node
    cmp ecx, STG_LOGN
    jae .svf16
    mov [rbp+rcx*4+L_LOG], eax
    inc dword [rbp+L_NLOG]
%endif
%if STAGED
    mov ecx, [rbp+L_STG]            ; STAGED: the picks of stages 1 .. 3, in order (stage 4 repeats their swaps on the full list)
    cmp ecx, 4
    je .pk0
    test ecx, ecx
    jnz .pk1
    cmp dword [rbp+L_LAZY], 0       ; L_STG 0: stage 1 (the TT move), or a node without stages (root, exclusion search)
    je .pk0
.pk1:
    mov ecx, [rbp+L_NPK]
    mov [rbp+rcx*4+L_PK], eax
    inc dword [rbp+L_NPK]
.pk0:
%endif
%if SING
    cmp eax, [rbp+L_EXCL]           ; exclusion search: the excluded move is not searched and not counted
%ifdef MCNTVERIFY
    je .mvs
%else
    je .mloop
%endif
%endif
%ifdef ORDSTAT
    ORDFIRST
%endif
    ; classify quiet / tactical
    mov edi, eax
    mov ecx, edi
    shr ecx, 7
    and ecx, 127                ; to
    mov dword [rbp+L_ISQ], 0
    cmp byte [board+rcx], 0
    jne .qdone
    mov edx, edi
    and edx, 127
    movzx edx, byte [board+rdx]
    and edx, 7
    cmp edx, 1
    jne .isq
    mov eax, ecx
    and eax, 0xF0
    cmp eax, 0x70
    je .qdone
    test eax, eax
    jz .qdone
    mov edx, edi
    and edx, 7
    mov eax, ecx
    and eax, 7
    cmp edx, eax
    jne .qdone
.isq:
    mov dword [rbp+L_ISQ], 1
%ifdef ORDSTAT
    inc dword [rbp+L_ORDQ]
%endif
.qdone:
%if CAPHIST && CAP_LMR
    mov dword [rbp+L_CAPH], 0x7FFFFFFF
    cmp dword [rbp+L_ISQ], 0
    jne .chq
    mov edi, [rbp+L_MV]             ; the capture history of this capture, while the board still shows the victim
%if CAPT_HIST
    call qt_cur
    mov [qtcur], rax
%endif
    call cap_index
    test eax, eax
    js .chq
    movsx eax, word [captab+rax*2]
    mov [rbp+L_CAPH], eax
.chq:
%endif
    mov dword [rbp+L_SEEB], 0
%if SEE_PC || SEE_PQ
    NOPRUNE .nosee
    cmp dword [rbp+L_INCHK], 0
    jne .nosee
    cmp dword [rbp+L_MCNT], 1
    jl .nosee                   ; never before one legal move has been searched
%if SYZYGY
    DECB_CMPM [rbp+L_BEST], tb_decbn ; every move so far loses a decided result: no pruning
%else
    cmp dword [rbp+L_BEST], -MATEB  ; DECB (SYZYGY 0)
%endif
    jle .nosee
    mov ecx, [rbp+L_DEPTH]
%if SEE_PQ == 2
    cmp dword [rbp+L_ISQ], 0
%if SEE_QNPM
    je .seeqc
    mov eax, [stm]
    movzx edx, byte [cnt+rax+2]
    add dl, [cnt+rax+3]
    add dl, [cnt+rax+4]
    add dl, [cnt+rax+5]
    jz .nosee                   ; pawns alone: no SEE drop (a breakthrough or zugzwang may need a pawn given up)
    jmp .seeq                   ; quiet move: the margin follows lmrDepth, no depth limit
.seeqc:
%else
    jne .seeq                   ; quiet move: the margin follows lmrDepth, no depth limit
%endif
%endif
%if SEE_PC && SEE_CL
    cmp dword [rbp+L_ISQ], 0
    jne .seecq
    imul esi, ecx, -SEE_CL      ; threshold = -SEE_CL * depth, no depth limit
    jmp .seect
.seecq:
%endif
    cmp ecx, SEE_MAXD
    jg .nosee
    cmp dword [rbp+L_ISQ], 0
    jne .seeq
%if SEE_PC
    mov eax, ecx
    imul eax, ecx
%ifdef TUNE
    mov esi, eax
    TUSE 64
    imul esi, [tunetab+64*4]
    neg esi                     ; threshold = -SEE_CM * depth^2 (T64)
%else
    imul esi, eax, -SEE_CM      ; threshold = -SEE_CM * depth^2
%endif
.seect:
    mov edi, [rbp+L_MV]
    call see_ge
    test eax, eax
%ifdef MCNTVERIFY
    jz .mvs
%else
    jz .mloop                   ; hopeless capture: skip it
%endif
%endif
    jmp .nosee
.seeq:
%if SEEQDEF
    mov dword [rbp+L_SEEB], 2   ; SEE test pending: made in the pre-make pruning below, only if LMP / futility keep the move
%elif SEE_PQ
%if SEE_PQ == 2
    mov r9d, [rbp+L_MCNT]
    inc r9d                     ; the move number this move gets (MCNT + 1 after the make)
    LMRD r9d                    ; ecx = lmrDepth
    imul ecx, ecx
    SEEQTH                      ; threshold = -SEE_QA * lmrDepth^2
%else
    imul esi, ecx, -SEE_QM      ; threshold = -SEE_QM * depth
%endif
    mov edi, [rbp+L_MV]
    call see_ge
    test eax, eax
    jnz .nosee
    mov dword [rbp+L_SEEB], 1   ; quiet move walking into a losing exchange: dropped after the check test
%endif
.nosee:
%endif
%if PREPRUNE
%ifdef PPVERIFY
    ; test build: ask pp_ok for every quiet move of a node that is not in check, keep the answer, compare it after domove / in_check
    mov dword [rbp+L_PPR], 3
    cmp dword [rbp+L_ISQ], 0
    je .nopp
    cmp dword [rbp+L_INCHK], 0
    jne .nopp
    mov edi, [rbp+L_MV]
    call pp_ok
    mov [rbp+L_PPR], eax
%else
    ; Pre-make pruning: the tests of "pruning of late quiet moves" below do not depend on the move once it is known to be legal
    ; and not to give check (the make only adds one to MCNT).  So ask pp_ok first and skip make / in_check / unmake for a move that
    ; the tests below would drop.  Same decisions, same MCNT, same tree.  Gives check / not decided -> the make / unmake path.
    cmp dword [rbp+L_ISQ], 0
    je .nopp
    NOPRUNE .nopp
    cmp dword [rbp+L_INCHK], 0
    jne .nopp
    cmp dword [rbp+L_ROOT], 0
    jne .nopp
%if SEEQDEF
    ; L_SEEB is 0 or 2 here (2 = the SEE test is pending)
%elif SEE_PQ
    cmp dword [rbp+L_SEEB], 0
    jne .ppc
%endif
    cmp dword [rbp+L_MCNT], 0
    jle .nopp                   ; the move would be the first legal one (MCNT 1 after the make): never pruned
%if SYZYGY
    DECB_CMPM [rbp+L_BEST], tb_decbn ; every move so far loses a decided result: no pruning
%else
    cmp dword [rbp+L_BEST], -MATEB  ; DECB (SYZYGY 0)
%endif
    jle .nopp
%if CONTHIST && CHP_LD
    CHLOW 1, 0, .ppch
%if SEEQDEF
    jmp .ppcl
%else
    jmp .ppc
%endif
.ppch:
%endif
    mov ecx, [rbp+L_DEPTH]
    TCMP ecx, 74, PR_MAXD           ; the same depth limit and count as the pruning after the make
%if SEEQDEF
    jg .ppsee
%else
    jg .nopp
%endif
    LMPLIM
    cmp [rbp+L_MCNT], eax
%if SEEQDEF
%if LMPSKIP
    jge .lmps
%else
    jge .ppcl
%endif
%else
    jge .ppc                    ; MCNT + 1 > limit: the post-make test "cmp MCNT, limit; jg .prune"
%endif
%if FUT_LMRD
    mov r9d, [rbp+L_MCNT]
    inc r9d                     ; the move number the post-make test will see
    LMRD r9d
%else
    cmp ecx, 4
%if SEEQDEF
    jg .ppsee
%else
    jg .nopp
%endif
%endif
    FUTM
    cmp edx, [rbp+L_ALPHA]
%if SEEQDEF
    jg .ppsee
    jmp .ppcl
%if LMPSKIP
.lmps:
    ; LMPSKIP: the late move count is reached, and it stays reached for every later move of this node.  The first time (the full list:
    ; stage 4, or a node without stages) the rest of the list is gone through once: a quiet move that pp_ok answers "legal, no check"
    ; (counted, as .ppc counts it) or "illegal" (not counted) leaves the list; every other move keeps its place in the order.
    cmp dword [rbp+L_LMPS], 0
    jne .ppcl                       ; done at this node: the rest holds no such move any more
    cmp dword [rbp+L_LAZY], 0
    jne .ppcl                       ; the list is not generated yet (TTFIRST: only the TT move)
    mov eax, [rbp+L_STG]
    cmp eax, 2
    je .ppcl                        ; stage 2 (good captures) / 3 (killers): not the full list, one by one as before
    cmp eax, 3
    je .ppcl
    mov dword [rbp+L_LMPS], 1
%ifdef LMPSKIPVERIFY
    mov eax, [rbp+L_IDX]
    mov [rbp+L_LVT], eax            ; test build: the rest starts after the current move (at least 1), whatever the pass reads
%endif
    mov r8d, [rbp+L_IDX]            ; read index: the move after the current one (pick moved the current one to L_IDX - 1)
    mov r9d, r8d                    ; write index
.lmc:
    cmp r8d, [rbp+L_N]
    jge .lme
    mov edi, [rbp+r8*4+L_MOVES]
%if SING
    cmp edi, [rbp+L_EXCL]
    je .lmk                         ; the excluded move of an exclusion search: picked and skipped as before, never counted
%endif
    call b2_isq                     ; keeps edi, r8 .. r11
    test eax, eax
    jz .lmk                         ; not quiet: stays
    push r8
    push r9                         ; (two pushes: the stack stays aligned for the call)
    call pp_ok
    pop r9
    pop r8
    mov edi, [rbp+r8*4+L_MOVES]
    cmp eax, 1
    je .lmd1
    test eax, eax
    jnz .lmk                        ; gives check, or not decided (castling): stays
%ifdef LMPSKIPVERIFY
    inc dword [rbp+L_LVP+12]        ; predicted: illegal
    xor [rbp+L_LVP+16], edi
    add [rbp+L_LVP+20], edi
    jmp .lmk                        ; (the test build drops nothing)
%else
%ifdef MCNTVERIFY
    inc dword [rbp+L_MVU]
%endif
    jmp .lmd                        ; illegal: dropped, not counted
%endif
.lmd1:
%ifdef LMPSKIPVERIFY
    inc dword [rbp+L_LVP]           ; predicted: legal, no check
    xor [rbp+L_LVP+4], edi
    add [rbp+L_LVP+8], edi
    jmp .lmk
%else
    inc dword [rbp+L_MCNT]          ; legal, no check: counted and dropped, as .ppc would do when it comes to it
%endif
.lmd:
%ifdef STAGEVERIFY
    mov ecx, [rbp+L_NLOG]           ; test build: a dropped move counts as picked (every move of the list once)
    cmp ecx, STG_LOGN
    jae .svf16
    mov [rbp+rcx*4+L_LOG], edi
    inc dword [rbp+L_NLOG]
%endif
    jmp .lmn
.lmk:
    mov eax, [rbp+r8*4+L_SCORES]
    mov [rbp+r9*4+L_MOVES], edi
    mov [rbp+r9*4+L_SCORES], eax
    inc r9d
.lmn:
    inc r8d
    jmp .lmc
.lme:
    mov [rbp+L_N], r9d
    mov dword [rbp+r9*4+L_SCORES], 0x80000000   ; pick() reads up to 3 entries past n
    mov dword [rbp+r9*4+L_SCORES+4], 0x80000000
    mov dword [rbp+r9*4+L_SCORES+8], 0x80000000
    mov dword [rbp+r9*4+L_SCORES+12], 0x80000000
    jmp .ppcl
%endif
.ppsee:
    ; LMP / futility keep the move: now the pending SEE test (SEE_PQ 2), as it would have been made before
    cmp dword [rbp+L_SEEB], 2
    jne .nopp
    mov ecx, [rbp+L_DEPTH]
    mov r9d, [rbp+L_MCNT]
    inc r9d                     ; the move number this move gets (MCNT + 1 after the make)
    LMRD r9d                    ; ecx = lmrDepth
    imul ecx, ecx
    SEEQTH                      ; threshold = -SEE_QA * lmrDepth^2
    mov edi, [rbp+L_MV]
    call see_ge
    mov dword [rbp+L_SEEB], 0
    test eax, eax
    jnz .nopp
    mov dword [rbp+L_SEEB], 1   ; losing exchange: dropped after the check test (pp_ok below, or the make)
    jmp .ppc
.ppcl:
    mov dword [rbp+L_SEEB], 0   ; LMP / futility drop the move: its SEE does not matter
%else
    jg .nopp
%endif
.ppc:
    mov edi, [rbp+L_MV]
    call pp_ok
%ifdef LMPSKIPVERIFY
    mov ecx, [rbp+L_LVT]            ; test build: a move of the rest after the count was reached, dropped here one by one
    test ecx, ecx
    jz .lva9
    mov edx, [rbp+L_IDX]
    dec edx                         ; the index of the current move
    cmp edx, ecx
    jl .lva9
    mov edx, [rbp+L_MV]
    cmp eax, 1
    jne .lva1
    inc dword [rbp+L_LVA]
    xor [rbp+L_LVA+4], edx
    add [rbp+L_LVA+8], edx
    jmp .lva9
.lva1:
    test eax, eax
    jnz .lva9
    inc dword [rbp+L_LVA+12]
    xor [rbp+L_LVA+16], edx
    add [rbp+L_LVA+20], edx
.lva9:
%endif
    test eax, eax
%ifdef MCNTVERIFY
    jz .mvu
%else
    jz .mloop                   ; illegal: skipped and not counted, exactly like .illegal
%endif
    cmp eax, 1
    jne .nopp                   ; gives check (exempt from pruning) or not decided: make it
    inc dword [rbp+L_MCNT]      ; legal, no check, would be pruned: count it and go on
    jmp .mloop
%endif
.nopp:
%endif
%if SING
    ; ---- singular extension test (SING, see p1_data.asm): the first move is the TT move and nothing has been searched yet
    mov eax, [rbp+L_MV]
    cmp eax, [rbp+L_TTMV]
    jne .sex
    cmp dword [rbp+L_MCNT], 0
    jne .sex
    cmp dword [rbp+L_ROOT], 0
    jne .sex
    cmp dword [rbp+L_EXCL], 0       ; no test inside an exclusion search
    jne .sex
    cmp dword [rbp+L_INCHK], 0      ; no test at a node in check, with or without its extra ply (CHKX)
    jne .sex
    SECNT 0
    mov ecx, [rbp+L_DEPTH]
    cmp ecx, SE_MIND
    jl .sex
    SECNT 1
    test byte [rbp+L_TTB], 1        ; lower or exact bound
    jz .sex
    SECNT 2
    mov eax, [rbp+L_TTDP]
    TADD eax, 63, SE_TTD
    cmp eax, ecx
    jl .sex
    SECNT 3
    mov eax, [rbp+L_TTSC]
    cmp eax, DECB_P                 ; DECB
    jge .sex
    cmp eax, DECB_N
    jle .sex
    mov eax, [itdepth]              ; no extension from ply 2 * (iteration depth) on
    add eax, eax
    cmp [ply], eax
    jge .sex
    SECNT 4
    mov edi, [rbp+L_MV]             ; the TT move must be legal (the exclusion search would else judge a move that is never played)
    call domove
    mov [rbp+L_TMP], eax
    call undomove
    cmp dword [rbp+L_TMP], 0
    je .sex
    SECNT 5
    SEDCNT 0
%ifdef TUNE
    mov eax, [rbp+L_DEPTH]
    TUSE 62
    imul eax, [tunetab+62*4]        ; SE_M
%else
    imul eax, [rbp+L_DEPTH], SE_M
%endif
    mov edx, [rbp+L_TTSC]
    sub edx, eax
    mov [rbp+L_TMP], edx            ; singularBeta
%ifdef SESTAT
%if UNIT == 0
    mov rax, [nodes]
    mov [rbp+L_NB], rax             ; (never the root here: L_NB is free)
%endif
%endif
    mov eax, [rbp+L_MV]
    mov [sexcl], eax
%ifdef SEVERIFY
    mov rax, [hashk]
    mov [sevhk], rax
%endif
    mov edi, [rbp+L_DEPTH]
    dec edi
    shr edi, 1                      ; (depth - 1) / 2
    lea esi, [rdx-1]
    xor ecx, ecx                    ; nullok = 0: no null move, no EVALDIFF_HIST in the exclusion search
    xor r8d, r8d                    ; this node is not in check
    mov r9d, [rbp+L_CUT]
    call search
%ifdef SESTAT
%if UNIT == 0
    mov rcx, [nodes]
    sub rcx, [rbp+L_NB]
    add [sestc+9*8], rcx
%endif
%endif
    STOPTEST
    jne .ret0
    cmp eax, [rbp+L_TMP]
    jge .senot
    SECNT 6                         ; every other move failed low: singular
    SEDCNT 1
%if SING == 2
    mov dword [rbp+L_SEXT], 1
%if SE_DBL
    cmp dword [rbp+L_PV], 0
    jne .sex
    TADD eax, 92, SE_DBL
    cmp eax, [rbp+L_TMP]
    jge .sex                        ; not more than SE_DBL below singularBeta
    mov ecx, [ply]
    cmp dword [dexts+rcx*4+4], SE_DBLN
    jge .sex
    mov dword [rbp+L_SEXT], 2
%endif
%endif
    jmp .sex
.senot:
    mov eax, [rbp+L_TMP]
    cmp eax, [rbp+L_BETA]
    jl .se0
    SECNT 7                         ; another move reaches singularBeta >= beta: multi-cut
    SEDCNT 2
%if SING == 2 && SE_MC
%ifdef PCVERIFY
    cmp dword [rbp+L_PCW], 0        ; test build: a would-be ProbCut node that the multi-cut cuts: confirmed (singularBeta >= beta)
    je .pcvm
    PCCNT 4
.pcvm:
%endif
    jmp .retv                       ; eax = singularBeta
%endif
    jmp .sex
.se0:
    SECNT 8
%if SING == 2 && NEG_EXT
    mov eax, [rbp+L_TTSC]           ; negative extension: the TT move is not singular and the node did not cut
    cmp eax, [rbp+L_BETA]
    jge .sneg                       ; ttScore >= beta: other moves are about as good, the TT move gets one ply less
%if NEG_EXT == 2
    cmp dword [rbp+L_CUT], 0
    jne .sneg                       ; expected cut node: the same
%endif
    jmp .sex
.sneg:
    mov dword [rbp+L_SEXT], -1      ; the TT move is the first legal move: consumed at its depth below, never by another move
%endif
.sex:
%endif
%if CONTHIST
    mov edi, [rbp+L_MV]             ; chp[ply + 2] = row of this move (the children order their quiet moves with it)
    call ch_row
    mov ecx, [ply]
    mov [chp+rcx*8+16], rax
%if CORR_CC
    call cc_pf
%endif
%endif
%if B2_TTH || B2_PRM
    mov ecx, [ply]
    mov eax, [rbp+L_MV]
    mov [b2mv+rcx*4+8], eax
    xor eax, eax
    cmp dword [rbp+L_TTMV], 0
    setne al
    add eax, eax
    or eax, [rbp+L_ISQ]
    mov [b2q+rcx*4+8], eax          ; bit 0 quiet, bit 1 this node has a TT move
%endif
%ifdef SEVERIFY
    mov eax, [rbp+L_EXCL]           ; test build: the excluded move is never made by the exclusion search
    test eax, eax
    jz .sev9
    cmp eax, [rbp+L_MV]
    je .sevf9
.sev9:
%endif
%if EVPRE
    cmp dword [rbp+L_INCHK], 0
    je .evp0
    mov edi, [rbp+L_MV]
    call ev_ok                      ; a node in check: most of the pseudo-legal moves are illegal, dropped here without make and unmake
%ifdef EVPREVERIFY
    push rax                        ; test build: make it anyway and compare
%else
    test eax, eax
%ifdef MCNTVERIFY
    jz .mvu
%else
    jz .mloop                       ; exactly what .illegal does after the make
%endif
%endif
.evp0:
%endif
    mov edi, [rbp+L_MV]
    call domove
%if EVPRE
%ifdef EVPREVERIFY
    cmp dword [rbp+L_INCHK], 0
    je .evv0
    pop rcx
    cmp ecx, 2
    je .evv0                        ; not decided (en passant, castling)
    xor edx, edx
    test eax, eax
    setnz dl                        ; 1 = the make says legal
    cmp ecx, edx
    jne .evfail                     ; ev_ok and the make disagree
.evv0:
%endif
%endif
%ifdef PPVERIFY
    mov [rbp+L_PPL], eax
    mov ecx, [rbp+L_PPR]
    cmp ecx, 3
    je .ppvd
    test eax, eax
    jnz .ppv1
    test ecx, ecx               ; make says illegal
    jnz .ppfail
    jmp .ppvd
.ppv1:
    call in_check
    inc eax                     ; 1 = legal / no check, 2 = legal / check
    cmp eax, [rbp+L_PPR]
    jne .ppfail
.ppvd:
    mov eax, [rbp+L_PPL]
%endif
    test eax, eax
    jz .illegal
    inc dword [rbp+L_MCNT]
%if B2_TTH || B2_PRM
    mov ecx, [ply]                  ; (the ply is not raised yet: the child at ply + 1 reads it at [its ply + 1])
    mov eax, [rbp+L_MCNT]
    mov [b2mc+rcx*4+8], eax
%endif
    cmp dword [rbp+L_ROOT], 0
    je .nocm
    mov edi, [rbp+L_MV]             ; root: "info depth d currmove m currmovenumber n" after 3 s
    mov esi, [rbp+L_MCNT]
    call print_currmove
.nocm:
    call in_check
    mov [rbp+L_GIVES], eax
%if SEE_PQ
%if SEEQDEF
    cmp dword [rbp+L_SEEB], 1       ; 1 = losing exchange (2, a test never made, does not prune)
    jne .noseeb
%else
    cmp dword [rbp+L_SEEB], 0
    je .noseeb
%endif
    cmp dword [rbp+L_GIVES], 0
    jne .noseeb
    jmp .prune
.noseeb:
%endif
    ; ---- pruning of late quiet moves
    cmp dword [rbp+L_ISQ], 0
    je .nopr
    NOPRUNE .nopr
    cmp dword [rbp+L_INCHK], 0
    jne .nopr
    cmp dword [rbp+L_GIVES], 0
    jne .nopr
    cmp dword [rbp+L_MCNT], 1
    jle .nopr
%if SYZYGY
    DECB_CMPM [rbp+L_BEST], tb_decbn ; every move so far loses a decided result: no pruning
%else
    cmp dword [rbp+L_BEST], -MATEB  ; DECB (SYZYGY 0)
%endif
    jle .nopr
%if CONTHIST && CHP_LD
    CHLOW 0, 1, .chlk
    jmp .prune
.chlk:
%endif
    mov ecx, [rbp+L_DEPTH]
    TCMP ecx, 74, PR_MAXD
    jg .nopr
    LMPLIM                          ; late move count
    cmp [rbp+L_MCNT], eax
    jg .prune
%if CONTHIST && CH_PRUNE
    LOADT eax, 61, CH_PD            ; continuation-history pruning: the move is made, [ply] is still this node's ply
    cmp ecx, eax
    jg .chp0
    mov eax, [rbp+L_IDX]
    cmp dword [rbp+rax*4+L_SCORES-4], ORD_QBAND
    jg .chp0                        ; killer
    mov eax, [rbp+L_MV]
    shr eax, 7
    and eax, 127                    ; to: the moved piece stands there now (a quiet move is no promotion)
    movzx edx, byte [board+rax]
    movzx edx, word [ch_pofs+rdx*2]
    mov r8d, eax
    and r8d, 7
    add eax, r8d
    shr eax, 1
    add edx, eax                    ; entry index
    mov eax, [ply]
    mov r8, [chp+rax*8+8]
    movsx r9d, word [r8+rdx*2]
    mov r8, [chp+rax*8]
    movsx eax, word [r8+rdx*2]
    add r9d, eax                    ; row(ply - 1) + row(ply - 2)
    HSCNT 0
    HSB7 r9d
    LOADT eax, 60, CH_PM
    imul eax, ecx
    neg eax
    cmp r9d, eax
%ifdef HSTAT
    jge .chp0
    HSCNT 1
    jmp .prune
%else
    jl .prune
%endif
.chp0:
    mov ecx, [rbp+L_DEPTH]
%endif
%if FUT_LMRD
    mov r9d, [rbp+L_MCNT]
    LMRD r9d
%else
    cmp ecx, 4
    jg .nopr
%endif
    FUTM
    cmp edx, [rbp+L_ALPHA]
    jle .prune
    jmp .nopr
.prune:
    call undomove
    jmp .mloop
.nopr:
%if TM_EFFORT && HELPER == 0
    cmp dword [rbp+L_ROOT], 0
    je .nonb
    mov rax, [nodes]
    mov [rbp+L_NB], rax             ; root move: nodes before its search (the best move's share of the iteration, TM_EFFORT)
.nonb:
%endif
%if CHKX
    ; CHKX: the move gives check; decide whether the child gets the extra ply of a node in check (L_GIVES 1) or not (2)
    cmp dword [rbp+L_GIVES], 0
    je .cxd
%if CHKX == 1
    mov edi, [rbp+L_MV]
    call disc_chk                   ; another piece gives the check: extended
%ifdef CHKXVERIFY
    ; test build: the same question on the mailbox, the destination held by a code that is no piece (it blocks, but attacks nothing)
%ifdef WIN
%error "CHKXVERIFY is a Linux test build"
%endif
    mov [rbp+L_TMP], eax
    mov eax, [rbp+L_MV]
    shr eax, 7
    and eax, 127
    movzx ecx, byte [board+rax]
    push rax
    push rcx
    mov byte [board+rax], 7
    mov esi, [stm]
    mov eax, esi
    shr eax, 1
    mov edi, [ksq+rax]
    xor esi, 8
    call attacked_88
    mov edx, eax
    pop rcx
    pop rax
    mov [board+rax], cl
    mov eax, [rbp+L_TMP]
    cmp eax, edx
    je .cxv
    mov eax, 231                    ; exit_group
    mov edi, 28                     ; disc_chk and the mailbox disagree
    syscall
.cxv:
%endif
    test eax, eax
    jnz .cxd
    call undomove                   ; see_ge needs the board before the move
    mov edi, [rbp+L_MV]
    xor esi, esi
    call see_ge
    mov [rbp+L_TMP], eax
    mov edi, [rbp+L_MV]
    call domove
    cmp dword [rbp+L_TMP], 0
    jne .cxd
%else
    cmp dword [rbp+L_DEPTH], CHKX_D
    jg .cxd
%endif
    mov dword [rbp+L_GIVES], 2
.cxd:
%endif
    mov eax, [rbp+L_DEPTH]
    dec eax
%if SING == 2
%if SE_DBL
    mov ecx, [ply]                  ; double extensions on the path to the child
    mov edx, [dexts+rcx*4+4]
    cmp dword [rbp+L_SEXT], 2
    jne .nodx
    inc edx
.nodx:
    mov [dexts+rcx*4+8], edx
%endif
    add eax, [rbp+L_SEXT]           ; TT move: +1 or +2 singular, -1 negative extension (only the first move can have it)
    mov dword [rbp+L_SEXT], 0
%endif
    mov [rbp+L_NEWD], eax
    inc dword [ply]
%if CHK_EXT
    cmp dword [rbp+L_GIVES], 0
    je .noce
    mov eax, [ply]              ; guard against check chains: no extra ply from ply 2 * (iteration depth) on
    mov ecx, [itdepth]
    add ecx, ecx
    cmp eax, ecx
    jge .noce
%if CHK_EXT == 1
    mov edi, [rbp+L_MV]         ; safe check only: the destination square must not be attacked by the side that is now in check
    shr edi, 7
    and edi, 127
    mov esi, [stm]
    call attacked
    test eax, eax
    jnz .noce
%endif
    inc dword [rbp+L_NEWD]
.noce:
%endif
    cmp dword [rbp+L_MCNT], 1
    je .full
    xor r13d, r13d
    cmp dword [rbp+L_DEPTH], 3
    jl .nored
    cmp dword [rbp+L_MCNT], LMR_MINM
    jl .nored
%if LMR_BADCAP
    cmp dword [rbp+L_ISQ], 0
    jne .lmrq
    mov ecx, [rbp+L_IDX]            ; a capture is reduced only if SEE sorted it behind the quiet moves (score <= ORD_BADLIM)
    cmp dword [rbp+rcx*4+L_SCORES-4], ORD_BADLIM
    jg .nored
.lmrq:
%else
    cmp dword [rbp+L_ISQ], 0
%if CAPHIST && CAP_LMR
    je .caplmr
%else
    je .nored
%endif
%endif
    cmp dword [rbp+L_INCHK], 0
    jne .nored
    cmp dword [rbp+L_GIVES], 0
    jne .nored
    mov eax, [rbp+L_DEPTH]
    cmp eax, 63
    jle .d1
    mov eax, 63
.d1:mov ecx, [rbp+L_MCNT]
    cmp ecx, 63
    jle .m1b
    mov ecx, 63
.m1b:
    shl eax, 6
    add eax, ecx
    movzx r13d, byte [lmrtab+rax]
    cmp dword [rbp+L_PV], 0
    je .p1
    dec r13d
.p1:mov eax, [rbp+L_MV]
    mov ecx, [ply]
    cmp eax, [killers+rcx*8-8]  ; killers of this node (ply was incremented)
    je .kill
    cmp eax, [killers+rcx*8-4]
    jne .p1b
.kill:
    dec r13d
.p1b:
%if LMR_CUT
    cmp dword [rbp+L_CUT], 0        ; cut node: the move is expected to fail low, search it shallower
    je .lcut
    LOADT edx, 6, LMR_CUTP
    add r13d, edx
.lcut:
%endif
%if LMR_IMPR
    cmp dword [rbp+L_IMPR], 0
    jne .limp
    inc r13d                        ; not improving: reduce more
%if LMR_IMPR == 2
    jmp .limpd
.limp:
    dec r13d                        ; improving: reduce less
.limpd:
%else
.limp:
%endif
%endif
%if LMR_HIST
    mov ecx, [rbp+L_IDX]            ; the score pick() left behind: only a quiet move ordered by its history lies within +-ORD_QBAND
    mov eax, [rbp+rcx*4+L_SCORES-4]
%if CONTHIST
    cmp eax, ORD_QBAND              ; a quiet move ordered by its history (killers / TT move above, under-promotions and bad captures below)
    jg .lh0
    cmp eax, -ORD_QBAND
    jl .lh0
%if CH_LMR
    LOADT edx, 59, LMR_HTC
%else
%if QT_HIST
    mov ecx, [rbp+L_MV]             ; histtab only: the move is made, the side that made it is the one not to move; the attack set of this
    mov edx, ecx                    ; node is the one score_moves took for the move (cache of ply - 1)
    and ecx, 127
    shr edx, 7
    and edx, 127
    mov eax, [ply]
    lea r10d, [rax-1]               ; this node's ply
    mov r8, [qtm+r10*8]
%ifdef QTVERIFY
    mov r9, [qtk+r10*8]
    mov eax, [gply]
    shl eax, 5
    cmp r9, [ustack+rax-32]         ; the key of this node
    je .qtl
    mov eax, 231                    ; exit_group
    mov edi, 33
    syscall
.qtl:
%endif
    mov eax, [stm]
    xor eax, 8
    shl eax, 11
    QTIDX r8, rcx, rdx, rax, r9
%else
    mov ecx, [rbp+L_MV]             ; histtab only: the move is made, the side that made it is the one not to move
    mov eax, ecx
    and eax, 127
    shl eax, 7
    shr ecx, 7
    and ecx, 127
    add eax, ecx
    mov ecx, [stm]
    xor ecx, 8
    shl ecx, 11
    add eax, ecx
%endif
    movsx eax, word [histtab+rax*2]
    LOADT edx, 7, LMR_HT
%endif
%else
    cmp eax, ORD_QBAND
    jg .lh0
    cmp eax, -ORD_QBAND
    jl .lh0
    LOADT edx, 7, LMR_HT
%endif
    HSCNT 9
    HSB6 eax
    cmp eax, edx
    jle .lhn
    HSCNT 10
    dec r13d
    jmp .lh0
.lhn:
    neg edx
    cmp eax, edx
    jge .lh0
    HSCNT 11
    inc r13d
.lh0:
%endif
%if LMR_TTC
    cmp dword [rbp+L_TTCAP], 0      ; capture / queen promotion TT move: the quiet moves are less likely to be best
    je .ltc
    inc r13d
.ltc:
%endif
    test r13d, r13d
    jns .p2
    xor r13d, r13d
%if CAPHIST && CAP_LMR
    jmp .p2
.caplmr:                            ; CAP_LMR: a late capture with a capture history below CAP_LMRT is searched one ply shallower
    cmp dword [rbp+L_INCHK], 0
    jne .nored
    cmp dword [rbp+L_GIVES], 0
    jne .nored
    cmp dword [rbp+L_CAPH], CAP_LMRT
    jge .nored
    mov r13d, 1
%endif
.p2:mov eax, [rbp+L_NEWD]
    dec eax
    cmp r13d, eax
    jle .nored
    mov r13d, eax
.nored:
    mov [rbp+L_R], r13d
    mov edi, [rbp+L_NEWD]
    sub edi, r13d
    mov esi, [rbp+L_ALPHA]
    neg esi
    mov edx, esi
    dec esi
    mov ecx, 1
    mov r8d, [rbp+L_GIVES]
    mov r9d, [rbp+L_CUT]            ; cutNode of the child: !cutNode, but a reduced search is always a cut-node search
    xor r9d, 1
    test r13d, r13d
    jz .cn1
    mov r9d, 1
.cn1:
    call search
    neg eax
    mov [rbp+L_SC], eax
    cmp eax, [rbp+L_ALPHA]
    jle .childdone
    cmp dword [rbp+L_R], 0
    je .pvchk
    mov edi, [rbp+L_NEWD]
%if LMR_RES
    mov ecx, [rbp+L_BEST]           ; deeper / shallower re-search: the reduced search beat the best score by a lot -> search one ply deeper;
    LOADT edx, 10, LMR_DEEPM        ; it barely beat it -> one ply shallower than the full depth (and no re-search if that is the reduced depth)
    lea edx, [rdx+rdi*2]
    add edx, ecx
    cmp eax, edx
    jg .resdeep
    LOADT edx, 11, LMR_SHALM
    add ecx, edx
    cmp eax, ecx
    jge .resdo
    dec edi
    mov edx, [rbp+L_NEWD]
    sub edx, [rbp+L_R]
    cmp edi, edx
    jle .pvchk                      ; shallower than (or equal to) the reduced search: keep its score
    jmp .resdo
.resdeep:
    inc edi
.resdo:
%endif
    mov esi, [rbp+L_ALPHA]
    neg esi
    mov edx, esi
    dec esi
    mov ecx, 1
    mov r8d, [rbp+L_GIVES]
    mov r9d, [rbp+L_CUT]            ; re-search at full depth: !cutNode
    xor r9d, 1
    call search
    neg eax
    mov [rbp+L_SC], eax
    cmp eax, [rbp+L_ALPHA]
    jle .childdone
.pvchk:
    cmp eax, [rbp+L_BETA]
    jge .childdone
.full:
    mov edi, [rbp+L_NEWD]
    mov esi, [rbp+L_BETA]
    neg esi
    mov edx, [rbp+L_ALPHA]
    neg edx
    mov ecx, 1
    mov r8d, [rbp+L_GIVES]
    mov r9d, [rbp+L_CUT]            ; first move of a non-PV node: !cutNode; every PV search is a PV node (cutNode 0)
    xor r9d, 1
    cmp dword [rbp+L_PV], 0
    jne .fpv
    jmp .fcn
.fpv:
    xor r9d, r9d
.fcn:
    call search
    neg eax
    mov [rbp+L_SC], eax
.childdone:
    dec dword [ply]
    call undomove
    STOPTEST
    jne .ret0
%if TM_EFFORT == 2 && HELPER == 0
    cmp dword [rbp+L_ROOT], 0
    je .noefs
    mov ecx, [rbp+L_MV]             ; root move: add the nodes of its search to its sum
    mov eax, [effn]
    mov [effmv+rax*4], ecx          ; the search below always ends here
    xor edx, edx
.efs:
    cmp [effmv+rdx*4], ecx
    je .eff
    inc edx
    jmp .efs
.eff:
    cmp edx, eax
    jb .efa
    inc dword [effn]                ; a new move
    mov qword [effnd+rdx*8], 0
.efa:
    mov rax, [nodes]
    sub rax, [rbp+L_NB]
    add [effnd+rdx*8], rax
.noefs:
%endif
    mov eax, [rbp+L_SC]
    cmp eax, [rbp+L_BEST]
    jle .nobest
    mov [rbp+L_BEST], eax
    cmp eax, [rbp+L_ALPHA]
    jle .nobest
    mov ecx, [rbp+L_MV]
    mov [rbp+L_BESTMV], ecx
%if TM_EFFORT == 1 && HELPER == 0
    cmp dword [rbp+L_ROOT], 0
    je .noeff
    mov rdx, [nodes]
    sub rdx, [rbp+L_NB]
    mov [S_ROOTEFF], rdx            ; nodes the new best root move cost (TM_EFFORT)
.noeff:
%endif
    mov [rbp+L_ALPHA], eax
    cmp dword [rbp+L_PV], 0         ; principal variation: only PV nodes (and the root) keep a line
    jne .pvu
    cmp dword [rbp+L_ROOT], 0
    je .nroot2
.pvu:
    call pv_update                  ; keeps eax, ecx
    cmp dword [rbp+L_ROOT], 0
    je .nroot2
    mov [rootbest], ecx
    mov [rootscore], eax
    call pv_saveroot                ; keeps eax, ecx: rpv always belongs to rootbest
.nroot2:
    cmp eax, [rbp+L_BETA]
    jge .cutoff
.nobest:
    cmp dword [rbp+L_ISQ], 0
%if CAPHIST
    je .ncap
%else
    je .mloop
%endif
    mov ecx, [rbp+L_NQ]
    cmp ecx, 64
    jge .mloop
    mov eax, [rbp+L_MV]
    mov [rbp+rcx*4+L_QUIETS], eax
    inc ecx
    mov [rbp+L_NQ], ecx
    jmp .mloop
%if CAPHIST
.ncap:
    mov ecx, [rbp+L_NCAP]           ; a capture (or a promotion: cap_update skips what has no entry) searched without a cutoff
    cmp ecx, 16
    jge .mloop
    mov eax, [rbp+L_MV]
    mov [rbp+rcx*4+L_CAPS], eax
    inc ecx
    mov [rbp+L_NCAP], ecx
    jmp .mloop
%endif
.illegal:
    call undomove
%ifdef MCNTVERIFY
.mvu:
    inc dword [rbp+L_MVU]           ; test build: an illegal move skipped without counting
    jmp .mloop
.mvs:                               ; test build: a move skipped without counting before its legality is known: the make tells
    mov edi, [rbp+L_MV]
    call domove
    push rax
    push rax
    call undomove
    pop rax
    pop rax
    test eax, eax
    jz .mvu
    inc dword [rbp+L_MVL]
%endif
    jmp .mloop
%ifdef EVPREVERIFY
.evfail:
%ifdef WIN
%error "EVPREVERIFY is a Linux test build"
%endif
    mov eax, 231
    mov edi, 25
    syscall
%endif
%ifdef INCHKVERIFY
.icfail:
    mov eax, 231
    mov edi, 4
    syscall
%endif
%ifdef CUTVERIFY
.cutfail:
%ifdef WIN
%error "CUTVERIFY is a Linux test build"
%endif
    mov eax, 231                ; exit_group
    mov edi, 7
    syscall
%endif
%ifdef PPVERIFY
.ppfail:                        ; pp_ok and make / in_check disagree: exit code 3 (tests/t_ppverify.py)
%ifdef WIN
%error "PPVERIFY is a Linux test build"
%endif
    mov eax, 231                ; exit_group
    mov edi, 3
    syscall
%endif
.cutoff:
%if B2_PRM
    mov ecx, [ply]                  ; the parent's early quiet move (its first, or its second after a TT move) is refuted: continuation malus
    mov edi, [b2mv+rcx*4+4]
    test edi, edi
    jz .prm0
    movzx eax, byte [b2q+rcx*4+4]
    test eax, 1
    jz .prm0
    shr eax, 1
    inc eax
    cmp eax, [b2mc+rcx*4+4]
    jne .prm0
    B2CB
%ifdef TUNE
    TUSE 86
    imul eax, [tunetab+86*4]        ; the malus: continuation bonus * B2_PRMS / 8
    mov esi, eax
%else
    imul esi, eax, B2_PRMS          ; the malus: continuation bonus * B2_PRMS / 8
%endif
    sar esi, 3
    neg esi
    dec dword [ply]
    call ch_update_to
    inc dword [ply]
.prm0:
%endif
%ifdef ORDSTAT
    ORDREC
    ORDCAP
%endif
    cmp dword [rbp+L_ISQ], 0
%if CAPHIST
    je .capcut
%else
    je .store
%endif
    mov eax, [ply]
    lea rdx, [killers+rax*8]
    mov ecx, [rbp+L_MV]
    cmp [rdx], ecx
    je .k1
    mov esi, [rdx]
    mov [rdx+4], esi
    mov [rdx], ecx
.k1:mov eax, [rbp+L_DEPTH]
    imul eax, eax
%ifdef TUNE
    TUSE 67
    imul eax, [tunetab+67*4]        ; quiet history bonus: T67 * depth^2 (HIST_BA), at most T68 (HIST_BMAX)
%else
    imul eax, eax, HIST_BA
%endif
    TCMP eax, 68, HIST_BMAX
    jle .b1
    LOADT eax, 68, HIST_BMAX
.b1:mov [rbp+L_BONUS], eax
    mov edi, [rbp+L_MV]
    mov esi, eax
%if PAWN_HIST
    call ph_update                  ; (keeps esi, edi)
%endif
    call hist_update
%if CONTHIST
%if CH_BL
%ifdef TUNE
    mov eax, [rbp+L_DEPTH]
    TUSE 65
    imul eax, [tunetab+65*4]        ; continuation bonus: linear in depth (T65 CH_BA, T66 CH_BMAX)
%else
    imul eax, [rbp+L_DEPTH], CH_BA  ; continuation bonus: linear in depth
%endif
    TCMP eax, 66, CH_BMAX
    jle .cb1
    LOADT eax, 66, CH_BMAX
.cb1:mov [rbp+L_TMP2], eax
%else
    mov eax, [rbp+L_BONUS]
    mov [rbp+L_TMP2], eax
%endif
    mov edi, [rbp+L_MV]
    mov esi, [rbp+L_TMP2]
    call ch_update
%endif
    xor ebx, ebx
.mal:
    cmp ebx, [rbp+L_NQ]
%if CAPHIST
    jge .capmal
%else
    jge .store
%endif
    mov edi, [rbp+rbx*4+L_QUIETS]
    mov esi, [rbp+L_BONUS]
    SHARE esi, 93, HIST_MAL
    neg esi
%if PAWN_HIST
    call ph_update
%endif
    call hist_update
%if CONTHIST
    mov edi, [rbp+rbx*4+L_QUIETS]
    mov esi, [rbp+L_TMP2]
    SHARE esi, 94, CH_MAL
    neg esi
    call ch_update
%endif
    inc ebx
    jmp .mal
%if CAPHIST
.capcut:                            ; a capture / promotion cut: its bonus, then the malus of the captures searched before it
    mov edi, [rbp+L_MV]
%ifdef TUNE
    mov esi, [rbp+L_DEPTH]
    TUSE 69
    imul esi, [tunetab+69*4]        ; capture history bonus: T69 CAP_BA per ply, at most T70 CAP_BMAX
%else
    imul esi, [rbp+L_DEPTH], CAP_BA
%endif
    TCMP esi, 70, CAP_BMAX
    jle .cc1
    LOADT esi, 70, CAP_BMAX
.cc1:call cap_update
.capmal:                            ; (also after a quiet cutoff)
%ifdef TUNE
    mov eax, [rbp+L_DEPTH]
    TUSE 69
    imul eax, [tunetab+69*4]        ; capture history bonus: T69 CAP_BA per ply, at most T70 CAP_BMAX
%else
    imul eax, [rbp+L_DEPTH], CAP_BA
%endif
    TCMP eax, 70, CAP_BMAX
    jle .cc2
    LOADT eax, 70, CAP_BMAX
.cc2:
    SHARE eax, 95, CAP_MAL
    neg eax
    mov [rbp+L_TMP], eax
    xor ebx, ebx
.cml:
    cmp ebx, [rbp+L_NCAP]
    jge .store
    mov edi, [rbp+rbx*4+L_CAPS]
    mov esi, [rbp+L_TMP]
    call cap_update
    inc ebx
    jmp .cml
%endif
%if TTFIRST
.tfgen:                             ; TTFIRST: the TT move was searched and did not cut (or was illegal): the other moves, from here on as at any node
    mov dword [rbp+L_LAZY], 0
%ifdef TTFEAGER
    lea rsi, [rbp+L_BAKM]           ; test build: the list and the scores of the start of the node
    lea rdi, [rbp+L_MOVES]
    mov ecx, 256
    rep movsd
    lea rsi, [rbp+L_BAKS]
    lea rdi, [rbp+L_SCORES]
    mov ecx, 256
    rep movsd
    mov eax, [rbp+L_BAKN]
    mov [rbp+L_N], eax
%else
    lea rdi, [rbp+L_MOVES]
    xor esi, esi
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    mov [rbp+L_N], eax
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    mov edx, [rbp+L_N]
    mov ecx, [rbp+L_TTMV]
    call score_moves
%endif
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    xor edx, edx
    mov ecx, [rbp+L_N]
    call pick                       ; the TT move (ORD_TT, the unique maximum) goes to index 0: the same permutation as at a node that picks it first
    mov dword [rbp+L_IDX], 1
    jmp .mloop
%ifdef TTFVERIFY
.tfvf12:
%ifdef WIN
%error "TTFVERIFY is a Linux test build"
%endif
    mov eax, 231                    ; exit_group
    mov edi, 12
    syscall
.tfvf13:
    mov eax, 231
    mov edi, 13
    syscall
%endif
%endif
%if STAGED
    ; ---- STAGED (see p1_data.asm): the next stage, when the list of the current one is used up without a cutoff
.stg2:                              ; good captures and queen promotions
    mov dword [rbp+L_LAZY], 0
    mov dword [rbp+L_STG], 2
    lea rdi, [rbp+L_MOVES]
    mov esi, 1
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    mov [rbp+L_N], eax
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    mov edx, eax
    mov ecx, [rbp+L_TTMV]
    call score_moves
    mov r9d, [rbp+L_TTMV]           ; r9d = the TT move when stage 1 searched it (moves are never 0)
    cmp dword [rbp+L_TTDONE], 0
    jne .s2a
    xor r9d, r9d
.s2a:
    mov r10d, [rbp+L_N]
    xor ecx, ecx                    ; read index
    xor edx, edx                    ; write index: the list keeps the good ones, in their order
.s2l:
    cmp ecx, r10d
    jge .s2e
    mov eax, [rbp+rcx*4+L_MOVES]
    cmp eax, r9d
    je .s2n                         ; the TT move: searched in stage 1
    mov r8d, [rbp+rcx*4+L_SCORES]
    cmp r8d, ORD_KILL1
    jl .s2n                         ; behind the killers (a capture that loses material): stage 4 generates and scores it again
    cmp edx, STG_MAXG
    jae .stgfull
    mov [rbp+rdx*4+L_MOVES], eax
    mov [rbp+rdx*4+L_SCORES], r8d
    inc edx
.s2n:
    inc ecx
    jmp .s2l
.s2e:
    mov [rbp+L_N], edx
    ; stable insertion sort by score, highest first: equal scores keep gen's order, as at a node that picks the captures out of the full list
    ; (there the move that pick() swaps away is nearly always a quiet move; here it would be another capture)
    mov ecx, 1
.s2o:
    cmp ecx, edx
    jge .s2z
    mov eax, [rbp+rcx*4+L_MOVES]
    mov r8d, [rbp+rcx*4+L_SCORES]
    mov r9d, ecx
.s2i:
    test r9d, r9d
    jz .s2p
    cmp [rbp+r9*4+L_SCORES-4], r8d
    jge .s2p                        ; >= : an equal score stays in front
    mov r10d, [rbp+r9*4+L_MOVES-4]
    mov [rbp+r9*4+L_MOVES], r10d
    mov r10d, [rbp+r9*4+L_SCORES-4]
    mov [rbp+r9*4+L_SCORES], r10d
    dec r9d
    jmp .s2i
.s2p:
    mov [rbp+r9*4+L_MOVES], eax
    mov [rbp+r9*4+L_SCORES], r8d
    inc ecx
    jmp .s2o
.s2z:
    mov dword [rbp+rdx*4+L_SCORES], 0x80000000     ; pick() reads up to 3 entries past n
    mov dword [rbp+rdx*4+L_SCORES+4], 0x80000000
    mov dword [rbp+rdx*4+L_SCORES+8], 0x80000000
    mov dword [rbp+rdx*4+L_SCORES+12], 0x80000000
    mov dword [rbp+L_IDX], 0
    jmp .mloop
.stg3:                              ; killers: the scores score_moves gives them (killer 1 before killer 2)
    mov dword [rbp+L_STG], 3
    mov dword [rbp+L_N], 0
    mov eax, [rbp+L_K1]             ; killer 1 a castling move (tt_pseudo cannot accept it): both killers wait for stage 4, where they keep
    mov ecx, eax                    ; their order (killer 2 first would change it)
    and ecx, 127
    movzx edx, byte [board+rcx]
    and edx, 7
    cmp edx, 6
    jne .s3k
    shr eax, 7
    and eax, 127
    sub eax, ecx
    cmp eax, 2
    je .stg4
    cmp eax, -2
    je .stg4
.s3k:
    mov edi, [rbp+L_K1]
    mov esi, [rbp+L_TTMV]
    call stg_kok
    test eax, eax
    jz .s3b
    mov eax, [rbp+L_K1]
    mov [rbp+L_MOVES], eax
    mov dword [rbp+L_SCORES], ORD_KILL1
    mov dword [rbp+L_N], 1
.s3b:
    mov edi, [rbp+L_K2]
    mov esi, [rbp+L_TTMV]
    call stg_kok
    test eax, eax
    jz .s3c
    mov eax, [rbp+L_K2]
    mov ecx, [rbp+L_N]
    test ecx, ecx
    jz .s3d
    cmp eax, [rbp+L_MOVES]          ; the same move twice in the killer slots is searched once
    je .s3c
.s3d:
    mov [rbp+rcx*4+L_MOVES], eax
    mov dword [rbp+rcx*4+L_SCORES], ORD_KILL2
    inc dword [rbp+L_N]
.s3c:
    mov edx, [rbp+L_N]
    test edx, edx
    jz .stg4
    mov dword [rbp+rdx*4+L_SCORES], 0x80000000
    mov dword [rbp+rdx*4+L_SCORES+4], 0x80000000
    mov dword [rbp+rdx*4+L_SCORES+8], 0x80000000
    mov dword [rbp+rdx*4+L_SCORES+12], 0x80000000
    mov dword [rbp+L_IDX], 0
    jmp .mloop
.stg4:                              ; the rest: the full list, with the picks of stages 1 .. 3 swapped to its front as pick() would have done
    mov dword [rbp+L_STG], 4
    lea rdi, [rbp+L_MOVES]
    xor esi, esi
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    mov [rbp+L_N], eax
    mov r10d, eax
    xor r8d, r8d                    ; j: the j-th pick goes to index j (the same permutation as at a node that picks from the full list)
.s4j:
    cmp r8d, [rbp+L_NPK]
    jge .s4e
    mov eax, [rbp+r8*4+L_PK]
    mov ecx, r8d
.s4f:
    cmp ecx, r10d
    jge .s4x                        ; (not in the list: cannot happen, tt_pseudo is sound)
    cmp [rbp+rcx*4+L_MOVES], eax
    je .s4s
    inc ecx
    jmp .s4f
.s4s:
    mov edx, [rbp+r8*4+L_MOVES]
    mov [rbp+rcx*4+L_MOVES], edx
    mov [rbp+r8*4+L_MOVES], eax
    inc r8d
    jmp .s4j
.s4x:
    mov [rbp+L_NPK], r8d            ; keep the picks found so far; the rest of the list is searched
.s4e:
    mov eax, [rbp+L_NPK]
    mov [rbp+L_IDX], eax
    lea rdi, [rbp+rax*4+L_MOVES]
    lea rsi, [rbp+rax*4+L_SCORES]
    mov edx, [rbp+L_N]
    sub edx, eax
    mov ecx, [rbp+L_TTMV]
    call score_moves
    jmp .mloop
.stgfull:                           ; more than STG_MAXG good captures (not seen in games): everything at once, as with TTFIRST alone
    mov dword [rbp+L_STG], 4
    lea rdi, [rbp+L_MOVES]
    xor esi, esi
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    mov [rbp+L_N], eax
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    mov edx, eax
    mov ecx, [rbp+L_TTMV]
    call score_moves
    mov dword [rbp+L_IDX], 0
    cmp dword [rbp+L_TTDONE], 0
    je .mloop
    lea rdi, [rbp+L_MOVES]
    lea rsi, [rbp+L_SCORES]
    xor edx, edx
    mov ecx, [rbp+L_N]
    call pick                       ; the TT move to index 0 (searched in stage 1)
    mov dword [rbp+L_IDX], 1
    jmp .mloop
%ifdef MCNTVERIFY
.mvf:
    mov eax, 231                    ; exit_group(27): count + skipped without counting != the moves of the list
    mov edi, 27
    syscall
%endif
%ifdef LMPSKIPVERIFY
.lvf:
    mov eax, 231                    ; exit_group(26): LMPSKIP would have dropped other moves than the pruning drops one by one
    mov edi, 26
    syscall
%endif
%ifdef STAGEVERIFY
.svf15:
    mov eax, 231                    ; exit_group
    mov edi, 15
    syscall
.svf16:
    mov eax, 231
    mov edi, 16
    syscall
%endif
%endif
.mdone:
%if STAGED
    cmp dword [rbp+L_LAZY], 0
    jne .stg2
    mov eax, [rbp+L_STG]
    cmp eax, 2
    je .stg3
    cmp eax, 3
    je .stg4
%ifdef STAGEVERIFY
    cmp eax, 4                      ; test build: all four stages done without a cutoff: every move of gen's list was picked exactly once
    jne .svx
    lea rdi, [rbp+L_MOVES]
    xor esi, esi
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    mov r10d, eax
    cmp r10d, [rbp+L_NLOG]
    jne .svf16
    xor r8d, r8d
.sv1:
    cmp r8d, r10d
    jge .svx
    mov edx, [rbp+r8*4+L_MOVES]
    xor ecx, ecx
    xor r9d, r9d
.sv2:
    cmp ecx, r10d
    jge .sv3
    cmp [rbp+rcx*4+L_LOG], edx
    jne .sv4
    inc r9d
.sv4:
    inc ecx
    jmp .sv2
.sv3:
    cmp r9d, 1
    jne .svf15
    inc r8d
    jmp .sv1
.svx:
%endif
%elif TTFIRST
    cmp dword [rbp+L_LAZY], 0
    jne .tfgen
%endif
%ifdef LMPSKIPVERIFY
    cmp dword [rbp+L_LVT], 0        ; test build: the list ran out (no cutoff) after the prediction: it must match what was dropped
    je .lvx
    xor ecx, ecx
.lvc:
    mov eax, [rbp+rcx*4+L_LVP]
    cmp eax, [rbp+rcx*4+L_LVA]
    jne .lvf
    inc ecx
    cmp ecx, 6
    jl .lvc
.lvx:
%endif
%ifdef MCNTVERIFY
    cmp dword [rbp+L_ROOT], 0       ; test build: the full list ran out without a cutoff (not the root: go searchmoves)
    jne .mvx
    cmp dword [rbp+L_LAZY], 0
    jne .mvx
    mov eax, [rbp+L_STG]
    cmp eax, 4
    je .mv1
    test eax, eax
    jnz .mvx
.mv1:
    lea rdi, [rbp+L_MOVES]
    xor esi, esi
    call gen
    lea rcx, [rbp+L_MOVES]
    sub rax, rcx
    shr eax, 2
    mov [rbp+L_MVN], eax
    mov dword [rbp+L_MVG], 0
    xor ecx, ecx
.mv2:                               ; the legal moves of the list (make / unmake each)
    cmp ecx, [rbp+L_MVN]
    jge .mv3
    push rcx
    push rcx                        ; (the loop index, twice: the stack stays aligned)
    mov edi, [rbp+rcx*4+L_MOVES]
    call domove
    add [rbp+L_MVG], eax            ; 1 = legal
    call undomove
    pop rcx
    pop rcx
    inc ecx
    jmp .mv2
.mv3:
    mov ecx, [rbp+L_MCNT]
    add ecx, [rbp+L_MVL]
    cmp ecx, [rbp+L_MVG]            ; counted + legal skipped = the legal moves
    jne .mvf
    mov ecx, [rbp+L_MVN]
    sub ecx, [rbp+L_MVG]
    cmp ecx, [rbp+L_MVU]            ; illegal skipped = the illegal moves
    jne .mvf
.mvx:
%endif
    cmp dword [rbp+L_MCNT], 0
    jne .store
%if SING
    cmp dword [rbp+L_EXCL], 0       ; exclusion search without another legal move: fail low (no mate, no stalemate)
    je .mdn
    mov eax, [rbp+L_ALPHA]
    jmp .retv
.mdn:
%endif
    cmp dword [rbp+L_INCHK], 0
    je .stale
    mov eax, -MATE
    add eax, [ply]
    jmp .retv
.stale:
    xor eax, eax
    jmp .retv
.store:
    STOPTEST
    jne .ret0
%ifdef PCVERIFY
    cmp dword [rbp+L_PCW], 0        ; test build: ProbCut wanted to cut here - did the full search fail high?
    je .pcv0
    mov eax, [rbp+L_BEST]
    cmp eax, [rbp+L_BETA]
    jl .pcvf
    PCCNT 4
    jmp .pcv0
.pcvf:
    PCCNT 5
    PCDCNT 9
.pcv0:
%endif
%if SING
    cmp dword [rbp+L_EXCL], 0       ; exclusion search: neither the table nor the correction history learn from it
    je .sto
    mov eax, [rbp+L_BEST]
    jmp .retv
.sto:
%endif
%if SYZYGY
    mov eax, [rbp+L_BEST]           ; a PV node whose probe gave a loss above alpha returns no more than that loss
    cmp eax, [rbp+L_MAXV]
    jle .mxv
    mov eax, [rbp+L_MAXV]
    mov [rbp+L_BEST], eax
.mxv:
%endif
    mov eax, [rbp+L_BEST]
    mov ecx, 1
    cmp eax, [rbp+L_BETA]
    jge .fl
    mov ecx, 3
    cmp eax, [rbp+L_OALPHA]
    jg .fl
    mov ecx, 2
.fl:
%if B2_BEST
    cmp ecx, 3                      ; exact (alpha raised, no cutoff): cutoff bonus to the best move, malus to the other moves searched
    jne .b2b0
    push rax
    push rcx
    mov edi, [rbp+L_BESTMV]
    test edi, edi
    jz .b2bx
    call b2_isq
    mov [rbp+L_TMP], eax
    B2HB
    mov [rbp+L_BONUS], eax
    B2CB
    mov [rbp+L_TMP2], eax
    cmp dword [rbp+L_TMP], 0
    je .b2bc
    mov edi, [rbp+L_BESTMV]
    mov esi, [rbp+L_BONUS]
%if PAWN_HIST
    call ph_update
%endif
    call hist_update
    mov edi, [rbp+L_BESTMV]
    mov esi, [rbp+L_TMP2]
    call ch_update
    jmp .b2bm
.b2bc:
%if CAPHIST
    mov edi, [rbp+L_BESTMV]
%ifdef TUNE
    mov esi, [rbp+L_DEPTH]
    TUSE 69
    imul esi, [tunetab+69*4]
%else
    imul esi, [rbp+L_DEPTH], CAP_BA
%endif
    TCMP esi, 70, CAP_BMAX
    jle .b2b3
    LOADT esi, 70, CAP_BMAX
.b2b3:
    call cap_update
%endif
.b2bm:
%if B2_BEST == 2
    jmp .b2bx                       ; B2_BEST 2: the bonus only
%endif
    xor ebx, ebx                    ; malus to the other quiet moves searched
.b2bl:
    cmp ebx, [rbp+L_NQ]
    jge .b2bk
    mov edi, [rbp+rbx*4+L_QUIETS]
    cmp edi, [rbp+L_BESTMV]
    je .b2bn
    mov esi, [rbp+L_BONUS]
    SHARE esi, 93, HIST_MAL
    neg esi
%if PAWN_HIST
    call ph_update
%endif
    call hist_update
    mov edi, [rbp+rbx*4+L_QUIETS]
    mov esi, [rbp+L_TMP2]
    SHARE esi, 94, CH_MAL
    neg esi
    call ch_update
.b2bn:
    inc ebx
    jmp .b2bl
.b2bk:
%if CAPHIST
%ifdef TUNE
    mov eax, [rbp+L_DEPTH]
    TUSE 69
    imul eax, [tunetab+69*4]        ; and to the other captures
%else
    imul eax, [rbp+L_DEPTH], CAP_BA ; and to the other captures
%endif
    TCMP eax, 70, CAP_BMAX
    jle .b2b4
    LOADT eax, 70, CAP_BMAX
.b2b4:
    SHARE eax, 95, CAP_MAL
    neg eax
    mov [rbp+L_TMP], eax
    xor ebx, ebx
.b2bq:
    cmp ebx, [rbp+L_NCAP]
    jge .b2bx
    mov edi, [rbp+rbx*4+L_CAPS]
    cmp edi, [rbp+L_BESTMV]
    je .b2br
    mov esi, [rbp+L_TMP]
    call cap_update
.b2br:
    inc ebx
    jmp .b2bq
%endif
.b2bx:
    pop rcx
    pop rax
.b2b0:
%endif
%if EV_CORR
    push rax                        ; correction history update, all tables (see EV_CORR, CORR_X and CORR_CC in p1_data.asm)
    push rcx
    mov esi, [ply]
    mov esi, [sevals+rsi*4]         ; the static eval of this node (NOEVAL in check)
    cmp esi, NOEVAL
    je .cun
    mov edx, [rbp+L_BESTMV]
    test edx, edx
    jz .cu0
    cmp edx, 3 << 14                ; a queen promotion counts as a capture
    jae .cun
    shr edx, 7
    and edx, 127
    cmp byte [board+rdx], 0
    jne .cun                        ; the best move captures
    mov edx, [rbp+L_BESTMV]
    and edx, 127                    ; from
    movzx edx, byte [board+rdx]
    and edx, 7
    cmp edx, 1
    jne .cu0
    mov edx, [rbp+L_BESTMV]
    shr edx, 7
    xor edx, [rbp+L_BESTMV]         ; to ^ from
    test edx, 7
    jnz .cun                        ; a pawn that changes file onto an empty square: en passant
.cu0:mov edx, eax
    neg edx
    cmovs edx, eax
    cmp edx, MATEB-MAXPLY           ; MATEB:mate (also excludes the tablebase band, which lies at or above MATEB - MAXPLY)
    jge .cun
    mov edx, eax
    sub edx, esi                    ; best - eval
    jz .cun
    jg .cup
    cmp ecx, 1
    je .cun                         ; lower bound below the eval: no information
    jmp .cuu
.cup:cmp ecx, 2
    je .cun                         ; upper bound above the eval
.cuu:mov esi, [rbp+L_DEPTH]
    mov eax, 8
    cmp esi, eax
    cmovg esi, eax
    imul edx, esi                   ; (best - eval) * min(depth, 8)
%if CORR_X || CORR_CC
    push rdi
    push rdx                        ; (best - eval) * min(depth, 8), for every table
    CORRUPD corr_ptr, CORR_RS
%if CORR_X & 1
    CORRUPD corr_ptr_m, CORR_RSX
%endif
%if CORR_X & 2
    CORRUPD corr_ptr_w, CORR_RSX
    CORRUPD corr_ptr_b, CORR_RSX
%endif
%if CORR_CC & 1
    CORRUPD cc_ptr2, CORR_RSX, 1    ; no entry when a move of the pair is missing
%endif
%if CORR_CC & 2
    CORRUPD cc_ptr4, CORR_RSX, 1
%endif
    pop rdx
    pop rdi
.cun:pop rcx
%else
%if CORR_RS < 5
    shl edx, 5 - CORR_RS            ; in 1/256 cp: at depth 8, 2^-CORR_RS of the error
%endif
    mov eax, CORR_BMAX
    cmp edx, eax
    cmovg edx, eax
    neg eax
    cmp edx, eax
    cmovl edx, eax                  ; bonus
    push rdi
    call corr_ptr
    movsx esi, word [rdi]
    mov eax, edx
    neg eax
    cmovs eax, edx
    imul eax, esi
    SDIVCL                          ; eax = trunc(eax / CORR_LIMIT); keeps edx
    add esi, edx
    sub esi, eax
    mov eax, CORR_LIMIT
    cmp esi, eax
    cmovg esi, eax
    neg eax
    cmp esi, eax
    cmovl esi, eax
    mov [rdi], si
    pop rdi
.cun:pop rcx
%endif
    pop rax
%endif
    mov edx, eax
    cmp edx, DECB_P                 ; DECB
    jle .s1
    add edx, [ply]
    jmp .s2
.s1:cmp edx, DECB_N
    jge .s2
    sub edx, [ply]
.s2:mov rax, [hashk]
    mov edi, [rbp+L_BESTMV]
%if EVCACHE
    mov esi, [rbp+L_TTEV]
    shl esi, 16
    or edi, esi
%endif
    mov esi, [rbp+L_DEPTH]
%ifdef SEVERIFY
    cmp dword [rbp+L_EXCL], 0       ; test build: an exclusion search never stores
    jne .sevf10
%endif
    call tt_store
    mov eax, [rbp+L_BEST]
    jmp .retv
%ifdef SEVERIFY
.sevf8:
    mov edi, 8
    jmp .sevx
.sevf9:
    mov edi, 9
    jmp .sevx
.sevf10:
    mov edi, 10
    jmp .sevx
.sevf11:
    mov edi, 11
.sevx:
    mov eax, 231                    ; exit_group
    syscall
%endif
.retstatic:
    call eval
    EVADJ
    jmp .retv
.ret0:
    xor eax, eax
.retv:
    add rsp, SFRAME
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbx
    pop rbp
    ret

%ifdef TTFVERIFY
; ttf_selfcheck(rdi = start, rsi = end of gen's mode-0 list of this position) -> returns, or ends the process: exit code 12 when tt_pseudo accepts
; a move that is not in the list (unsound), 13 when it rejects one that is in the list and is not a castling move (incomplete).
; Candidates: every move of the list, its 16 one-bit flips (the nearest garbage a damaged entry can hold) and 64 pseudo-random 16-bit values.
; TTFVERIFY test build only (a Linux single-unit build).  The real TT moves are all legal moves, so the check of the TT move alone would never see
; a validator that accepts too much; this does.
section .data
ttfrnd:     dd 1
section .text
ttf_selfcheck:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov r12, rdi
    mov r13, rsi
    mov r14, rdi
.a: cmp r14, r13
    jae .rnd
    mov ebx, [r14]
    xor ebp, ebp                    ; 0 = the move itself, 1 .. 16 = the move with bit (ebp - 1) flipped
.v: mov r15d, ebx
    test ebp, ebp
    jz .t
    lea ecx, [rbp-1]
    mov eax, 1
    shl eax, cl
    xor r15d, eax
.t: call .chk
    inc ebp
    cmp ebp, 17
    jl .v
    add r14, 4
    jmp .a
.rnd:
    xor ebp, ebp
.r: mov eax, [ttfrnd]
    imul eax, eax, 0x9E3779B1
    add eax, 0x7F4A7C15
    mov [ttfrnd], eax
    mov r15d, eax
    shr r15d, 16
    call .chk
    inc ebp
    cmp ebp, 64
    jl .r
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
.chk:                               ; r15d = the candidate
    mov edi, r15d
    call tt_pseudo
    push rax
    xor edx, edx                    ; edx = 1: the candidate is in the list
    mov rcx, r12
.s: cmp rcx, r13
    jae .sd
    cmp [rcx], r15d
    jne .sn
    mov edx, 1
.sn:add rcx, 4
    jmp .s
.sd:pop rax
    test eax, eax
    jz .rej
    test edx, edx
    jz .f12                         ; accepted, but gen does not write it
    ret
.rej:
    test edx, edx
    jz .ok                          ; rejected and not generated
    mov ecx, r15d                   ; rejected, but generated: only a castle (the king moves two files) may be
    and ecx, 127
    movzx eax, byte [board+rcx]
    and eax, 7
    cmp eax, 6
    jne .f13
    mov eax, r15d
    shr eax, 7
    and eax, 127
    sub eax, ecx
    cmp eax, 2
    je .ok
    cmp eax, -2
    jne .f13
.ok:ret
.f12:
%ifdef WIN
%error "TTFVERIFY is a Linux test build"
%endif
    mov eax, 231                    ; exit_group
    mov edi, 12
    syscall
.f13:
    mov eax, 231
    mov edi, 13
    syscall
%endif

; ============================================================
; go searchmoves helpers
; ============================================================
; root_filter(rdi = move list, ecx = count) -> eax = new count; the list is compacted in place.
; clobbers ecx, edx, r8d, r9d
root_filter:
    xor eax, eax                ; moves kept
    xor edx, edx                ; read index
.rf:cmp edx, ecx
    jae .rd
    mov r8d, [rdi+rdx*4]
    inc edx
    xor r9d, r9d
.rs:cmp r9d, [nsm]
    jae .rf                     ; not listed: drop it
    cmp r8d, [smoves+r9*4]
    je .rk
    inc r9d
    jmp .rs
.rk:mov [rdi+rax*4], r8d
    inc eax
    jmp .rf
.rd:ret

; in_smoves(edi = move) -> eax = 1 if the move may be played at the root (listed, or no list).  clobbers ecx
in_smoves:
    mov ecx, [nsm]
    test ecx, ecx
    jz .yes
.l: cmp edi, [smoves+rcx*4-4]
    je .yes
    dec ecx
    jnz .l
    xor eax, eax
    ret
.yes:
    mov eax, 1
    ret

; ============================================================
; legal_info -> eax = first legal move (0 if none), edx = number of legal moves
; (only moves listed in go searchmoves count when a list is active)
; ============================================================
legal_info:
    push rbx
    push rbp
    push r12
    push r13
    sub rsp, MOVEBUF
    mov rdi, rsp
    xor esi, esi
    call gen
    mov rbx, rax
    mov rbp, rsp
    xor r12d, r12d
    xor r13d, r13d
.l: cmp rbp, rbx
    jae .d
    mov edi, [rbp]
    add rbp, 4
    call in_smoves
    test eax, eax
    jz .l
    mov edi, [rbp-4]
    call domove
    push rax
    call undomove
    pop rax
    test eax, eax
    jz .l
    test r12d, r12d
    jnz .c
    mov r12d, [rbp-4]
.c: inc r13d
    jmp .l
.d: mov eax, r12d
    mov edx, r13d
    add rsp, MOVEBUF
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

; ============================================================
; principal variation (triangular table).  Row p of pvtab holds the line found at ply p, stored at the
; absolute indices p .. pvlen[p]-1; every search() call starts its line empty (pvlen[p] = p).
; None of this feeds back into the search: node counts and move choice are unchanged.
; ============================================================
; pv_update(ecx = move that raised alpha at this node; [ply] = this node's ply): line = move + child's line
; keeps rax, rcx
pv_update:
    push rax
    push rcx
    mov eax, [ply]
    imul r8d, eax, MAXPLY
    lea r8, [pvtab+r8*4]            ; row of this ply
    mov [r8+rax*4], ecx
    lea r9, [r8+MAXPLY*4]           ; row of the child
    mov edx, [pvlen+rax*4+4]        ; end of the child's line
    lea r10d, [rax+1]
.c: cmp r10d, edx
    jge .d
    mov r11d, [r9+r10*4]
    mov [r8+r10*4], r11d
    inc r10d
    jmp .c
.d: mov [pvlen+rax*4], edx
    pop rcx
    pop rax
    ret

; pv_saveroot: copy row 0 (the new best line at the root) to rpv.  keeps rax, rcx
pv_saveroot:
    push rax
    push rcx
    push rsi
    push rdi
    mov ecx, [pvlen]                ; row 0 starts at index 0: its length is pvlen[0]
    cmp ecx, MAXPLY
    jbe .l
    mov ecx, MAXPLY
.l: mov [rpvlen], ecx
    mov esi, pvtab
    mov edi, rpv
    rep movsd
%if PV_FINAL
    inc dword [rpvgen]
%endif
    pop rdi
    pop rsi
    pop rcx
    pop rax
    ret

%if HELPER
print_currmove:                 ; (search calls it at the root; a helper thread prints nothing)
    ret
%else
; ob_move_made(edi = move): print a move that domove has just applied.  The from-square is empty by now, so the
; moving piece is put back from the undo record for the duration of ob_move (promotion letter).  keeps rbx, rbp, r12
; A unit k >= 1 (only in the single-thread test builds; a helper thread prints nothing) passes the piece to ob_move_pc
; instead: ob_move would read unit 0's board.  -DUNITPVBREAK (test build) keeps the unit 0 code there: tests/t_units.py must fail.
ob_move_made:
    mov eax, [gply]
    dec eax
    shl eax, 5
    movzx edx, byte [ustack+rax+28]
%if UNIT == 0
%define OBMM_BOARD
%endif
%ifdef UNITPVBREAK
%define OBMM_BOARD
%endif
%ifdef OBMM_BOARD
    mov ecx, edi
    and ecx, 127
    mov [board+rcx], dl
    push rcx
    call ob_move
    pop rcx
    mov byte [board+rcx], 0
    ret
%else
    mov r9d, edx
    jmp ob_move_pc
%endif
%undef OBMM_BOARD

; print_currmove(edi = move just made at the root, esi = its number): UCI only, after 3 s of search
print_currmove:
    cmp dword [uci_mode], 0
    je .r
    push rbx
    push rbp
    mov ebx, edi
    mov ebp, esi
    call gettime_ms
    sub rax, [starttime]
    cmp rax, 3000
    jbe .o
    OBS s_info, 11
    mov eax, [itdepth]
    call ob_num
    OBS s_currmove, 10
    mov edi, ebx
    call ob_move_made
    OBS s_cmnum, 16
    mov eax, ebp
    call ob_num
    mov al, 10
    call ob_ch
    call ob_flush
.o: pop rbp
    pop rbx
.r: ret

; tt_hashfull -> eax = permille of the table in use by the current search (sample: first 1000 buckets = 2000 entries,
; counted when the entry belongs to the current search age)
tt_hashfull:
    mov r8, [ttbase]
    movzx r9d, byte [ttage]
    xor ecx, ecx
    xor edx, edx
%ifdef TTPLAIN
.l: cmp qword [r8], 0           ; (test build) plain key
%else
.l: cmp qword [r8+8], 0         ; empty entry = data 0 (the key field holds key XOR data; an entry in use always has a bound 1..3 in its data)
%endif
    je .n
    movzx eax, byte [r8+15]
    shr eax, 2
    cmp eax, r9d
    jne .n
    inc ecx
.n: add r8, 16
    inc edx
    cmp edx, 2000
    jb .l
    mov eax, ecx
    shr eax, 1
    ret

; move_is_legal(edi = move) -> eax = 1 if it is a legal move in the current position (generated, king not left in
; check).  The position is unchanged on return.
move_is_legal:
    push rbx
    push rbp
    push r12
    push r13
    sub rsp, MOVEBUF
    mov r12d, edi
    mov rdi, rsp
    xor esi, esi
    call gen
    mov rbx, rax
    mov rbp, rsp
    xor r13d, r13d
.l: cmp rbp, rbx
    jae .d
    cmp [rbp], r12d
    lea rbp, [rbp+4]
    jne .l
    mov edi, r12d
    call domove
    mov r13d, eax
    call undomove
.d: mov eax, r13d
    add rsp, MOVEBUF
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

; pv_ponder: a root line of one move (the search ended inside an iteration, for instance during a fail high at the root) gets the reply that
; the table holds for the position after that move, when the reply is legal and the game does not end there in a draw (threefold repetition,
; fifty-move rule, insufficient material).  The reply is the second move of the root line: the ponder move of "bestmove", and with PV_FINAL the last
; "info ... pv" line shows it (rpvgen is raised).  Called once per search by think (main thread).  Keeps rbx, rbp, r12 .. r15.
pv_ponder:
    cmp dword [rpvlen], 1
    jne .r
    mov edi, [rpv]
    test edi, edi
    jz .r
    cmp edi, [rootbest]
    jne .r
    push rbx
    call domove
    test eax, eax
    jz .u
    cmp dword [halfm], 100          ; the game ends there in a draw: no ponder move
    jge .u
    call is_insuf
    test eax, eax
    jnz .u
    call rep_count
    cmp eax, 2
    jae .u
    mov rax, [hashk]
    call tt_probe
    test eax, eax
    jz .u
    movzx ebx, dx                   ; the move: bits 0-15 of the data qword
    test ebx, ebx
    jz .u
    mov edi, ebx
    call move_is_legal
    test eax, eax
    jz .u
    mov [rpv+4], ebx
    mov dword [rpvlen], 2
%if PV_FINAL
    inc dword [rpvgen]
%endif
.u: call undomove
    pop rbx
.r: ret

; print_pv: the root line rpv (moves are played on the board to print them correctly, then taken back).
; Falls back to the bare best move when rpv does not belong to it.
print_pv:
    push rbx
    push rbp
    push r12
    xor ebp, ebp                    ; moves played
    mov r12d, [rpvlen]
    test r12d, r12d
    jz .fb
    mov eax, [rpv]
    cmp eax, [rootbest]
    jne .fb
.l: cmp ebp, r12d
    jae .u
    mov edi, [rpv+rbp*4]
    mov ebx, edi
    call domove
    test eax, eax
    jnz .ok
    call undomove                   ; cannot happen (the line was played during the search): stop here
    jmp .u
.ok:test ebp, ebp
    jz .f
    mov al, ' '
    call ob_ch
.f: mov edi, ebx
    call ob_move_made
    inc ebp
    jmp .l
.u: test ebp, ebp
    jz .fb
.ul:call undomove
    dec ebp
    jnz .ul
    jmp .x
.fb:mov edi, [rootbest]
%if UNIT == 0
    call ob_move
%else
    mov ecx, edi                    ; a unit k >= 1: the piece from its own board (ob_move reads unit 0's)
    and ecx, 127
    movzx r9d, byte [board+rcx]
    call ob_move_pc
%endif
.x: pop r12
    pop rbp
    pop rbx
    ret

; ============================================================
; print_info(edi = depth, esi = score)   (UCI mode only)
; ============================================================
print_info:
    cmp dword [uci_mode], 0
    je .r0
%if PV_FINAL
    push rax
    mov eax, [rpvgen]
    mov [lastpvgen], eax            ; the root line of this info line (think's .done compares)
    pop rax
%endif
    push rbx
    push rbp
    push r12
    mov ebx, edi
    mov ebp, esi
    OBS s_info, 11
    mov eax, ebx
    call ob_num
    OBS s_seldepth, 10
    mov eax, [seldep]
    call ob_num
    cmp ebp, MATEB                  ; MATEB:mate (a tablebase score is printed as cp)
    jg .mate
    cmp ebp, -MATEB                 ; MATEB:mate (a tablebase score is printed as cp)
    jl .mated
    OBS s_score_cp, 10
    movsxd rax, ebp
%if SYZYGY
    cmp dword [tb_rin], 0           ; a root in the tables: the score of its ranking (p8_tb.asm, tb_root) while no mate is found
    je .cp
    movsxd rax, dword [tb_rsc]
.cp:
%endif
    call ob_num
    jmp .rest
.mate:
    OBS s_score_mt, 12
    mov eax, MATE
    sub eax, ebp
    inc eax
    shr eax, 1
    call ob_num
    jmp .rest
.mated:
    OBS s_score_mt, 12
    mov eax, MATE
    add eax, ebp
    inc eax
    shr eax, 1
    neg rax
    call ob_num
.rest:
    NODES_ALL                   ; total over all threads (Threads > 1), read once: nodes and nps of the line agree
    mov rbx, rax                ; (rbx: the depth is printed)
    call gettime_ms
    sub rax, [starttime]
    mov r12, rax
    OBS s_nodes, 7
    mov rax, rbx
    call ob_num
    OBS s_nps, 5
    mov rax, rbx
    imul rax, 1000
    mov rcx, r12                ; nps = nodes * 1000 / time, time at least 1 ms
    test rcx, rcx
    jnz .tm
    inc ecx
.tm:xor edx, edx
    div rcx
    call ob_num
    OBS s_hashfull, 10
    call tt_hashfull
    call ob_num
%if SYZYGY
    OBS s_tbhits, 8                 ; " tbhits " and the count of all threads
%if SMP && UNIT == 0
    call smp_tbhits
%else
    mov rax, [tbhits]
%endif
    call ob_num
%else
    OBS s_tbhits, 9
%endif
    OBS s_time, 6
    mov rax, r12
    call ob_num
    OBS s_pv, 4
    call print_pv
    mov al, 10
    call ob_ch
    call ob_flush
    pop r12
    pop rbp
    pop rbx
.r0:ret

%endif                          ; HELPER == 0 (ob_move_made .. print_info: everything that prints)

%if TM_ANY && HELPER == 0
; ============================================================
; Dynamic time management (main thread, real clock only).  After every completed iteration think asks for a factor F (1/1024; 1024 = the plain
; rule "stop when elapsed >= softlim / 2"): the search stops when  elapsed * 2 * 1024 >= softlim * F.  Components: TM_STAB stable best move -> shorter, TM_INST best move changes -> longer,
; TM_FALL score falling against the previous iteration / the previous search -> longer, TM_EFFORT one root move took >= 93 % of the iteration's nodes -> shorter
; (2: a factor that falls with the share of the best move in all nodes of the search).
; tm_iter: ebp = score of the iteration just completed, r12d = its depth  ->  eax = F.  Updates the bookkeeping in S_*.  clobbers rcx, rdx.
; ============================================================
%ifdef TMCDBG
%if TM_EFFORT == 2
section .data
s_tmedbg:   db "info string tme "
s_tmedbg_l  equ $-s_tmedbg
section .text
%endif
%endif
tm_iter:
    push rbx
    mov ebx, 1024
    mov eax, [rootbest]
    mov ecx, [S_TOTBMC]
    shr ecx, 1                          ; the count of best-move changes ages by half every iteration
    cmp r12d, 2
    jl .st1                             ; depth 1: no statistics
    cmp eax, [S_ITBEST0]
    je .same
    add ecx, 16
    mov dword [S_STAB], 0
    jmp .st1
.same:
    inc dword [S_STAB]
.st1:
    mov [S_TOTBMC], ecx
    mov [S_ITBEST0], eax
%if TM_STAB
    cmp dword [S_STAB], TM_STABN
    jl .nst
    LOADT eax, 14, TM_STABF
    imul ebx, eax
    shr ebx, 10
.nst:
%endif
%if TM_INST
    mov eax, [S_TOTBMC]
%if SMP && SMP_TMBMC
    call smp_bmc                        ; the mean count of the threads of this search
%endif
    LOADT edx, 16, TM_INSTF
    imul eax, edx
    shr eax, 4
    add eax, 1024
    imul ebx, eax
    shr ebx, 10
%endif
%if TM_FALL
    cmp r12d, 4
    jl .nfall
    mov eax, 1024
    cmp dword [S_PSOK], 0
    je .nops
    mov edx, [S_PS]
    sub edx, ebp                        ; previous search's score - this score (positive = it got worse)
    LOADT ecx, 12, TM_FALLS
    imul edx, ecx
    add eax, edx
.nops:
    mov edx, [S_PREVIT]
    sub edx, ebp
    LOADT ecx, 13, TM_FALLI
    imul edx, ecx
    add eax, edx
    cmp eax, 590
    jge .f1
    mov eax, 590
.f1:cmp eax, 1770
    jle .f2
    mov eax, 1770
.f2:imul ebx, eax
    shr ebx, 10
.nfall:
%endif
%if TM_EFFORT == 2
    cmp r12d, 4
    jl .neff
    mov ecx, [rootbest]
    xor edx, edx
.efs:
    cmp edx, [effn]
    jae .neff                           ; no sum for this move: no factor
    cmp [effmv+rdx*4], ecx
    je .eff
    inc edx
    jmp .efs
.eff:
    mov rax, [effnd+rdx*8]
%ifdef TMCDBG
    push rax                            ; its nodes, F before the rule: printed below
    push rbx
%endif
    shl rax, 10
    xor edx, edx
    div qword [nodes]                   ; share of the best move in all nodes, 0 .. 1024
    LOADT ecx, 104, TM_EFFS
    imul eax, ecx
    sar eax, 10
    LOADT ecx, 103, TM_EFFB
    sub ecx, eax
    mov eax, 1
    cmp ecx, eax
    cmovl ecx, eax
    imul ebx, ecx
    shr ebx, 10
%ifdef TMCDBG
    pop rcx                             ; test build: "info string tme ..." (p1_data.asm)
    pop rax
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    push rcx
    push rax
    OBS s_tmedbg, s_tmedbg_l
    mov eax, r12d
    call ob_num
    mov al, 32
    call ob_ch
    pop rax
    call ob_num
    mov al, 32
    call ob_ch
    xor edx, edx
    xor eax, eax
.dbs:
    add rax, [effnd+rdx*8]
    inc edx
    cmp edx, [effn]
    jb .dbs
    call ob_num
    mov al, 32
    call ob_ch
    mov rax, [nodes]
    call ob_num
    mov al, 32
    call ob_ch
    pop rax
    call ob_num
    mov al, 32
    call ob_ch
    mov eax, ebx
    call ob_num
    mov al, 10
    call ob_ch
    call ob_flush
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
%endif
.neff:
%elif TM_EFFORT
    cmp r12d, 10
    jl .neff
    mov rax, [nodes]
    sub rax, [S_ITSTART]
    imul rax, rax, 93
    mov rdx, [S_ROOTEFF]
    imul rdx, rdx, 100
    cmp rdx, rax
    jl .neff
    LOADT eax, 15, TM_EFFF
    imul ebx, eax
    shr ebx, 10
.neff:
%endif
    mov rax, [nodes]
    mov [S_ITSTART], rax
    mov qword [S_ROOTEFF], 0
    mov [S_PREVIT], ebp
    mov [tm_prev], ebp
    mov dword [tm_prevok], 1
    cmp ebx, 300
    jae .c1
    mov ebx, 300
.c1:cmp ebx, 4096
    jbe .c2
    mov ebx, 4096
.c2:mov eax, ebx
    pop rbx
    ret
%endif

; ============================================================
; think: iterative deepening.  Result in [bestmv] (0 = no legal move)
; limits in [maxdepth], [softlim], [hardlim], [canstop]
; ============================================================
think:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
%if HELPER == 0
    mov eax, [ttage]                ; search age 1..63, never 0 (an empty entry has age 0, so it must never look "current")
    inc eax
    cmp eax, 63
    jbe .tga
    mov eax, 1
.tga:mov [ttage], eax
%endif
%ifdef TTFUZZ
    mov dword [ttfz], 2463534242    ; (test build) every search starts the fuzz sequence anew: searches stay reproducible (tests/t_uci.py)
%endif
%if HELPER == 0
    mov dword [stopflag], 0
%endif
    mov qword [nodes], 0
%if SYZYGY
    mov qword [tbhits], 0
%endif
    mov dword [ply], 0
%if SE_DBL
    mov dword [dexts+4], 0
%endif
    mov dword [rpvlen], 0
%if PV_FINAL
    mov dword [rpvgen], 0
    mov dword [lastpvgen], 0
%endif
    mov dword [S_NMPMIN], 0         ; no verification search running
%if NMP_VER && EVALDIFF_HIST
    mov dword [S_NMPVP], 0
%endif
%if TM_ANY && HELPER == 0
    mov dword [S_STAB], 0
    mov dword [S_TOTBMC], 0
    mov dword [S_PREVIT], 0
    mov qword [S_ITSTART], 0
    mov qword [S_ROOTEFF], 0
%if TM_EFFORT == 2
    mov dword [effn], 0
%endif
    mov eax, [tm_prev]
    mov [S_PS], eax
    mov eax, [tm_prevok]
    mov [S_PSOK], eax
%endif
    mov ecx, MAXPLY*2
    xor eax, eax
    mov edi, killers
    rep stosd
%if TM_INCD && HELPER == 0
    mov dword [S_SAC], 0
    mov dword [S_INCD], 1
%endif
%if SEEKM
    mov dword [S_SEEKM], 0          ; SEEKM: every search starts with the normal pruning
%endif
%if CONTHIST
    mov qword [chp], chdummy        ; plies -2 and -1: no previous move
    mov qword [chp+8], chdummy
%if CORR_CC & 2
    mov qword [chp-8], chdummy      ; CORR_CC: ply -3 (chpm)
%endif
%if HELPER == 0
    lock bts qword [chdirty], UNIT      ; this unit writes its chtab (ucinewgame clears it); SMP helpers are marked by smp_start.  lock: in the
                                    ; UNITTEST builds all units run think at the same time (a plain or could lose bits: tests/t_units_conc)
%endif
%endif
%if HELPER == 0
%if UNIT != 0
    lock bts qword [unitran], UNIT      ; UNITTEST builds: this unit writes its tables (an SMP helper is marked by smp_start)
%endif
    call gettime_ms
    mov [starttime], rax
%endif
    call legal_info
%if HELPER == 0
    test eax, eax
    jnz .lok
    cmp dword [nsm], 0
    je .lok
    mov dword [nsm], 0          ; none of the listed moves is legal: ignore the restriction (the main thread has done this before a helper starts)
    call legal_info
%endif
.lok:
%if SYZYGY && HELPER == 0
    call tb_root                    ; a root in the tables: only the moves of the best rank are searched (p8_tb.asm, tb_root)
    call legal_info
%endif
    mov [rootbest], eax
%if TM_ANY && HELPER == 0
    mov [S_ITBEST0], eax
%endif
%if HELPER && SMP_TMBMC && TM_INST
    mov [S_ITBEST0], eax            ; SMP_TMBMC: the helper keeps its own best-move-change count (smp_push has cleared S_TOTBMC)
%endif
%if ROOT_INFO && HELPER == 0
    test eax, eax
    jnz .hasmv
    call in_check                   ; ROOT_INFO: no legal move: the score of the finished game, then bestmove 0000
    test eax, eax
    jz .i0d
    OBS s_info0m, S_INFO0M_L+1
    jmp .done
.i0d:OBS s_info0d, S_INFO0D_L+1
    jmp .done
.hasmv:
%else
    test eax, eax
    jz .done
%endif
%if HELPER == 0
    cmp edx, 1
    jne .go
    cmp dword [canstop], 0
%if ROOT_INFO
    je .go                          ; ROOT_INFO: a single root move is searched; under a clock for at most ROOT1_MS ms (go movetime and a
    cmp dword [tmon], 0             ; plain go keep their time, which a later move could not use anyway)
    je .go
    cmp qword [hardlim], ROOT1_MS
    jle .go
    mov qword [hardlim], ROOT1_MS
%else
    jne .done
%endif
%endif
.go:
%if SMP && UNIT == 0
    call smp_start              ; Lazy SMP: Threads - 1 helper threads search this position too (after every early exit above; see p7_units.asm)
%endif
    xor r12d, r12d              ; depth
    xor r13d, r13d              ; last score
.iter:
    inc r12d
    cmp r12d, [maxdepth]
%if HELPER
    jg .done                    ; a helper has no "go infinite" wait: it ends when the main thread stops it (or at maxdepth)
%else
    jg .waitinf
%endif
    mov [itdepth], r12d
%if ASP_RD
    mov dword [aspred], 0
%endif
%if TM_INCD && HELPER == 0
    ; TM_INCD: the depth of this iteration.  When the last iteration ended past half of the time to the stop, the next one would rarely finish:
    ; then every new iteration raises the search-again counter and searches at max(1, depth - 3 * (counter + 1) / 4) (the
    ; info lines and the time-management statistics keep counting the iterations in r12d)
    cmp dword [S_INCD], 0
    jne .incd
    inc dword [S_SAC]
.incd:
    mov eax, [S_SAC]
    lea eax, [rax*2+rax+3]
    shr eax, 2
    mov ecx, r12d
    sub ecx, eax
    cmp ecx, 1
    jge .sdok
    mov ecx, 1
.sdok:
    mov [S_SD], ecx
%endif
    mov dword [seldep], 0
    mov r14d, -INF
    mov r15d, INF
%if HELPER
%ifdef TUNE
    TUSE 73
    mov ebx, [tunetab+73*4]     ; aspiration delta: T73 (ASP_W) + (unit mod 8) * SMP_ASPSTEP, at least 1 (0 would never widen)
    add ebx, (UNIT & 7) * SMP_ASPSTEP
    cmp ebx, 1
    jge .aw1
    mov ebx, 1
.aw1:
    cmp r12d, 5
    jl .asp
    mov r14d, r13d
    sub r14d, ebx
    lea r15d, [r13+rbx]
%else
%assign HASPW ASP_W + (UNIT & 7) * SMP_ASPSTEP  ; helper aspiration half-width (diversity between the threads, build switch SMP_ASPSTEP)
    mov ebx, HASPW              ; aspiration delta
    cmp r12d, 5
    jl .asp
    lea r14d, [r13-HASPW]
    lea r15d, [r13+HASPW]
%endif
%else
%ifdef TUNE
    TUSE 73
    mov ebx, [tunetab+73*4]     ; aspiration delta (T73, ASP_W), at least 1 (0 would never widen)
    cmp ebx, 1
    jge .aw0
    mov ebx, 1
.aw0:
    cmp r12d, 5
    jl .asp
    mov r14d, r13d
    sub r14d, ebx
    lea r15d, [r13+rbx]
%else
    mov ebx, ASP_W              ; aspiration delta
    cmp r12d, 5
    jl .asp
    lea r14d, [r13-ASP_W]
    lea r15d, [r13+ASP_W]
%endif
%endif
.asp:
%if TM_INCD && HELPER == 0
    mov edi, [S_SD]
%else
    mov edi, r12d
%endif
%if ASP_RD
    sub edi, [aspred]
    mov eax, 1
    cmp edi, eax
    cmovl edi, eax
%endif
    mov esi, r14d
    mov edx, r15d
    xor ecx, ecx
    mov r8d, -1
    xor r9d, r9d                    ; the root is a PV node: cutNode 0
    call search
    STOPTEST
    jne .done
    mov ebp, eax
    cmp ebp, r14d
    jg .nlow
    cmp r14d, -INF
    jle .nlow
%if HELPER == 0
    mov dword [stoponhit], 0        ; fail low at the root: no move on ponderhit until an iteration ends with the time up again
%endif
%if ASP_RD
    mov dword [aspred], 0           ; fail low: the full depth again, beta to the middle of the window
    cmp r15d, INF
    jge .alw
    add r15d, r14d
    sar r15d, 1
.alw:
%endif
    sub r14d, ebx
    cmp r14d, -INF
    jge .lw
    mov r14d, -INF
.lw:add ebx, ebx
    cmp ebx, 400
    jle .asp
    mov r14d, -INF
    mov r15d, INF
    jmp .asp
.nlow:
    cmp ebp, r15d
    jl .ok
    cmp r15d, INF
    jge .ok
%if ASP_RD
    mov eax, ebp                    ; fail high: one ply less, unless the score is decided
    cdq
    xor eax, edx
    sub eax, edx
    cmp eax, DECB_P                 ; DECB
    jg .ahi
    inc dword [aspred]
.ahi:
%endif
    add r15d, ebx
    cmp r15d, INF
    jle .hw
    mov r15d, INF
.hw:add ebx, ebx
    cmp ebx, 400
    jle .asp
    mov r14d, -INF
    mov r15d, INF
    jmp .asp
.ok:
    mov r13d, ebp
%if HELPER == 0
    mov edi, r12d
    mov esi, ebp
    call print_info
%endif
%if HELPER && SMP_TMBMC && TM_INST
    mov ecx, [S_TOTBMC]             ; SMP_TMBMC: the same count as tm_iter keeps for the main thread (halves every iteration, +16 for a new best
    shr ecx, 1                      ; root move from depth 2 on); the main thread averages it over the threads (smp_bmc)
    mov eax, [rootbest]
    cmp r12d, 2
    jl .hb1
    cmp eax, [S_ITBEST0]
    je .hb1
    add ecx, 16
.hb1:
    mov [S_TOTBMC], ecx
    mov [S_ITBEST0], eax
%endif
%if SEEKM
    mov eax, ebp                    ; SEEKM (every thread on its own score): |score| of this completed iteration >= SEEKM_T -> the next
    cdq                             ; iteration does no razoring and no reverse futility
    xor eax, edx
    sub eax, edx
    xor ecx, ecx
    cmp eax, SEEKM_T
    setge cl
    mov [S_SEEKM], ecx
%endif
    mov eax, ebp                ; proven forced mate (either side): stop iterating
    cdq
    xor eax, edx
    sub eax, edx
    cmp eax, MATEB                  ; MATEB:mate (a mate distance; not a tablebase score)
    jle .nomate
    mov ecx, MATE
    sub ecx, eax
%if TM_INCD && HELPER == 0
    cmp [S_SD], ecx                 ; the depth that was searched
%else
    cmp r12d, ecx
%endif
%if HELPER
    jge .done
%else
    jge .waitinf
%endif
.nomate:
%if HELPER
    jmp .iter                   ; a helper has no clock: it runs until the main thread stops it
%else
    cmp dword [canstop], 0
    je .iter
%if TM_ANY
    cmp dword [tmon], 0
    je .tm0
    call tm_iter                ; eax = time factor F (1/1024)
    mov [S_TMF], eax            ; gettime_ms clobbers rcx (syscall / its own use): keep F in memory
    call gettime_ms
    sub rax, [starttime]
    imul rax, rax, 2048         ; elapsed * 2 * 1024
    mov rdx, [softlim]
    mov ecx, [S_TMF]
    imul rdx, rcx               ; softlim * F
    cmp rax, rdx
%if TM_INCD
    jge .timeup
    add rax, rax                ; TM_INCD: at most half of the time to the stop is gone -> the next iteration goes one ply deeper
    cmp rax, rdx
    setle al
    movzx eax, al
    or eax, [ponderflag]            ; pondering: always the full next depth (the clock of the engine does not run yet)
    mov [S_INCD], eax
    jmp .iter
%else
    jl .iter
    jmp .timeup
%endif
.tm0:
%endif
    call gettime_ms
    sub rax, [starttime]
    add rax, rax
    cmp rax, [softlim]
    jl .iter
.timeup:
    cmp dword [ponderflag], 0
    je .done
    mov dword [stoponhit], 1    ; keep searching, move as soon as ponderhit arrives
%if TM_INCD
    mov dword [S_INCD], 1
%endif
    jmp .iter
.waitinf:                       ; search finished by itself: after 'go infinite' wait for stop/quit
%if SMP && UNIT == 0
    call smp_stop               ; (the helper threads have nothing left to do: stop them and wait for them; idempotent)
%endif
.wl:STOPTEST
    jne .done
    cmp dword [quitflag], 0
    jne .done
    mov eax, [infflag]
    or eax, [ponderflag]
    jz .done
    mov dword [polltmo], 100
    call poll_input
    mov dword [polltmo], 0
    jmp .wl
%endif
.done:
%if HELPER == 0
    mov eax, [ponderflag]
    or eax, [infflag]
    jz .fin
    mov eax, [stopflag]
    or eax, [quitflag]
    jz .waitinf
.fin:
%if SMP && UNIT == 0
    call smp_stop               ; EVERY way out of think passes here (or through .waitinf above): no helper thread may outlive the search
    mov r12, [smp_last]         ; the helpers of this search (smp_vote clears smp_last): the node count of a final info line below
%if SMP_VOTE == 0
    mov qword [smp_last], 0     ; (no vote that clears it: a later single-thread search must not count these helpers)
%endif
%endif
%if SMP && UNIT == 0 && SMP_VOTE
    call smp_vote               ; the result of the search from all its threads (may replace rootbest / rootscore / rpv)
%endif
    call pv_ponder              ; a root line of one move: the reply from the table as its second move (the ponder move)
%if PV_FINAL
    mov eax, [rpvgen]           ; the root line changed after the last info line (the search ended inside an iteration): print the line of rootbest
    cmp eax, [lastpvgen]
    je .pvf
    cmp dword [rpvlen], 0
    je .pvf
    mov edi, [itdepth]
    mov esi, [rootscore]
%if SMP && UNIT == 0
    mov [smp_run], r12          ; nodes / nps of all threads of the search, as in every other info line (the helpers have ended)
%endif
    call print_info
%if SMP && UNIT == 0
    mov qword [smp_run], 0
%endif
.pvf:
%endif
    mov eax, [rootbest]
    mov [bestmv], eax
%endif
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
