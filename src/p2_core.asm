
%if UNIT == 0
section .data
; LMR_TF / 10000 and LMR_TB / 1000 as floating-point literals (1940e-4, 788e-3), so that they follow the integers of p1_data.asm
%defstr LMR_S1 LMR_TF
%strcat LMR_S2 LMR_S1, "e-4"
%deftok LMR_FF LMR_S2
%defstr LMR_S1 LMR_TB
%strcat LMR_S2 LMR_S1, "e-3"
%deftok LMR_FB LMR_S2
c_lmr:      dd LMR_FF
c_lmrb:     dd LMR_FB
%ifdef TUNE
c_i10:      dd 10
c_i1000:    dd 1000
%endif

section .text
global _start

; ============================================================
; output buffer helpers
; ============================================================
ob_flush:
    mov rdx, [optr]
    sub rdx, obuf
    jz .e
    mov eax, 1
    mov edi, 1
    mov esi, obuf
    syscall
    mov qword [optr], obuf
.e: ret

ob_str:                         ; rsi = src, ecx = len
    mov rdi, [optr]
    rep movsb
    mov [optr], rdi
    ret

ob_ch:                          ; al = char
    mov rdi, [optr]
    mov [rdi], al
    inc rdi
    mov [optr], rdi
    ret

ob_num:                         ; rax = signed value
    push rbx
    mov rdi, [optr]
    test rax, rax
    jns .p
    mov byte [rdi], '-'
    inc rdi
    neg rax
.p: mov ebx, 10
    xor ecx, ecx
.d: xor edx, edx
    div rbx
    add edx, '0'
    push rdx
    inc ecx
    test rax, rax
    jnz .d
.w: pop rdx
    mov [rdi], dl
    inc rdi
    dec ecx
    jnz .w
    mov [optr], rdi
    pop rbx
    ret
%endif                          ; UNIT == 0

%macro OBS 2                    ; literal string + length
    mov esi, %1
    mov ecx, %2
    call ob_str
%endmacro

%if UNIT == 0
; OBMOVE pc: the body of ob_move (pc 0: the moving piece is read from the board) and of ob_move_pc (pc 1: it is in r9d)
%macro OBMOVE 1
    mov rax, [optr]
    mov ecx, edi
    and ecx, 127
    mov esi, ecx                ; from
    mov edx, ecx
    and edx, 7
    add dl, 'a'
    mov [rax], dl
    shr ecx, 4
    add cl, '1'
    mov [rax+1], cl
    mov ecx, edi
    shr ecx, 7
    and ecx, 127                ; to
    mov r8d, ecx
    mov edx, ecx
    and edx, 7
    add dl, 'a'
    mov [rax+2], dl
    shr ecx, 4
    add cl, '1'
    mov [rax+3], cl
    add rax, 4
%if %1
    mov edx, r9d
%else
    movzx edx, byte [board+rsi]
%endif
    and edx, 7
    cmp edx, 1
    jne %%done
    mov ecx, r8d
    and ecx, 0xF0
    cmp ecx, 0x70
    je %%pr
    test ecx, ecx
    jnz %%done
%%pr:
    mov ecx, edi
    shr ecx, 14
    movzx edx, byte [promochars+rcx]
    mov [rax], dl
    inc rax
%%done:
    mov [optr], rax
    ret
%endmacro
; ob_move(edi = move) - call while the position is still the one the move is played from
ob_move:
    OBMOVE 0
%if SMP == 0
; ob_move_pc(edi = move, r9d = the piece that makes it): for the thread units k >= 1 of the single-thread test builds (-DUNITTEST),
; which print their own lines from their own board: ob_move reads unit 0's board, so the promotion letter would follow that board.
ob_move_pc:
    OBMOVE 1
%endif
section .data
promochars: db "nbrq"
section .text

gettime_ms:                     ; -> rax = monotonic milliseconds
    mov eax, 228
    mov edi, 1
    mov esi, tsbuf
    syscall
    mov rax, [tsbuf]
    imul rax, 1000
    mov rcx, rax
    mov rax, [tsbuf+8]
    xor edx, edx
    mov esi, 1000000
    div rsi
    add rax, rcx
    ret

; ============================================================
; one-time initialisation
; ============================================================
init_zob:
    mov rax, 0x123456789ABCDEF1
    mov r8, 0x9E3779B97F4A7C15
    mov r9, 0xBF58476D1CE4E5B9
    mov r10, 0x94D049BB133111EB
    xor ecx, ecx
.l: add rax, r8
    mov rdx, rax
    mov rsi, rdx
    shr rsi, 30
    xor rdx, rsi
    imul rdx, r9
    mov rsi, rdx
    shr rsi, 27
    xor rdx, rsi
    imul rdx, r10
    mov rsi, rdx
    shr rsi, 31
    xor rdx, rsi
    mov [zobp+rcx*8], rdx
    inc ecx
    cmp ecx, 2048+16+8+1
    jl .l
    ret

%if CYCLE
; init_cycle: the cuckoo table of CYCLE.  Every unordered pair of squares that a knight, bishop, rook, queen or king can step between on an
; empty board, for both colours: 3668 entries, each at (key & 8191) or ((key >> 16) & 8191).  eax = number of entries
init_cycle:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    xor r15d, r15d                  ; entries
    xor r12d, r12d                  ; piece code
.pc:mov eax, r12d
    and eax, 7
    cmp eax, 2
    jb .pn
    cmp eax, 6
    ja .pn
    xor r13d, r13d                  ; square a
.sq:test r13d, 0x88
    jnz .sn
    mov eax, r12d
    and eax, 7
    mov rbp, [ptab+rax*8]           ; directions of the piece
    mov ebx, [pcnt+rax*4]
.dr:dec ebx
    js .sn
    movsx r14d, byte [rbp+rbx]      ; step
    mov r11d, r13d
.st:add r11d, r14d
    test r11d, 0x88
    jnz .dr
    cmp r11d, r13d
    jb .nx                          ; each pair once: from its lower square
    mov eax, r12d
    shl eax, 7
    lea ecx, [rax+r13]
    lea edx, [rax+r11]
    mov rdi, [zobp+rcx*8]
    xor rdi, [zobp+rdx*8]
    xor rdi, [zobs]
    mov esi, r11d
    shl esi, 8
    or esi, r13d
    lea eax, [r13+r14]
    cmp eax, r11d
    je .ad                          ; neighbours, or a knight's step: nothing between
    mov eax, r14d                   ; (signed: the upper half of the entry)
    shl eax, 16
    or esi, eax
.ad:inc r15d
    mov ecx, edi
    and ecx, 8191
.in:xchg rdi, [cyc_key+rcx*8]
    xchg esi, [cyc_mv+rcx*4]
    test rdi, rdi
    jz .nx
    mov eax, edi                    ; the entry that was here moves to its other place
    and eax, 8191
    mov edx, edi
    shr edx, 16
    and edx, 8191
    cmp ecx, eax
    cmove eax, edx
    mov ecx, eax
    jmp .in
.nx:mov eax, r12d
    and eax, 7
    cmp eax, 2
    je .dr                          ; a knight and a king take one step
    cmp eax, 6
    jne .st
    jmp .dr
.sn:inc r13d
    cmp r13d, 128
    jb .sq
.pn:inc r12d
    cmp r12d, 16
    jb .pc
    mov eax, r15d
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
%endif

; lmrtab[d*64+m] = floor(0.788 + log2(d)*log2(m)*0.194)
init_lmr:
    push rbx
    push rbp
    mov ebx, 1
.d: mov ebp, 1
.m: fld1
    mov [tsbuf], ebx
    fild dword [tsbuf]
    fyl2x
    fld1
    mov [tsbuf], ebp
    fild dword [tsbuf]
    fyl2x
    fmulp
%ifdef TUNE
    TUSE 71
    TUSE 72
    fimul dword [tunetab+72*4]      ; -DTUNE: * T72 / 10000 + T71 / 1000 (defaults LMR_TF and LMR_TB: the curve below)
    fidiv dword [c_i10]
    fiadd dword [tunetab+71*4]
    fidiv dword [c_i1000]
%else
    fmul dword [c_lmr]
    fadd dword [c_lmrb]
%endif
    fisttp dword [tsbuf]
    mov eax, [tsbuf]
%ifdef TUNE
    test eax, eax                   ; -DTUNE: any T71 / T72 gives a table entry in 0 .. 63
    jns .t0
    xor eax, eax
.t0:cmp eax, 63
    jle .t1
    mov eax, 63
.t1:
%endif
    mov ecx, ebx
    shl ecx, 6
    add ecx, ebp
    mov [lmrtab+rcx], al
    inc ebp
    cmp ebp, 64
    jl .m
    inc ebx
    cmp ebx, 64
    jl .d
    pop rbp
    pop rbx
    ret

; ============================================================
; state recomputation (used after FEN loading and by the verifier)
; ============================================================
%endif                          ; UNIT == 0 (opened again after pair_verify: with PAIRVERIFY every unit has recompute_all and pair_verify)
%ifdef PAIRVERIFY
%define PV_ALLUNITS 1
%else
%define PV_ALLUNITS 0
%endif
%if EV_KZONE
%define KZMIRR 0x470                ; piece << 7 | square: the other colour and the vertically mirrored square
%endif
%if (UNIT == 0) || PV_ALLUNITS
recompute_all:
%if BB
    push rdi
    xor eax, eax
    mov ecx, 18
    mov edi, bbp                ; bbp (16 qwords) and bbc (2 qwords) are contiguous
    rep stosq
%endif
    mov qword [cnt], 0
    mov qword [cnt+8], 0
    xor r8d, r8d
    xor r9d, r9d                ; mg
    xor r10d, r10d              ; eg
    xor r11d, r11d              ; phase
    xor ecx, ecx
.l: test cl, 0x88
    jnz .n
    movzx eax, byte [board+rcx]
    test eax, eax
    jz .n
    inc byte [cnt+rax]
%if BB
    mov edi, ecx
    and edi, 7
    lea esi, [rcx+rdi]
    shr esi, 1                  ; 0..63
    xor edx, edx
    bts rdx, rsi
    or [bbp+rax*8], rdx
    mov edi, eax
    and edi, 8
    or [bbc+rdi], rdx
%endif
    mov edx, eax
    shl edx, 7
    add edx, ecx
    xor r8, [zobp+rdx*8]
    movsx esi, word [mgt+rdx*2]
    add r9d, esi
    movsx esi, word [egt+rdx*2]
    add r10d, esi
    movzx esi, byte [phasew+rax]
    add r11d, esi
%if EV_PAIRS
    mov esi, eax                    ; the pairs of this piece with the pieces placed so far (bbp / bbc are filled in this loop)
    push rax
    call pair_sum
    movsx edx, ax
    sub eax, edx
    sar eax, 16
    add r9d, edx
    add r10d, eax
    pop rax
%endif
    cmp eax, 6
    jne .k2
    mov [ksq], ecx
.k2:cmp eax, 14
    jne .n
    mov [ksq+4], ecx
.n: inc ecx
    cmp ecx, 128
    jl .l
    mov eax, [castle]
    xor r8, [zobc+rax*8]
    mov eax, [epsq]
    test eax, eax
    jz .ne
    and eax, 7
    xor r8, [zobe+rax*8]
.ne:cmp dword [stm], 0
    je .w
    xor r8, [zobs]
.w: mov [hashk], r8
%if EV_KZONE
    mov eax, [ksq]                  ; the king-zone values of every piece: r8 = the part of kztab for the white king, rdi = for the black king
    mov r8d, [kzoff+rax*4]          ; (its square mirrored; its values count for Black)
    add r8, kztab
    mov eax, [ksq+4]
    xor eax, 0x70
    mov edi, [kzoff+rax*4]
    add rdi, kztab
    xor esi, esi
    xor ecx, ecx
.kz:test cl, 0x88
    jnz .kn
    movzx eax, byte [board+rcx]
    test eax, eax
    jz .kn
    shl eax, 7
    add eax, ecx
    add esi, [r8+rax*4]
    xor eax, KZMIRR
    sub esi, [rdi+rax*4]
.kn:inc ecx
    cmp ecx, 128
    jb .kz
    movsx eax, si
    sub esi, eax
    sar esi, 16
    add r9d, eax
    add r10d, esi
%endif
    mov [mgsc], r9d
    mov [egsc], r10d
    mov [phase], r11d
%if PAIRS_LAZY && PAIRBREAK != 6
    mov byte [pend], 0
%endif
%if BB
    pop rdi
%endif
    ret

%ifdef PAIRVERIFY
; pair_verify (test build -DPAIRVERIFY): the position block with its pending pair sum added must equal the block recompute_all builds from the
; board; pend is 0 or 1, and 1 only after a move domove marked lazy.  The block is put back as it was (pend and the incomplete scores
; included), so the search goes on unchanged.  Keeps every register and the flags; exit code 22 on a difference.
%define PVBLK (pos_end - pos_start)
pair_verify:
    pushfq
    push rax
    push rcx
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    cld
%if PAIRS_LAZY
    movzx eax, byte [pend]
    cmp eax, 1
    ja .bad
    jb .inv
    mov eax, [gply]
    test eax, eax
    jz .bad                         ; a pending sum without a move behind it
    dec eax
    shl eax, 5
    cmp byte [ustack+rax+29], 1
    jne .bad                        ; pending, but ustack[gply - 1] is no lazy move
.inv:
%endif
    mov esi, pos_start
    mov edi, pvsave
    mov ecx, PVBLK / 8
    rep movsq                       ; S = the block as it is
%if PAIRS_LAZY
    cmp byte [pend], 0
    je .nf
    call pair_flush
.nf:
%endif
    mov esi, pos_start
    mov edi, pvsave + PVBLK
    mov ecx, PVBLK / 8
    rep movsq                       ; T = the block with the pending sum added
    call recompute_all
    mov esi, pos_start
    mov edi, pvsave + PVBLK
    mov ecx, PVBLK / 8
    repe cmpsq
    jne .bad
    mov esi, pvsave
    mov edi, pos_start
    mov ecx, PVBLK / 8
    rep movsq                       ; back to S
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rdx
    pop rcx
    pop rax
    popfq
    ret
.bad:
%ifdef WIN
    mov eax, 60                     ; exit -> ExitProcess
%else
    mov eax, 231                    ; exit_group
%endif
    mov edi, 22
    syscall
%endif
%endif                          ; (UNIT == 0) || PV_ALLUNITS
%if UNIT == 0

verify_state:
%if PAIRS_LAZY
    cmp byte [pend], 0
    je .pf
    call pair_flush                 ; the sums to compare are the complete ones
.pf:
%endif
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov r12, [hashk]
    mov r13d, [mgsc]
    mov r14d, [egsc]
    mov r15d, [phase]
    mov ebx, [ksq]
    mov ebp, [ksq+4]
    push qword [cnt]
    push qword [cnt+8]
%if BB
    mov esi, bbp
    mov edi, bbsave
    mov ecx, 18
    rep movsq                   ; keep the incrementally maintained bitboards
%endif
    call recompute_all
    pop rax
    pop rdx
    cmp rax, [cnt+8]
    jne .bad
    cmp rdx, [cnt]
    jne .bad
    cmp r12, [hashk]
    jne .bad
    cmp r13d, [mgsc]
    jne .bad
    cmp r14d, [egsc]
    jne .bad
    cmp r15d, [phase]
    jne .bad
    cmp ebx, [ksq]
    jne .bad
    cmp ebp, [ksq+4]
    jne .bad
%if BB
    mov esi, bbp
    mov edi, bbsave
    mov ecx, 18
    repe cmpsq                  ; incremental bitboards == bitboards rebuilt from the mailbox
    jne .bad
    call verify_gen             ; bitboard gen == gen_88 (move sets), see_ge monotone
    test eax, eax
    jnz .bad
    xor ebx, ebx                ; every square, both colours: bitboard attacked() == mailbox attacked_88()
.xc:test bl, 0x88
    jnz .xn
    xor ebp, ebp
.xk:mov edi, ebx
    mov esi, ebp
    call attacked_88
    mov r12d, eax
    mov edi, ebx
    mov esi, ebp
    call attacked
    cmp eax, r12d
    jne .bad
    add ebp, 8
    cmp ebp, 16
    jl .xk
.xn:inc ebx
    cmp ebx, 128
    jl .xc
%endif
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
.bad:
    OBS s_verfail, s_verfail_l
    call ob_flush
%ifdef WIN
    mov eax, 60
%else
    mov eax, 231                ; exit_group (see p5_main .exit)
%endif
    mov edi, 2
    syscall

; ============================================================
; FEN loading.  rsi = zero-terminated string; returns rsi after the last field read
; ============================================================
setfen:
    push rbx
%if TM_CURVE
    mov dword [fullm0], 0       ; game ply of the position (TM_CURVE): 0 unless the FEN has a fullmove number
%endif
    ; clear board
    xor eax, eax
    mov ecx, 16
    mov edi, board
    rep stosq
    xor ebx, ebx                ; square
    mov r8d, 7                  ; rank
.pl:movzx eax, byte [rsi]
    inc rsi
    cmp al, ' '
    je .side
    test al, al
    jz .side
    cmp al, '/'
    jne .nsl
    dec r8d
    xor ebx, ebx
    jmp .pl
.nsl:
    cmp al, '1'
    jb .piece
    cmp al, '8'
    ja .piece
    sub eax, '0'
    add ebx, eax
    jmp .pl
.piece:
    xor ecx, ecx
    mov edx, eax
    cmp al, 'a'
    jb .upper
    sub edx, 32
    mov ecx, 8
.upper:
    ; edx = uppercase letter
    xor edi, edi
.fp:cmp byte [pchars+rdi], dl
    je .got
    inc edi
    cmp edi, 8
    jl .fp
    jmp .pl
.got:
    or edi, ecx                 ; piece code
    cmp ebx, 8                  ; ignore squares outside the board (malformed FEN)
    jae .skip
    cmp r8d, 7
    ja .skip
    mov eax, edi                ; a pawn on rank 1 or 8 (malformed FEN) is dropped: the endgame rules of eval.asm look at the
    and eax, 7                  ; square in front of a pawn, which would lie outside ev_dtab
    cmp eax, 1
    jne .put
    test r8d, r8d
    jz .skip
    cmp r8d, 7
    je .skip
.put:
    mov eax, r8d
    shl eax, 4
    add eax, ebx
    mov [board+rax], dil
.skip:
    inc ebx
    jmp .pl
.side:
    movzx eax, byte [rsi]
    xor ecx, ecx
    cmp al, 'b'
    jne .sd
    mov ecx, 8
.sd:mov [stm], ecx
    add rsi, 2
    ; castling
    xor edx, edx
.cs:movzx eax, byte [rsi]
    inc rsi
    cmp al, ' '
    je .ep
    test al, al
    jz .ep
    cmp al, 'K'
    jne .c1
    or edx, 1
.c1:cmp al, 'Q'
    jne .c2
    or edx, 2
.c2:cmp al, 'k'
    jne .c3
    or edx, 4
.c3:cmp al, 'q'
    jne .cs
    or edx, 8
    jmp .cs
.ep:mov [castle], edx
    xor eax, eax
    mov [epsq], eax
    movzx ecx, byte [rsi]
    cmp cl, '-'
    je .epd
    cmp cl, 'a'
    jb .epd
    sub ecx, 'a'
    cmp ecx, 7                  ; file a..h
    ja .epd
    movzx edx, byte [rsi+1]
    mov eax, [stm]              ; the ep square lies on rank 6 when White is to move, on rank 3 when Black is
    shr eax, 3
    lea eax, [rax+rax*2]
    neg eax
    add eax, '6'
    cmp edx, eax
    jne .epd                    ; anything else would index outside the board in gen / domove: ignored
    sub edx, '1'
    shl edx, 4
    add edx, ecx
    inc rsi
    ; kept only when the square is empty, the pawn that made the double step stands behind it and a pawn of the side to move can
    ; capture it (.fin: legally; the rule of domove): otherwise the key would differ from that of the same position reached by moves, and gen
    ; would write a capture that does not exist
    cmp byte [board+rdx], 0
    jne .epd
    mov eax, [stm]
    lea r8d, [rdx-16]           ; the square of the pawn that made the double step
    test eax, eax
    jz .epw
    lea r8d, [rdx+16]
.epw:
    mov ecx, eax
    xor ecx, 8
    or ecx, 1                   ; its code
    cmp [board+r8], cl
    jne .epd
    or eax, 1                   ; the pawn of the side to move
    lea ecx, [r8-1]
    test cl, 0x88
    jnz .epr
    cmp [board+rcx], al
    je .eps
.epr:
    lea ecx, [r8+1]
    test cl, 0x88
    jnz .epd
    cmp [board+rcx], al
    jne .epd
.eps:
    mov [epsq], edx
.epd:
    inc rsi
    cmp byte [rsi], ' '
    jne .hm
    inc rsi
.hm:
    xor eax, eax
    mov [halfm], eax
    movzx ecx, byte [rsi]
    sub ecx, '0'
    cmp ecx, 9
    ja .fin
.hl:movzx ecx, byte [rsi]
    sub ecx, '0'
    cmp ecx, 9
    ja .hd
    imul eax, 10
    add eax, ecx
    inc rsi
    jmp .hl
.hd:mov [halfm], eax
    cmp byte [rsi], ' '
    jne .fin
    inc rsi
%if TM_CURVE
    xor edx, edx                ; the fullmove number -> game ply of the position (fullm0, TM_CURVE)
.fl:movzx ecx, byte [rsi]
    sub ecx, '0'
    cmp ecx, 9
    ja .flz
    inc rsi
    cmp edx, 100000
    jae .fl                     ; (absurd numbers: the digits are skipped, the value stays bounded)
    imul edx, 10
    add edx, ecx
    jmp .fl
.flz:
    test edx, edx
    jz .fin
    dec edx
    add edx, edx                ; 2 * (fullmove - 1)
    mov eax, [stm]
    shr eax, 3
    add edx, eax                ; + 1 with Black to move
    mov [fullm0], edx
%else
.fl:movzx ecx, byte [rsi]
    sub ecx, '0'
    cmp ecx, 9
    ja .fin
    inc rsi
    jmp .fl
%endif
.fin:
    mov dword [gply], 0
    mov dword [ply], 0
    cmp dword [epsq], 0         ; no legal en passant capture: no square, as after a move (domove)
    je .epn
    call recompute_all          ; ep_legal reads the king squares and the bitboards
    mov edi, [stm]
    call ep_legal
    test eax, eax
    jnz .epk
    mov [epsq], eax             ; 0: the key is made again without the file
.epn:
    call recompute_all
.epk:
    pop rbx
    ret
%endif                          ; UNIT == 0 (ob_move .. setfen)

; ============================================================
; attacked(edi = square, esi = attacking colour 0/8) -> eax = 1 if attacked
; clobbers: eax ecx edx esi r8 r9 r10 r11
; ============================================================
%if (UNIT == 0) || (BB == 0)       ; BB=1: attacked_88 is the verify reference (unit 0 only); BB=0: it is attacked() itself
%if BB
attacked_88:                    ; mailbox version, kept for the verify cross-check
%else
attacked:
%endif
    lea r9d, [rsi+1]            ; pawn code of attacker
    test esi, esi
    jnz .bp
    lea ecx, [rdi-15]
    test cl, 0x88
    jnz .w2
    cmp byte [board+rcx], r9b
    je .yes
.w2:lea ecx, [rdi-17]
    test cl, 0x88
    jnz .np
    cmp byte [board+rcx], r9b
    je .yes
    jmp .np
.bp:lea ecx, [rdi+15]
    test cl, 0x88
    jnz .b2
    cmp byte [board+rcx], r9b
    je .yes
.b2:lea ecx, [rdi+17]
    test cl, 0x88
    jnz .np
    cmp byte [board+rcx], r9b
    je .yes
.np:
    lea r9d, [rsi+2]            ; knight
    xor edx, edx
.kn:movsx eax, byte [knightoff+rdx]
    lea ecx, [rdi+rax]
    test cl, 0x88
    jnz .kn2
    cmp byte [board+rcx], r9b
    je .yes
.kn2:
    inc edx
    cmp edx, 8
    jl .kn
    lea r9d, [rsi+6]            ; king
    xor edx, edx
.kg:movsx eax, byte [kingoff+rdx]
    lea ecx, [rdi+rax]
    test cl, 0x88
    jnz .kg2
    cmp byte [board+rcx], r9b
    je .yes
.kg2:
    inc edx
    cmp edx, 8
    jl .kg
    lea r9d, [rsi+3]            ; bishop
    lea r10d, [rsi+5]           ; queen
    xor edx, edx
.bd:movsx eax, byte [bishoff+rdx]
    mov ecx, edi
.bs:add ecx, eax
    test cl, 0x88
    jnz .bn
    movzx r11d, byte [board+rcx]
    test r11d, r11d
    jz .bs
    cmp r11d, r9d
    je .yes
    cmp r11d, r10d
    je .yes
.bn:inc edx
    cmp edx, 4
    jl .bd
    lea r9d, [rsi+4]            ; rook
    xor edx, edx
.rd:movsx eax, byte [rookoff+rdx]
    mov ecx, edi
.rs:add ecx, eax
    test cl, 0x88
    jnz .rn
    movzx r11d, byte [board+rcx]
    test r11d, r11d
    jz .rs
    cmp r11d, r9d
    je .yes
    cmp r11d, r10d
    je .yes
.rn:inc edx
    cmp edx, 4
    jl .rd
    xor eax, eax
    ret
.yes:
    mov eax, 1
    ret
%endif

%if (SEE_ANY) && (BB == 0)      ; the BB build has its own see_ge (p2b_bb.asm)
; ============================================================
; see_lva(edi = square, esi = colour 0/8) -> eax = square of the least valuable piece of that colour attacking
; the square (-1 if none), edx = its piece code.  Pieces are read from the board as it is NOW, so pieces taken
; off the board by see_ge uncover x-ray attackers by themselves.  Order: P N B R Q K.
; clobbers: eax ecx edx r8 r9 r10 r11
; ============================================================
see_lva:
    lea r9d, [rsi+1]            ; own pawn code
    test esi, esi
    jnz .bp
    lea ecx, [rdi-15]
    test cl, 0x88
    jnz .w2
    cmp byte [board+rcx], r9b
    je .got
.w2:lea ecx, [rdi-17]
    test cl, 0x88
    jnz .kn
    cmp byte [board+rcx], r9b
    je .got
    jmp .kn
.bp:lea ecx, [rdi+15]
    test cl, 0x88
    jnz .b2
    cmp byte [board+rcx], r9b
    je .got
.b2:lea ecx, [rdi+17]
    test cl, 0x88
    jnz .kn
    cmp byte [board+rcx], r9b
    je .got
.kn:lea r9d, [rsi+2]            ; knight
    xor edx, edx
.k1:movsx eax, byte [knightoff+rdx]
    lea ecx, [rdi+rax]
    test cl, 0x88
    jnz .k2
    cmp byte [board+rcx], r9b
    je .got
.k2:inc edx
    cmp edx, 8
    jl .k1
    lea r9d, [rsi+3]            ; bishop
    lea r10d, [rsi+5]           ; queen
    mov r8d, -1                 ; first queen seen on a ray
    xor edx, edx
.bd:movsx eax, byte [bishoff+rdx]
    mov ecx, edi
.bs:add ecx, eax
    test cl, 0x88
    jnz .bn
    movzx r11d, byte [board+rcx]
    test r11d, r11d
    jz .bs
    cmp r11d, r9d
    je .got
    cmp r11d, r10d
    jne .bn
    mov r8d, ecx
.bn:inc edx
    cmp edx, 4
    jl .bd
    lea r9d, [rsi+4]            ; rook
    xor edx, edx
.rd:movsx eax, byte [rookoff+rdx]
    mov ecx, edi
.rs:add ecx, eax
    test cl, 0x88
    jnz .rn
    movzx r11d, byte [board+rcx]
    test r11d, r11d
    jz .rs
    cmp r11d, r9d
    je .got
    cmp r11d, r10d
    jne .rn
    mov r8d, ecx
.rn:inc edx
    cmp edx, 4
    jl .rd
    test r8d, r8d
    js .kg
    mov ecx, r8d                ; queen
    mov r9d, r10d
    jmp .got
.kg:lea r9d, [rsi+6]            ; king
    xor edx, edx
.g1:movsx eax, byte [kingoff+rdx]
    lea ecx, [rdi+rax]
    test cl, 0x88
    jnz .g2
    cmp byte [board+rcx], r9b
    je .got
.g2:inc edx
    cmp edx, 8
    jl .g1
    mov eax, -1
    ret
.got:
    mov eax, ecx
    mov edx, r9d
    ret

; ============================================================
; see_ge(edi = move, esi = threshold) -> eax = 1 if the static exchange value of the move is >= threshold.
; Swap loop in the null-window form, values from pvalue (P100 N320 B330 R500 Q900).
; Not modelled: pins (a pinned piece may "capture"), promotion and en passant (the move counts as 0).
; The captured pieces are taken off the board while the exchange is played out and put back before returning.
; Preserves everything except eax ecx edx esi edi r8-r11.
; ============================================================
see_ge:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov ebp, esi                ; threshold
    mov r12d, edi
    shr r12d, 7
    and r12d, 127               ; to
    and edi, 127                ; from
    xor ebx, ebx                ; number of pieces taken off the board (saved on the stack)
    movzx eax, byte [board+rdi] ; mover
    movzx ecx, byte [board+r12] ; victim
    mov edx, eax
    and edx, 7
    cmp edx, 1
    jne .norm
    mov edx, r12d
    and edx, 0xF0
    jz .special                 ; pawn reaching the last rank: promotion
    cmp edx, 0x70
    je .special
    test ecx, ecx
    jnz .norm
    mov edx, r12d
    sub edx, edi
    test dl, 1
    jnz .special                ; diagonal pawn step onto an empty square: en passant
.norm:
    mov r13d, [pvalue+rcx*4]
    sub r13d, ebp               ; swap = value(victim) - threshold
    js .lose
    mov edx, [pvalue+rax*4]
    sub edx, r13d
    mov r13d, edx               ; swap = value(mover) - swap
    jle .win
    mov r15d, eax
    and r15d, 8                 ; colour of the mover
    shl eax, 8
    or eax, edi
    push rax                    ; remember (piece << 8 | square), then lift the mover off the board
    inc ebx
    mov byte [board+rdi], 0
    mov r14d, 1                 ; res
.loop:
    xor r15d, 8                 ; side to recapture
    mov edi, r12d
    mov esi, r15d
    call see_lva
    test eax, eax
    js .done                    ; no recapture: res stands
    xor r14d, 1
    mov ecx, edx
    and ecx, 7
    cmp ecx, 6
    je .king
    neg r13d
    add r13d, [pvalue+rdx*4]    ; swap = value(piece) - swap
    cmp r13d, r14d
    jl .done
    mov ecx, edx
    shl ecx, 8
    or ecx, eax
    push rcx
    inc ebx
    mov byte [board+rax], 0
    jmp .loop
.king:                          ; the king may only take when nothing of the other side still attacks the square
    mov ecx, edx
    shl ecx, 8
    or ecx, eax
    push rcx
    inc ebx
    mov byte [board+rax], 0
    mov edi, r12d
    mov esi, r15d
    xor esi, 8
    call attacked
    test eax, eax
    jz .done
    xor r14d, 1
    jmp .done
.special:                       ; promotion / en passant: static value taken as 0
    xor r14d, r14d
    test ebp, ebp
    setle r14b
    jmp .done
.lose:
    xor r14d, r14d
    jmp .done
.win:
    mov r14d, 1
.done:
    test ebx, ebx
    jz .ret
.rs:pop rax                     ; put every taken piece back
    mov ecx, eax
    and ecx, 255
    shr eax, 8
    mov [board+rcx], al
    dec ebx
    jnz .rs
.ret:
    mov eax, r14d
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
%endif

; ============================================================
; gen(rdi = out buffer of dwords, esi = mode) -> rax = end
; mode 0: all pseudo-legal moves; mode 1: captures, en passant, queen promotions
; move = from | to<<7 | promo<<14   (promo 0=N 1=B 2=R 3=Q)
; ============================================================
%macro EMITPROMO 0              ; from = ebx, to = ecx
    mov edx, ecx
    shl edx, 7
    or edx, ebx
    lea eax, [rdx+(3<<14)]
    mov [r15], eax
    add r15, 4
    test r14d, r14d
    jnz %%d
    lea eax, [rdx+(2<<14)]
    mov [r15], eax
    lea eax, [rdx+(1<<14)]
    mov [r15+4], eax
    mov [r15+8], edx
    add r15, 12
%%d:
%endmacro

%macro PAWNCAP 1
    lea ecx, [rbx+r8+%1]
    test cl, 0x88
    jnz %%no
    movzx edx, byte [board+rcx]
    test edx, edx
    jz %%ep
    and edx, 8
    cmp edx, r12d
    je %%no
    mov eax, ecx
    and eax, 0xF0
    cmp eax, r9d
    jne %%plain
    EMITPROMO
    jmp %%no
%%plain:
    mov edx, ecx
    shl edx, 7
    or edx, ebx
    mov [r15], edx
    add r15, 4
    jmp %%no
%%ep:
    mov eax, [epsq]
    test eax, eax
    jz %%no
    cmp ecx, eax
    jne %%no
    mov edx, ecx
    shl edx, 7
    or edx, ebx
    mov [r15], edx
    add r15, 4
%%no:
%endmacro

%macro CASTLEGEN 6              ; base, kbit, qbit, enemy colour, king code, rook code
    mov eax, [castle]
    test eax, %2
    jz %%q
    cmp byte [board+%1+5], 0
    jne %%q
    cmp byte [board+%1+6], 0
    jne %%q
    cmp byte [board+%1+4], %5
    jne %%q
    cmp byte [board+%1+7], %6
    jne %%q
    mov edi, %1+4
    mov esi, %4
    call attacked
    test eax, eax
    jnz %%q
    mov edi, %1+5
    mov esi, %4
    call attacked
    test eax, eax
    jnz %%q
    mov dword [r15], ((%1+6)<<7)|(%1+4)
    add r15, 4
%%q:
    mov eax, [castle]
    test eax, %3
    jz %%end
    cmp byte [board+%1+3], 0
    jne %%end
    cmp byte [board+%1+2], 0
    jne %%end
    cmp byte [board+%1+1], 0
    jne %%end
    cmp byte [board+%1+4], %5
    jne %%end
    cmp byte [board+%1+0], %6
    jne %%end
    mov edi, %1+4
    mov esi, %4
    call attacked
    test eax, eax
    jnz %%end
    mov edi, %1+3
    mov esi, %4
    call attacked
    test eax, eax
    jnz %%end
    mov dword [r15], ((%1+2)<<7)|(%1+4)
    add r15, 4
%%end:
%endmacro

%if (UNIT == 0) || (BB == 0)       ; BB=1: gen_88 is the verify reference (unit 0 only); BB=0: it is gen() itself
%if BB
gen_88:                         ; mailbox generator, reference for the verify cross-check (gen is in p2b_bb.asm)
%else
gen:
%endif
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov r15, rdi
    mov r14d, esi
    mov r12d, [stm]
    xor ebx, ebx
.sq:test bl, 0x88
    jnz .nsq
    movzx eax, byte [board+rbx]
    test eax, eax
    jz .nsq
    mov ecx, eax
    and ecx, 8
    cmp ecx, r12d
    jne .nsq
    and eax, 7
    cmp eax, 1
    je .pawn
    mov r8d, eax
    mov r13, [ptab+rax*8]
    mov ebp, [pcnt+rax*4]
.dir:
    movsx eax, byte [r13]
    inc r13
    mov ecx, ebx
.step:
    add ecx, eax
    test cl, 0x88
    jnz .dnext
    movzx edx, byte [board+rcx]
    test edx, edx
    jz .empty
    and edx, 8
    cmp edx, r12d
    je .dnext
    mov edx, ecx
    shl edx, 7
    or edx, ebx
    mov [r15], edx
    add r15, 4
    jmp .dnext
.empty:
    test r14d, r14d
    jnz .nq
    mov edx, ecx
    shl edx, 7
    or edx, ebx
    mov [r15], edx
    add r15, 4
.nq:cmp r8d, 3
    jb .dnext
    cmp r8d, 5
    ja .dnext
    jmp .step
.dnext:
    dec ebp
    jnz .dir
    jmp .nsq
.pawn:
    mov r8d, 16
    mov r9d, 0x70
    mov r10d, 0x10
    test r12d, r12d
    jz .pw
    mov r8d, -16
    xor r9d, r9d
    mov r10d, 0x60
.pw:lea ecx, [rbx+r8]
    cmp byte [board+rcx], 0
    jne .pcap
    mov eax, ecx
    and eax, 0xF0
    cmp eax, r9d
    jne .quiet
    EMITPROMO
    jmp .pcap
.quiet:
    test r14d, r14d
    jnz .pcap
    mov edx, ecx
    shl edx, 7
    or edx, ebx
    mov [r15], edx
    add r15, 4
    mov eax, ebx
    and eax, 0xF0
    cmp eax, r10d
    jne .pcap
    add ecx, r8d
    cmp byte [board+rcx], 0
    jne .pcap
    mov edx, ecx
    shl edx, 7
    or edx, ebx
    mov [r15], edx
    add r15, 4
.pcap:
    PAWNCAP -1
    PAWNCAP 1
.nsq:
    inc ebx
    cmp ebx, 128
    jl .sq
    test r14d, r14d
    jnz .done
    test r12d, r12d
    jnz .blk
    CASTLEGEN 0, 1, 2, 8, 6, 4
    jmp .done
.blk:
    CASTLEGEN 0x70, 4, 8, 0, 14, 12
.done:
    mov rax, r15
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
%endif

; ============================================================
; make / unmake
; ============================================================
%if EV_PAIRS
; pair_sum: esi = piece code, ecx = 0x88 square.  eax = packed (mg + 65536 * eg) sum of pairtab over every piece the bitboards hold (the entry of
; the piece with itself is 0, so it does not matter whether the piece is on the bitboards).  Clobbers rax and rdx only.
pair_sum:
    push rdi
    push r8
    push r9
    push r10
    mov eax, [pairra+rsi*4]
    lea rdi, [pairtab+rax]          ; row of the piece: pairtab[a][..]
    mov r9d, 119
    sub r9d, ecx                    ; 119 - s
    mov rax, [bbc]
    or rax, [bbc+8]                 ; every piece
    mov r10d, esi
    and r10d, 7
    cmp r10d, 1
    jne .a
    mov rdx, [bbp+8]
    or rdx, [bbp+72]
    not rdx
    and rax, rdx                    ; a pawn: pawn-pawn pairs are worth 0, leave the pawns out
.a: xor r8d, r8d
    test rax, rax
    jz .d
.l: xor edx, edx           ; false output dependency (Haswell / Broadwell)
    tzcnt rdx, rax
    lea r10, [rax-1]
    and rax, r10                    ; next piece (off the chain of the bit scan)
    movzx edx, byte [sq88tab+rdx]   ; 0..63 -> 0x88 square t
    movzx r10d, byte [board+rdx]
    mov r10d, [pairrb+r10*4]
    add edx, r9d                    ; t - s + 119
    add r10, rdi
    add r8d, [r10+rdx*4]
    test rax, rax
    jnz .l
.d: mov eax, r8d
    pop r10
    pop r9
    pop r8
    pop rdi
    ret
; pair_move: a piece leaves one square and a piece arrives on another, in one pass over the other pieces (the mover is on neither square: it
; is off the bitboards).  esi = piece that arrives (its code after a promotion), edi = piece that leaves, ecx = square it leaves, edx = square it arrives
; on.  eax = packed (mg + 65536 * eg) change of the pair sum.  Clobbers rax and rdx; ecx, esi, edi and every other register are kept.
pair_move:
    push rsi
    push rdi
    push r8
    push r10
    mov r10d, esi
    or r10d, edi
    and r10d, 7                     ; 1 = both are pawns (no promotion): pawn-pawn pairs are worth 0, so the pawns are left out
    mov eax, [pairra+rsi*4]
    lea rsi, [pairtab+rax]          ; row of the piece that arrives
    mov eax, 119
    sub eax, edx                    ; 119 - to
    lea rsi, [rsi+rax*4]            ; so that  [rsi + 1024 * b + 4 * t]  = pairtab[a][b][t - to + 119]
    mov eax, [pairra+rdi*4]
    lea rdi, [pairtab+rax]          ; row of the piece that leaves
    mov eax, 119
    sub eax, ecx
    lea rdi, [rdi+rax*4]
    mov rax, [bbc]
    or rax, [bbc+8]
    cmp r10d, 1
    jne .a
    mov rdx, [bbp+8]
    or rdx, [bbp+72]
    not rdx
    and rax, rdx                    ; every piece but the pawns
.a: xor r8d, r8d
    test rax, rax
    jz .d
.l: xor edx, edx           ; false output dependency (Haswell / Broadwell)
    tzcnt rdx, rax
    lea r10, [rax-1]
    and rax, r10                    ; next piece (off the chain of the bit scan)
    movzx edx, byte [sq88tab+rdx]   ; 0..63 -> 0x88 square t
    movzx r10d, byte [board+rdx]
    mov r10d, [pairrb+r10*4]
    lea r10, [r10+rdx*4]
    add r8d, [rsi+r10]
    sub r8d, [rdi+r10]
    test rax, rax
    jnz .l
.d: mov eax, r8d
    pop r10
    pop r8
    pop rdi
    pop rsi
    ret
%if PAIRS_LAZY
; pair_flush: add the pair sum of the last move to mgsc / egsc (pend = 1: domove left it out; the move was a plain move or capture, no castling, en passant or
; promotion).  The position is the one the move produced: the board and the bitboards are current, ustack[gply - 1] holds the move (+16), the captured piece (+18)
; and the mover (+28).  With B = the pieces the move did not touch, the change of the pair sum is  p(mover on 'to', B) - p(mover on 'from', B) - p(captured, B)
; - v(captured on 'to', mover on 'from'): the three row sums run in one pass over B (the mover is taken off the occupancy), v is one lookup.  The same
; integers as the immediate update of domove, in another order.  Clobbers rax, rcx, rdx and rsi; every other register is kept.
pair_flush:
    push rdi
    push r8
    push r9
    push r10
    push r11
    mov byte [pend], 0
    mov eax, [gply]
    dec eax
    shl eax, 5
    lea r11, [ustack+rax]
    movzx ecx, word [r11+16]
    mov edx, ecx
    shr edx, 7
    and edx, 127                    ; to
    and ecx, 127                    ; from
    movzx esi, byte [r11+28]        ; the mover (the same piece arrives: no promotion)
    movzx edi, byte [r11+18]        ; the captured piece, 0 = none
    mov eax, [pairra+rsi*4]
    lea r8, [pairtab+rax]           ; row of the mover
    mov eax, 119
    sub eax, edx
    lea r9, [r8+rax*4]              ; arrives on 'to':  [r9 + 1024 * b + 4 * t] = pairtab[mover][b][t - to + 119]
    mov eax, 119
    sub eax, ecx
    lea r8, [r8+rax*4]              ; leaves 'from'
    mov rax, [bbc]
    or rax, [bbc+8]                 ; every piece, the mover on 'to' among them
    mov r10d, edx
    and r10d, 7
    add r10d, edx
    shr r10d, 1                     ; 'to' as 0..63
    btr rax, r10                    ; B plus the captured piece's square is empty now: only B is left
    mov r10d, esi
    and r10d, 7
    cmp r10d, 1
    jne .a                          ; pawn-pawn pairs are worth 0: the pawns can be left out when the mover is a pawn and nothing but a pawn is captured
%if PAIRBREAK == 7
    jmp .xp
%endif
    test edi, edi
    jz .xp
    mov r10d, edi
    and r10d, 7
    cmp r10d, 1
    jne .a
.xp:mov r10, [bbp+8]
    or r10, [bbp+72]
    not r10
    and rax, r10
.a: test edi, edi
    jz .quiet
    mov r10d, [pairra+rdi*4]        ; the captured piece: its row sums over B, and its pair with the mover on 'from'
    lea r11, [pairtab+r10]
    mov r10d, 119
    sub r10d, edx
    lea rdi, [r11+r10*4]            ; captured piece on 'to'
    mov r10d, [pairrb+rsi*4]        ; the mover's column
    lea r11, [r11+r10]
    mov r10d, ecx
    sub r10d, edx
    movsxd r10, r10d                ; from - to is negative or positive
    mov r10d, [r11+r10*4+119*4]     ; pairtab[captured][mover][from - to + 119]
    xor esi, esi
    test rax, rax
    jz .c
.lc: xor edx, edx           ; false output dependency (Haswell / Broadwell)
    tzcnt rdx, rax
    lea rcx, [rax-1]
    and rax, rcx
    movzx edx, byte [sq88tab+rdx]
    movzx ecx, byte [board+rdx]
    mov ecx, [pairrb+rcx*4]
    lea rcx, [rcx+rdx*4]
    add esi, [r9+rcx]
    sub esi, [r8+rcx]
    sub esi, [rdi+rcx]
    test rax, rax
    jnz .lc
.c:
%if PAIRBREAK != 3
    sub esi, r10d
%endif
    jmp .d
.quiet:
    xor esi, esi
    test rax, rax
    jz .d
.lq: xor edx, edx           ; false output dependency (Haswell / Broadwell)
    tzcnt rdx, rax
    lea rcx, [rax-1]
    and rax, rcx
    movzx edx, byte [sq88tab+rdx]
    movzx ecx, byte [board+rdx]
    mov ecx, [pairrb+rcx*4]
    lea rcx, [rcx+rdx*4]
    add esi, [r9+rcx]
    sub esi, [r8+rcx]
    test rax, rax
    jnz .lq
.d: movsx edx, si
    sub esi, edx
    sar esi, 16
    add [mgsc], edx
    add [egsc], esi
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    ret
%endif
%endif
%macro PREMNP 0                 ; piece = esi, square = ecx: PREM without the pair sum
    mov rdx, rsi
    shl edx, 7
    add edx, ecx
    xor r12, [zobp+rdx*8]
    movsx eax, word [mgt+rdx*2]
    sub r13d, eax
    movsx eax, word [egt+rdx*2]
    sub r14d, eax
    movzx eax, byte [phasew+rsi]
    sub r15d, eax
    dec byte [cnt+rsi]
%if BB
    BBX rsi, ecx, rax, eax, rdx
%endif
    mov byte [board+rcx], 0
%endmacro
%macro PREM 0                   ; piece = esi, square = ecx
%if EV_PAIRS
    call pair_sum                   ; the pairs of this piece with every piece still on the board
    movsx edx, ax
    sub eax, edx
    sar eax, 16
    sub r13d, edx
    sub r14d, eax
%endif
    PREMNP
%endmacro
%macro PADDNP 0                ; piece = esi, square = ecx: PADD without the pair sum
    mov rdx, rsi
    shl edx, 7
    add edx, ecx
    xor r12, [zobp+rdx*8]
    movsx eax, word [mgt+rdx*2]
    add r13d, eax
    movsx eax, word [egt+rdx*2]
    add r14d, eax
    movzx eax, byte [phasew+rsi]
    add r15d, eax
    inc byte [cnt+rsi]
%if BB
    BBX rsi, ecx, rax, eax, rdx
%endif
    mov [board+rcx], sil
%endmacro
%macro PADD 0
%if EV_PAIRS
    call pair_sum
    movsx edx, ax
    sub eax, edx
    sar eax, 16
    add r13d, edx
    add r14d, eax
%endif
    PADDNP
%endmacro

%if EV_KZONE
; kz_rezone: the king of side r9d (0 White, 8 Black) goes from the zone with the offset eax to the zone with the offset ecx (kzoff): edx += the change of
; the values of every piece on the board (packed, White's view).  Clobbers rax, rcx, rsi, rdi, r8 and r10
kz_rezone:
    lea rsi, [kztab+rax]            ; old part
    lea rdi, [kztab+rcx]            ; new part
    push r9
    push r12
    push r13
    mov r12d, r9d
    neg r12d
    sbb r12d, r12d                  ; -1 for Black
    mov r13d, r12d
    and r13d, KZMIRR
    xor r9d, r9d
    mov r8, [bbc]
    or r8, [bbc+8]
.l: xor eax, eax           ; false output dependency (Haswell / Broadwell)
    tzcnt rax, r8
    lea rcx, [r8-1]
    and r8, rcx
    mov ecx, eax
    and ecx, 0x38
    add ecx, eax                    ; 0x88 square
    movzx eax, byte [board+rcx]
    shl eax, 7
    add eax, ecx
    xor eax, r13d
    add r9d, [rdi+rax*4]
    sub r9d, [rsi+rax*4]
    test r8, r8
    jnz .l
    xor r9d, r12d                   ; Black: the sign changes
    sub r9d, r12d
    add edx, r9d
    pop r13
    pop r12
    pop r9
    ret
%endif

; ep_legal(edi = 0 / 8: the side that may capture on [epsq] (not 0)) -> eax = 1 if a pawn of it can do so without leaving its king attacked.
; The capture is made on the bitboards (BB 0: on the board) for the test and taken back.  Clobbers rcx rdx rsi rdi r8 r10; keeps the rest
ep_legal:
    push rbx
    push rbp
    push r9
    push r11
    push r12
    push r13
    mov ebp, edi
    mov r12d, [epsq]
    lea r13d, [r12-16]
    test ebp, ebp
    jz .w
    lea r13d, [r12+16]          ; r13 = the pawn that made the double step
.w: lea ebx, [r13-1]            ; rbx = the square next to it: left, then right
.l: test bl, 0x88
    jnz .n
    lea eax, [rbp+1]
    cmp [board+rbx], al
    jne .n
    call .flip
    mov eax, ebp
    shr eax, 3
    mov edi, [ksq+rax*4]
    mov esi, ebp
    xor esi, 8
    call attacked
    mov r9d, eax
    call .flip
    xor eax, eax
    test r9d, r9d
    jz .yes
.n: add ebx, 2
    lea ecx, [r13+1]
    cmp ebx, ecx
    je .l
    xor eax, eax
    jmp .r
.yes:
    inc eax
.r: pop r13
    pop r12
    pop r11
    pop r9
    pop rbp
    pop rbx
    ret
.flip:                          ; the capture, or back; keeps r9
    lea edx, [rbp+1]            ; the capturing pawn
%if BB
    BBX rdx, ebx, rax, eax, r10
    BBX rdx, r12d, rax, eax, r10
    xor edx, 8                  ; the captured one
    BBX rdx, r13d, rax, eax, r10
%else
    xor [board+rbx], dl
    xor [board+r12], dl
    xor edx, 8
    xor [board+r13], dl
%endif
    ret

; domove(edi = move) -> eax = 1 if the move was legal (own king not attacked)
; The move is ALWAYS applied; the caller must call undomove afterwards.
domove:
%ifdef PAIRVERIFY
    call pair_verify                ; before pair_flush reads ustack[gply - 1]: a stale pend is stopped here, not by a wild read
%endif
%if PAIRS_LAZY && PAIRBREAK != 8
    cmp byte [pend], 0
    je .pn
    call pair_flush                 ; the position being left must carry its complete scores (they go to ustack); clobbers rax rcx rdx rsi, not rdi
.pn:
%endif
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov r9d, edi
    mov ebx, edi
    and ebx, 127                ; from
    mov ebp, edi
    shr ebp, 7
    and ebp, 127                ; to
    mov r10d, edi
    shr r10d, 14                ; promo
    mov eax, [gply]
    shl eax, 5
    lea r11, [ustack+rax]
    mov r12, [hashk]
    mov r13d, [mgsc]
    mov r14d, [egsc]
    mov r15d, [phase]
    mov [r11], r12
    mov [r11+8], r13d
    mov [r11+12], r14d
    mov [r11+24], r15d
    mov [r11+16], r9w
    mov eax, [castle]
    mov [r11+19], al
    mov r8d, [epsq]
    mov [r11+20], r8b
    mov edx, [halfm]
    mov [r11+22], dx
    inc dword [gply]
    xor r12, [zobc+rax*8]
    test r8d, r8d
    jz .a
    mov ecx, r8d
    and ecx, 7
    xor r12, [zobe+rcx*8]
.a: mov dword [epsq], 0
    xor r12, [zobs]
    movzx esi, byte [board+rbx]
    mov [r11+28], sil
    movzx edi, byte [board+rbp]
    mov eax, esi
    and eax, 8
    mov r9d, eax                ; mover colour bits
%if PAIRS_LAZY
    mov byte [r11+29], 0        ; 1 = this move leaves its pair sum to pair_flush: a plain move or capture (not castling, en passant, promotion)
    mov eax, esi
    and eax, 7
    cmp eax, 6
    je .lzk
    cmp eax, 1
    jne .lzo
%if PAIRBREAK != 4
    test r8d, r8d               ; a pawn: en passant (the code below: epsq set and 'to' = epsq) or a move to the last rank
    jz .lzp
    cmp ebp, r8d
    je .lzx
%endif
.lzp:
%if PAIRBREAK != 5
    mov eax, ebp
    and eax, 0xF0
    cmp eax, 0x70
    je .lzx
    test eax, eax
    jz .lzx
%endif
    jmp .lzo
.lzk:mov eax, ebp            ; a king: castling moves it two squares
    sub eax, ebx
    cmp eax, 2
    je .lzx
    cmp eax, -2
    je .lzx
.lzo:mov byte [r11+29], 1
.lzx:
%endif
    ; halfmove clock
    inc edx
    mov eax, esi
    and eax, 7
    cmp eax, 1
    je .reset
    test edi, edi
    jnz .reset
    mov [halfm], edx
    jmp .hm
.reset:
    mov dword [halfm], 0
.hm:
    cmp eax, 1
    jne .normcap
    test r8d, r8d
    jz .normcap
    cmp ebp, r8d
    jne .normcap
    ; en passant capture
    mov ecx, ebp
    test r9d, r9d
    jnz .epb
    sub ecx, 16
    jmp .epg
.epb:
    add ecx, 16
.epg:
    movzx esi, byte [board+rcx]
    mov [r11+18], sil
    PREM
    jmp .moveit
.normcap:
    mov byte [r11+18], 0
    test edi, edi
    jz .moveit
    mov [r11+18], dil
    mov esi, edi
    mov ecx, ebp
%if PAIRS_LAZY
    cmp byte [r11+29], 0
    je .cpm
    PREMNP                          ; the pair sum of the capture is added by pair_flush
    jmp .moveit
.cpm:
%endif
    PREM
.moveit:
    movzx esi, byte [r11+28]
    mov ecx, ebx
%if EV_PAIRS
    PREMNP                          ; the pairs of the mover are changed in one pass at .place (pair_move)
%else
    PREM
%endif
    mov eax, esi
    and eax, 7
    cmp eax, 1
    jne .place
    mov eax, ebp
    and eax, 0xF0
    cmp eax, 0x70
    je .promo
    test eax, eax
    jnz .place
.promo:
    lea esi, [r10+2]
    or esi, r9d
.place:
%if PAIRS_LAZY
    cmp byte [r11+29], 0
    je .pme
    mov ecx, ebp                    ; pair_flush adds the pair sum of this move
    PADDNP
    jmp .pmd
.pme:
%endif
%if EV_PAIRS
    mov ecx, ebx                    ; esi = piece that arrives (promoted piece), edi = the mover, from ebx to ebp
    mov edx, ebp
    movzx edi, byte [r11+28]
    call pair_move
    movsx edx, ax
    sub eax, edx
    sar eax, 16
    add r13d, edx
    add r14d, eax
    mov ecx, ebp
    PADDNP
%else
    mov ecx, ebp
    PADD
%endif
%if PAIRS_LAZY
.pmd:
%endif
    movzx eax, byte [r11+28]
    and eax, 7
    cmp eax, 6
    jne .nking
    mov eax, r9d
    shr eax, 3
    mov [ksq+rax*4], ebp
    mov eax, ebp
    sub eax, ebx
    cmp eax, 2
    je .ks
    cmp eax, -2
    jne .nking
    lea ecx, [rbx-4]
    lea r8d, [rbx-1]
    jmp .rk
.ks:lea ecx, [rbx+3]
    lea r8d, [rbx+1]
.rk:mov esi, 4
    or esi, r9d
%if EV_PAIRS
    PREMNP
    mov edi, esi                    ; the rook leaves ecx and arrives on r8d
    mov edx, r8d
    call pair_move
    movsx edx, ax
    sub eax, edx
    sar eax, 16
    add r13d, edx
    add r14d, eax
    mov ecx, r8d
    PADDNP
%else
    PREM
    mov ecx, r8d
    mov esi, 4
    or esi, r9d
    PADD
%endif
.nking:
%if EV_KZONE
    ; king-zone values: the pieces that moved, with the zones the kings had before the move
    movzx esi, byte [r11+28]
    mov eax, [ksq]
    mov ecx, [ksq+4]
    cmp esi, 6                      ; the mover is a king: ksq holds its new square already
    cmove eax, ebx
    cmp esi, 14
    cmove ecx, ebx
    xor ecx, 0x70
    mov r8d, [kzoff+rax*4]
    add r8, kztab
    mov r10d, [kzoff+rcx*4]
    add r10, kztab
    mov edi, esi
    shl esi, 7
    add esi, ebx                    ; the mover leaves
    mov edx, [r8+rsi*4]
    xor esi, KZMIRR
    sub edx, [r10+rsi*4]
    neg edx
    movzx ecx, byte [board+rbp]
    shl ecx, 7
    add ecx, ebp                    ; the piece on 'to' arrives (after a promotion: the new one)
    add edx, [r8+rcx*4]
    xor ecx, KZMIRR
    sub edx, [r10+rcx*4]
    movzx ecx, byte [r11+18]
    test ecx, ecx
    jz .kznc
    shl ecx, 7
    add ecx, ebp                    ; the captured piece
    movzx eax, byte [r11+20]        ; en passant: a pawn moves to the en passant square, the captured pawn stands one rank back
    test eax, eax
    jz .kzcp
    cmp eax, ebp
    jne .kzcp
    mov eax, edi
    and eax, 7
    cmp eax, 1
    jne .kzcp
    xor ecx, 16
.kzcp:
    sub edx, [r8+rcx*4]
    xor ecx, KZMIRR
    add edx, [r10+rcx*4]
.kznc:
    and edi, 7
    cmp edi, 6
    jne .kzd
    mov eax, ebp
    sub eax, ebx
    mov ecx, 3
    mov esi, 1
    cmp eax, 2
    je .kzr
    mov ecx, -4
    mov esi, -1
    cmp eax, -2
    jne .kzz
.kzr:
    add ecx, ebx                    ; castling: the rook leaves ecx and arrives on esi
    add esi, ebx
    lea eax, [r9+4]
    shl eax, 7
    add ecx, eax
    add esi, eax
    sub edx, [r8+rcx*4]
    xor ecx, KZMIRR
    add edx, [r10+rcx*4]
    add edx, [r8+rsi*4]
    xor esi, KZMIRR
    sub edx, [r10+rsi*4]
.kzz:
    mov eax, ebx                    ; the king changes its zone: go over the board
    mov ecx, ebp
    test r9d, r9d
    jz .kzw
    xor eax, 0x70
    xor ecx, 0x70
.kzw:
    mov eax, [kzoff+rax*4]
    mov ecx, [kzoff+rcx*4]
    cmp eax, ecx
    je .kzd
    call kz_rezone
.kzd:
    movsx eax, dx
    sub edx, eax
    sar edx, 16
    add r13d, eax
    add r14d, edx
%endif
    ; castling rights
    mov eax, [castle]
    movzx ecx, byte [cmask+rbx]
    and eax, ecx
    movzx ecx, byte [cmask+rbp]
    and eax, ecx
    mov [castle], eax
    xor r12, [zobc+rax*8]
    ; en passant square after a double push, only if an enemy pawn can capture there legally: else the position would get another key than
    ; the same one reached without the double push, and a repetition would be missed
    movzx eax, byte [r11+28]
    and eax, 7
    cmp eax, 1
    jne .noset
    mov eax, ebp
    sub eax, ebx
    cmp eax, 32
    je .dp
    cmp eax, -32
    jne .noset
.dp:mov eax, r9d
    xor eax, 8
    or eax, 1                   ; enemy pawn code
    lea ecx, [rbp-1]
    test cl, 0x88
    jnz .r
    cmp byte [board+rcx], al
    je .setep
.r: lea ecx, [rbp+1]
    test cl, 0x88
    jnz .noset
    cmp byte [board+rcx], al
    jne .noset
.setep:
    lea ecx, [rbx+rbp]
    shr ecx, 1
    mov [epsq], ecx
    mov edi, r9d
    xor edi, 8
    call ep_legal
    test eax, eax
    jz .noep
    mov ecx, [epsq]
    and ecx, 7
    xor r12, [zobe+rcx*8]
    jmp .noset
.noep:
    mov [epsq], eax             ; 0
.noset:
    mov [hashk], r12
    mov [mgsc], r13d
    mov [egsc], r14d
    mov [phase], r15d
%if PAIRS_LAZY
    movzx eax, byte [r11+29]
    mov [pend], al                  ; 1: the pair sum of this move is still missing in mgsc / egsc
%endif
%if TTPREFETCH
    mov eax, r12d                   ; start loading the transposition table bucket of the new position now (same index arithmetic as tt_probe);
    and eax, [ttmaskv]              ; the child node probes it a moment later.  A prefetch never faults, never changes the tree.
    shl rax, 4
    add rax, [ttbase]
    prefetcht0 [rax]
%endif
    xor dword [stm], 8
    mov eax, r9d
    shr eax, 3
    mov edi, [ksq+rax*4]
    mov esi, [stm]
    call attacked
    xor eax, 1
%ifdef PAIRVERIFY
    call pair_verify
%endif
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

undomove:
    push rbx
    push rbp
%if BB
    push r10                    ; the bitboard updates use r10; the mailbox-only build does not
%endif
    dec dword [gply]
    mov eax, [gply]
    shl eax, 5
    lea r11, [ustack+rax]
    movzx eax, word [r11+16]
    mov ebx, eax
    and ebx, 127
    mov ebp, eax
    shr ebp, 7
    and ebp, 127
    mov rax, [r11]
    mov [hashk], rax
    mov eax, [r11+8]
    mov [mgsc], eax
    mov eax, [r11+12]
    mov [egsc], eax
%if PAIRS_LAZY && PAIRBREAK != 2
    mov byte [pend], 0              ; the scores of ustack are complete (domove added the pending pair sum of the position it left before saving them)
%endif
    mov eax, [r11+24]
    mov [phase], eax
    movzx eax, byte [r11+19]
    mov [castle], eax
    movzx r8d, byte [r11+20]
    mov [epsq], r8d
    movzx eax, word [r11+22]
    mov [halfm], eax
    xor dword [stm], 8
    movzx esi, byte [r11+28]
    movzx edi, byte [r11+18]
    mov r9d, esi
    and r9d, 8
    movzx edx, byte [board+rbp]
    cmp edx, esi
    je .nop
    dec byte [cnt+rdx]
    inc byte [cnt+rsi]
.nop:
%if BB
    BBX rdx, ebp, rax, eax, r10 ; the piece standing on 'to' (a promoted piece after a promotion) leaves ...
    BBX rsi, ebx, rax, eax, r10 ; ... and the mover returns to 'from'
%endif
    mov [board+rbx], sil
    mov eax, esi
    and eax, 7
    cmp eax, 1
    jne .normal
    test r8d, r8d
    jz .normal
    cmp ebp, r8d
    jne .normal
    mov byte [board+rbp], 0
    mov ecx, ebp
    test r9d, r9d
    jnz .epb
    sub ecx, 16
    jmp .epr
.epb:
    add ecx, 16
.epr:
    mov [board+rcx], dil
    inc byte [cnt+rdi]
%if BB
    BBX rdi, ecx, rax, eax, r10 ; en passant: the captured pawn comes back
%endif
    jmp .cast
.normal:
    mov [board+rbp], dil
    test edi, edi
    jz .cast
    inc byte [cnt+rdi]
%if BB
    BBX rdi, ebp, rax, eax, r10 ; the captured piece comes back
%endif
.cast:
    mov eax, esi
    and eax, 7
    cmp eax, 6
    jne .done
    mov eax, r9d
    shr eax, 3
    mov [ksq+rax*4], ebx
    mov eax, ebp
    sub eax, ebx
    cmp eax, 2
    je .ks
    cmp eax, -2
    jne .done
    lea ecx, [rbx-1]
    lea edx, [rbx-4]
    jmp .rk
.ks:lea ecx, [rbx+1]
    lea edx, [rbx+3]
.rk:mov byte [board+rcx], 0
    mov al, 4
    or al, r9b
    mov [board+rdx], al
%if BB
    mov esi, 4
    or esi, r9d                 ; rook code (the mover is no longer needed)
    BBX rsi, ecx, rax, eax, r10 ; rook leaves its castled square ...
    BBX rsi, edx, rax, eax, r10 ; ... and goes back to the corner
%endif
.done:
%ifdef PAIRVERIFY
    call pair_verify
%endif
%if BB
    pop r10
%endif
    pop rbp
    pop rbx
    ret

domove_null:
%ifdef PAIRVERIFY
    call pair_verify                ; before pair_flush reads ustack[gply - 1]: a stale pend is stopped here, not by a wild read
%endif
%if PAIRS_LAZY && PAIRBREAK != 1
    cmp byte [pend], 0
    je .pn
    call pair_flush                 ; ustack[gply] of the null move is not a move: the pending pair sum must be added before it
.pn:
%endif
    mov eax, [gply]
    shl eax, 5
    lea r11, [ustack+rax]
    mov rax, [hashk]
    mov [r11], rax
    mov edx, [epsq]
    mov [r11+20], dl
    mov eax, [halfm]
    mov [r11+22], ax
%if CYCLE || QS_MCP || REP_NULL
    mov word [r11+16], 0            ; no move: has_cycle and isdraw (REP_NULL) stop here, QS_MCP finds no move to recapture
%endif
    inc dword [gply]
    mov rax, [hashk]
    xor rax, [zobs]
    test edx, edx
    jz .n
    mov ecx, edx
    and ecx, 7
    xor rax, [zobe+rcx*8]
.n: mov [hashk], rax
%if TTPREFETCH
    mov ecx, eax                    ; prefetch the bucket of the null-move position (rcx is free here)
    and ecx, [ttmaskv]
    shl rcx, 4
    add rcx, [ttbase]
    prefetcht0 [rcx]
%endif
    mov dword [epsq], 0
    inc dword [halfm]
    xor dword [stm], 8
%ifdef PAIRVERIFY
    call pair_verify
%endif
    ret

undomove_null:
    dec dword [gply]
    mov eax, [gply]
    shl eax, 5
    lea r11, [ustack+rax]
    mov rax, [r11]
    mov [hashk], rax
    movzx eax, byte [r11+20]
    mov [epsq], eax
    movzx eax, word [r11+22]
    mov [halfm], eax
    xor dword [stm], 8
%ifdef PAIRVERIFY
    call pair_verify
%endif
    ret

; ============================================================
; perft(edi = depth) -> rax = leaf count
; ============================================================
%define MOVEBUF 1280
%if UNIT == 0
perft:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, MOVEBUF
    mov r12d, edi
    mov eax, 1
    test edi, edi
    jz .ret
    mov rdi, rsp
    xor esi, esi
    call gen
    mov r13, rax
    mov r14, rsp
    xor r15d, r15d
.loop:
    cmp r14, r13
    jae .done
    mov edi, [r14]
    add r14, 4
    call domove
    test eax, eax
    jz .undo
    cmp dword [verifyflag], 0
    je .nv
    call verify_state
.nv:cmp r12d, 1
    je .leaf
    lea edi, [r12-1]
    call perft
    add r15, rax
    jmp .undo
.leaf:
    inc r15
.undo:
    call undomove
    jmp .loop
.done:
    mov rax, r15
.ret:
    add rsp, MOVEBUF
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
%endif                          ; UNIT == 0 (perft)
