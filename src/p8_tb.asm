; ============================================================================================
; Syzygy endgame tablebases: WDL and DTZ of 3 .. TB_MEN men (build switch SYZYGY, see p1_data.asm; on by default with BB 1).
;
; Files (tb_scan).  "setoption name SyzygyPath value <dir>[<sep><dir> ...]" (sep ':' on Linux, ';' on Windows; empty or "<empty>":
; none) unmaps every file, then maps read-only, for every material class, the first valid .rtbw file of the directories and its
; .rtbz file (valid: size 16 mod 64 and the right magic number; an invalid file is reported and skipped; no read-ahead).  This
; happens only when the option is set, so a search never opens a file and needs no lock.  tb_idx[tb_ms[white] * 56 +
; tb_ms[black]] = entry + 1 of tb_ent (bit 15: White is the second side of the name, the probe swaps the colours); the men of a
; side but its king are coded P + 4N + 16B + 64R + 256Q, tb_ms maps the 56 codes of at most 3 pieces to 0 .. 55.  Console
; command "tbinfo": "tbinfo <tables> <with DTZ> <most men> <SyzygyProbeDepth> <Syzygy50MoveRule> <SyzygyProbeLimit> <tb_card>
; <tb_pdx>", then "tb <name> <WDL bytes> <DTZ bytes> <WDL ready> <DTZ ready>" per table.
;
; Layout (tb_parse).  Magic; flags (bit 0: a WDL table per side to move, bit 1: pawns); per table an order byte and the piece code
; of every man (engine codes, +8 for the second colour); per table the Huffman parameters, the sparse index (6 bytes: block,
; offset), the block lengths and the 64-byte aligned blocks; a 16-byte checksum.  With pawns there is a table per file of the
; leading pawn.  DTZ: one side to move per table, value maps (8 or 16 bits) for win / loss / cursed win / blessed loss, distances
; in moves or plies (tb_rawz doubles moves to plies).  Every header field is checked against the file size when it is mapped.
;
; Index (tb_raw).  Colours swapped and the board flipped when the table's first side is Black (or both sides are equal and Black
; moves); mirrored so that the leading man stands on a1-d4 below the diagonal (pawns: the leading pawn on files a .. d).  The
; leading group is three different men (31332 codes), the two kings (462, tb_kk) or the leading pawns (tb_lpi / tb_lps; the other
; colour's pawns follow on the 48 pawn squares); every further group of equal men is a combination of free squares (tb_bin), in
; the order of the order byte.
;
; Decoder (tb_dec).  The sparse index and the block lengths select a block; a block is a stream of canonical Huffman codes (tb_pd:
; lowest code and symbol per length); a symbol stands for symlen + 1 values: a leaf is one value, any other the pair of its
; children.  A table whose positions share one value stores only that value.  Damaged data give "no value", never a read outside
; the file.  The decoder only reads shared data, so every thread unit probes.
;
; Probes (tbp_*, every unit, on its own board), the search probe (p4_search.asm, .nott) and the root ranking (tb_root): below and
; at their code.  Console commands "tbraw", "tbrawz <wdl>" (stored values), "tbprobe", "tbdtz" (probes), "tbprof" (TBPROF builds).
; ============================================================================================

%if SYZYGY
%if UNIT == 0

%define TB_NENT  160                ; capacity of tb_ent (3 .. 5 men: 145 classes)
%define TB_ESZ   128                ; one tb_ent entry:
%define TBE_WB   0                  ;   qword: WDL file, base address of the mapping (0 = none)
%define TBE_WS   8                  ;   qword:   its size in bytes
%define TBE_ZB   16                 ;   qword: DTZ file, base address (0 = none)
%define TBE_ZS   24                 ;   qword:   its size
%define TBE_NAME 32                 ;   16 bytes: class name, NUL terminated (e.g. "KRPvKR")
%define TBE_CA   48                 ;   word: code of the first side of the name
%define TBE_CB   50                 ;   word: code of the second side
%define TBE_MEN  52                 ;   byte: men, kings included
%define TBE_PAWN 53                 ;   byte: 1 = the class has pawns
%define TBE_UNIQ 54                 ;   byte: 1 = a side has exactly one piece of some type (three-man leading group)
%define TBE_SYM  55                 ;   byte: 1 = both sides have the same men (one table per file, White to move)
%define TBE_PC0  56                 ;   byte: pawns of the leading colour (the side with fewer pawns, but at least one)
%define TBE_PC1  57                 ;   byte: pawns of the other colour
%define TBE_WOK  58                 ;   byte: 1 = the WDL decoder data of this class are ready (tb_parse)
%define TBE_ZOK  59                 ;   byte: 1 = the DTZ decoder data are ready (must follow TBE_WOK)
%define TB_NPD   12                 ; decoder records per class: WDL side s, file f at s * 4 + f; DTZ file f at 8 + f
%define TB_PDSZ  384                ; one decoder record (tb_pd):
%define TBP_FL   0                  ;   byte: table flags (bit 7: one value for every position)
%define TBP_MINL 1                  ;   byte: shortest Huffman code, bits
%define TBP_NL   2                  ;   byte: number of code lengths (longest - shortest + 1, 1 .. TB_MAXNL)
%define TBP_BSH  3                  ;   byte: log2 of the block size
%define TBP_SSH  4                  ;   byte: log2 of the span of a sparse index entry
%define TBP_ONE  5                  ;   byte: the value of a table with flag bit 7
%define TBP_NBLK 8                  ;   dword: blocks
%define TBP_NSYM 12                 ;   dword: symbols
%define TBP_SPAR 16                 ;   qword: sparse index (address in the mapping)
%define TBP_BLEN 24                 ;   qword: block lengths
%define TBP_DATA 32                 ;   qword: first block
%define TBP_LOW  40                 ;   qword: lowest symbol of every code length (16-bit numbers)
%define TBP_TREE 48                 ;   qword: symbol pairs, 3 bytes per symbol: left child = bits 0 .. 11, right = bits 12 .. 23
%define TBP_SLEN 56                 ;   qword: symlen of every symbol (tb_slpool)
%define TBP_PCS  64                 ;   8 bytes: piece code of every man, in index order
%define TBP_GL   72                 ;   8 bytes: men per group, 0-terminated
%define TBP_GI   80                 ;   8 qwords: factor of every group; the entry after the last group = number of positions
%define TBP_NSPR 144                ;   dword: sparse index entries
%define TBP_NBL  148                ;   dword: block length entries (blocks + padding)
%define TBP_BASE 152                ;   TB_MAXNL qwords: lowest code of every length, left-aligned in 64 bits
%define TBP_MAPI 344                ;   4 words (DTZ, flag bit 1): start of the value map of a win, a loss, a cursed win, a blessed
                                    ;   loss, counted from TBP_MAP in bytes (16-bit values with flag bit 4: in words), plus one
%define TBP_END  352                ;   qword: end of the file (reads of a damaged table stay inside it)
%define TBP_MAP  360                ;   qword: (DTZ) the value maps
%define TB_MAXNL 24
%define TB_SLPOOL 4194304           ; bytes for the symlen arrays of all tables (3 .. 5 men need 2.4 MB)
%define TB_MAGW  0x5D23E871         ; first 4 bytes of a WDL file (little endian)
%define TB_MAGZ  0xA50C66D7         ; first 4 bytes of a DTZ file
%ifdef WIN
%define TB_SEP   ';'                ; separator of the directories in SyzygyPath
%define TB_DSEP  '\'                ; directory separator of the file paths built here
%else
%define TB_SEP   ':'
%define TB_DSEP  '/'
%endif

section .data
align 4
tb_pdepth:  dd 1                    ; UCI SyzygyProbeDepth (1 .. 100)
tb_r50:     dd 1                    ; UCI Syzygy50MoveRule (1 = true)
tb_plimit:  dd TB_MEN               ; UCI SyzygyProbeLimit (0 .. TB_MEN)
tb_decb:    dd MATEB                ; DECB of the search (p1_data.asm): MATEB, or TB_DECB while tables can be probed (tb_setlim)
tb_decbn:   dd -MATEB               ; -tb_decb (DECB)
tb_card:    dd 0                    ; the search probes positions of at most tb_card men (0 = none; tb_setlim)
tb_pdx:     dd 0                    ; ... with exactly tb_card men from this depth on (tb_setlim)
tb_scard:   dd 0                    ; tb_card of the current search: 0 when the root moves were ranked by DTZ, or by WDL with no
                                    ; win (tb_root)
tb_rin:     dd 0                    ; 1: the root moves of the current search were ranked by the tables (tb_root)
tb_rsc:     dd 0                    ; ... and this is the score printed for the root while the search finds no mate
tb_wrank:   dw -1000, -899, 0, 899, 1000 ; rank of a root move by its WDL value + 2 (no DTZ table)
%ifdef TBPROF
alignb 8
tbprof:     times 9 dq 0            ; (test build) counters of the main thread since the start: TBF_* (p1_data.asm; tb_cmdprof)
tbs_prof:   db "tbprof probes "
tbs_prof_l  equ $ - tbs_prof
tbs_prn:    db "fails", 0, "cycles", 0, "checkcycles", 0, "moves", 0, "reads", 0, "roots", 0, "rootcycles", 0, "slow", 0
%endif
tbs_found:  db "info string Syzygy: "
tbs_found_l equ $-tbs_found
tbs_tabs:   db " tables ("
tbs_tabs_l  equ $-tbs_tabs
tbs_dtz:    db " with DTZ), up to "
tbs_dtz_l   equ $-tbs_dtz
tbs_men:    db " men",10
tbs_men_l   equ $-tbs_men
tbs_bad:    db "info string Syzygy: invalid file "
tbs_bad_l   equ $-tbs_bad
tbs_full:   db "info string Syzygy: too many tables",10
tbs_full_l  equ $-tbs_full
tbs_badt:   db "info string Syzygy: invalid table "
tbs_badt_l  equ $-tbs_badt
tbs_raw:    db "tbraw "
tbs_raw_l   equ $-tbs_raw
tbs_fail:   db "fail",10
tbs_fail_l  equ $-tbs_fail
tbs_info:   db "tbinfo "
tbs_info_l  equ $-tbs_info
tbs_tb:     db "tb "
tbs_tb_l    equ $-tbs_tb
tbs_empty:  db "<empty>",0
tbs_dot:    db "."
tbs_wmap:   db 1, 3, 0, 2, 0        ; WDL value + 2 -> value map: 0 win, 1 loss, 2 cursed win, 3 blessed loss
tbs_rawz:   db "tbrawz "
tbs_rawz_l  equ $-tbs_rawz
tbs_other:  db "other",10
tbs_other_l equ $-tbs_other
tbs_probe:  db "tbprobe "
tbs_probe_l equ $-tbs_probe
tbs_dtzc:   db "tbdtz "
tbs_dtzc_l  equ $-tbs_dtzc
tbs_ext:    db "rtbw", "rtbz"
tbs_pc:     db "QRBNP"              ; piece letters in name order, with the shift of their count in a side code
tbs_pcsh:   db 8, 6, 4, 2, 0

section .bss
alignb 8
tb_ent:     resb TB_ESZ*TB_NENT
tb_idx:     resw 56*56
tb_ms:      resb 1024               ; side code -> 0 .. 55, 255 = more than 3 pieces
tb_n:       resd 1                  ; tables found (WDL)
tb_nz:      resd 1                  ;   of them with a DTZ file
tb_max:     resd 1                  ; most men of a table found (0 = none)
tb_msok:    resd 1                  ; tb_ms and the index tables built
tb_slused:  resq 1                  ; bytes of tb_slpool in use
tb_kk:      resw 10*64              ; leading group of the two kings: [code of the first king (tb_a1d4)][square of the second]
tb_bin:     resd 6*64               ; tb_bin[k][n] = n choose k
tb_a1d4:    resb 64                 ; code of the squares of the triangle a1-d1-d4: below the diagonal 0 .. 5, on it 6 .. 9
tb_b1h7:    resb 64                 ; code of the squares below the a1-h8 diagonal: 0 .. 27
tb_mapp:    resb 64                 ; pawn squares a2 .. h7 -> 47 .. 0: a2 h2 a3 h3 .. a7 h7 b2 g2 .. d7 e7 (the leading pawn has the most)
alignb 4
tb_lpi:     resd 6*64               ; tb_lpi[n][s]: first index of n leading pawns with the leading one on s (files a .. d)
tb_lps:     resd 6*4                ; tb_lps[n][f]: positions of n leading pawns with the leading one on file f
tb_kkd:     resw 32                 ; (scratch of tb_tabinit) king pairs on the diagonal
tb_dfst:    resb 4096               ; (scratch of tb_symlen) 0 = not seen, 1 = being expanded, 2 = done
tb_dfstk:   resw 4100               ; (scratch of tb_symlen) stack of symbols
alignb 64
tb_pd:      resb TB_NPD*TB_PDSZ*TB_NENT
tb_slpool:  resb TB_SLPOOL
alignb 8
tb_stat:    resb 144                ; struct stat (Linux layout; the Windows shim fills st_size only)
tb_name:    resb 16                 ; class name being looked for
tb_path:    resb LINEMAX            ; SyzygyPath
tb_fpath:   resb LINEMAX+32         ; directory + separator + class name + extension

section .text

; tb_npc(edi = side code) -> eax = number of pieces.  clobbers ecx edx
tb_npc:
    xor eax, eax
    mov ecx, 5
.l: mov edx, edi
    and edx, 3
    add eax, edx
    shr edi, 2
    dec ecx
    jnz .l
    ret

; tb_msbuild: tb_ms[code] = index of the code among the codes of at most 3 pieces (in code order), 255 for the others.
; clobbers rax rcx rdx rdi r8 r9
tb_msbuild:
    xor r8d, r8d                    ; code
    xor r9d, r9d                    ; next index
.l: mov edi, r8d
    call tb_npc
    mov edx, 255
    cmp eax, 3
    ja .s
    mov edx, r9d
    inc r9d
.s: mov [tb_ms+r8], dl
    inc r8d
    cmp r8d, 1024
    jb .l
    mov dword [tb_msok], 1
    ret

; tb_free: unmaps every file and forgets every table.  clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tb_free:
    push rbx
    xor ebx, ebx
.l: cmp ebx, [tb_n]
    jae .z
    imul edi, ebx, TB_ESZ
    add rdi, tb_ent
    push rdi
    mov rsi, [rdi+TBE_WS]
    mov rdi, [rdi+TBE_WB]
    test rdi, rdi
    jz .w
    mov eax, 11                     ; munmap(base, size)
    syscall
.w: pop rdi
    mov rsi, [rdi+TBE_ZS]
    mov rdi, [rdi+TBE_ZB]
    test rdi, rdi
    jz .n
    mov eax, 11
    syscall
.n: inc ebx
    jmp .l
.z: mov edi, tb_ent
    mov ecx, TB_ESZ*TB_NENT/8
    xor eax, eax
    rep stosq
    mov edi, tb_idx
    mov ecx, 56*56*2/8
    rep stosq
    mov [tb_n], eax
    mov [tb_nz], eax
    mov [tb_max], eax
    mov [tb_slused], rax
    pop rbx
    ret

; tb_setpath(rsi = value text of the option, NUL terminated, or 0): stores SyzygyPath and looks for the tables.
tb_setpath:
    mov edi, tb_path
    test rsi, rsi
    jz .e
    push rsi
    mov rdx, rsi                    ; "<empty>" is the UCI way of saying "no path"
    mov ecx, tbs_empty
.ce:movzx eax, byte [rcx]
    cmp al, [rdx]
    jne .cp
    test eax, eax
    jz .em
    inc rcx
    inc rdx
    jmp .ce
.em:pop rsi
    jmp .e
.cp:pop rsi
    mov ecx, LINEMAX-1
.c: lodsb
    test al, al
    jz .e
    stosb
    dec ecx
    jnz .c
.e: mov byte [rdi], 0
    ; fall through

; tb_scan: maps the tables of SyzygyPath (see the header).  clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tb_scan:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    call tb_free
    cmp byte [tb_path], 0
    je .done
    cmp dword [tb_msok], 0
    jne .m
    call tb_msbuild
    call tb_tabinit
.m: xor r12d, r12d                  ; r12 = code of the first side
.la:cmp byte [tb_ms+r12], 255
    je .na
    xor r13d, r13d                  ; r13 = code of the second side
.lb:cmp byte [tb_ms+r13], 255
    je .nb
    mov edi, r12d
    call tb_npc
    mov r14d, eax
    mov edi, r13d
    call tb_npc
    mov r15d, eax
    add eax, r14d
    jz .nb                          ; KvK: no file, a draw
    cmp eax, TB_MEN-2
    ja .nb
    cmp r14d, r15d
    jb .nb
    ja .ok
    mov ecx, 8                      ; as many pieces: the first side has more of the first type that differs (queen first)
.cq:mov eax, r12d
    shr eax, cl
    and eax, 3
    mov edx, r13d
    shr edx, cl
    and edx, 3
    cmp eax, edx
    ja .ok
    jb .nb
    sub ecx, 2
    jns .cq
.ok:call tb_add                     ; equal sides fall through to here too (KRvKR)
.nb:inc r13d
    cmp r13d, 1024
    jb .lb
.na:inc r12d
    cmp r12d, 1024
    jb .la
    OBS tbs_found, tbs_found_l      ; info string Syzygy: <n> tables (<z> with DTZ), up to <m> men
    mov eax, [tb_n]
    call ob_num
    OBS tbs_tabs, tbs_tabs_l
    mov eax, [tb_nz]
    call ob_num
    OBS tbs_dtz, tbs_dtz_l
    mov eax, [tb_max]
    call ob_num
    OBS tbs_men, tbs_men_l
    call ob_flush
.done:
    call tb_setlim
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

; tb_setlim: the limits of the probe in the search.  When tb_decb changes the transposition table is cleared: its entries hold
; the scores of the band relative to the node only while the bound is the one they were stored with (a tablebase win stored as
; 29799 would otherwise be read as a plain score after the tables are switched off).  tb_card = min(SyzygyProbeLimit, most men of a table found), 0 when that is
; below 3 (no table can be probed); tb_pdx = SyzygyProbeDepth, 0 when SyzygyProbeLimit is above the tables found (the largest
; tables are then probed at every depth, as the smaller ones always are); tb_decb = TB_DECB while a table can be probed, MATEB
; otherwise; tb_decbn = -tb_decb.  Called when SyzygyPath, SyzygyProbeDepth or SyzygyProbeLimit is set (never during a search).
; clobbers eax ecx
tb_setlim:
    mov eax, [tb_pdepth]
    mov ecx, [tb_max]
    cmp ecx, [tb_plimit]
    jb .m                           ; the limit is above the tables found: tb_card = tb_max, depth 0
    mov ecx, [tb_plimit]
    jmp .d
.m: xor eax, eax
.d: mov [tb_pdx], eax
    mov eax, MATEB                  ; DECB without tables
    cmp ecx, 3
    jae .s
    xor ecx, ecx
    jmp .c
.s: mov eax, TB_DECB
.c: mov [tb_card], ecx
    cmp eax, [tb_decb]
    je .same
    push rdi
    push rax
    call tt_clear
    pop rax
    pop rdi
.same:
    mov [tb_decb], eax
    neg eax
    mov [tb_decbn], eax
    ret

; tb_add(r12d = code of the first side, r13d = code of the second side, r14d / r15d = their piece counts): looks for the files of
; the class and records it when its WDL file is valid.  clobbers rax rbx rcx rdx rsi rdi r8 r9 r10 r11 rbp
tb_add:
    mov edi, tb_name                ; name: K + pieces of the first side, v, K + pieces of the second side
    mov al, 'K'
    stosb
    mov esi, r12d
    call .side
    mov al, 'v'
    stosb
    mov al, 'K'
    stosb
    mov esi, r13d
    call .side
    mov byte [rdi], 0
    mov esi, tbs_ext
    mov edx, TB_MAGW
    call tb_find
    test rax, rax
    jz .r
    mov ebx, [tb_n]
    cmp ebx, TB_NENT
    jae .full
    imul ebp, ebx, TB_ESZ
    add rbp, tb_ent
    mov [rbp+TBE_WB], rax
    mov [rbp+TBE_WS], rdx
    mov rax, [tb_name]
    mov rdx, [tb_name+8]
    mov [rbp+TBE_NAME], rax
    mov [rbp+TBE_NAME+8], rdx
    mov [rbp+TBE_CA], r12w
    mov [rbp+TBE_CB], r13w
    lea eax, [r14+r15+2]
    mov [rbp+TBE_MEN], al
    cmp eax, [tb_max]
    jbe .mx
    mov [tb_max], eax
.mx:xor ecx, ecx                    ; class properties: pawns, a piece type a side has once, equal sides
    test r12d, 3
    jnz .pw
    test r13d, 3
    jz .pn
.pw:mov ecx, 1
.pn:mov [rbp+TBE_PAWN], cl
    xor ecx, ecx
    mov edx, r12d
    call .uniq
    mov edx, r13d
    call .uniq
    mov [rbp+TBE_UNIQ], cl
    xor ecx, ecx
    cmp r12d, r13d
    sete cl
    mov [rbp+TBE_SYM], cl
    mov eax, r12d                   ; pawns: the leading colour has fewer pawns, but at least one
    and eax, 3                      ; eax = pawns of the first side, edx = of the second
    mov edx, r13d
    and edx, 3
    test edx, edx
    jz .la
    test eax, eax
    jz .lb
    cmp edx, eax
    jae .la
.lb:xchg eax, edx
.la:mov [rbp+TBE_PC0], al
    mov [rbp+TBE_PC1], dl
    mov rax, rbp
    sub rax, tb_ent
    shr eax, 7                      ; entry number (TB_ESZ = 128)
    imul eax, eax, TB_NPD*TB_PDSZ
    lea r8, [tb_pd+rax]
    xor esi, esi
    call tb_parse
    movzx eax, byte [tb_ms+r12]     ; tb_idx: White = second side (colours swapped) first, then White = first side, so that
    imul eax, eax, 56               ; a class with equal sides keeps the unswapped entry
    movzx ecx, byte [tb_ms+r13]
    imul ecx, ecx, 56
    movzx edx, byte [tb_ms+r12]
    add ecx, edx                    ; ecx = index with White = second side
    movzx edx, byte [tb_ms+r13]
    add eax, edx                    ; eax = index with White = first side
    lea edx, [rbx+1]
    or edx, 0x8000
    mov [tb_idx+rcx*2], dx
    and edx, 0x7FFF
    mov [tb_idx+rax*2], dx
    inc ebx
    mov [tb_n], ebx
    mov esi, tbs_ext+4
    mov edx, TB_MAGZ
    call tb_find
    test rax, rax
    jz .r
    mov [rbp+TBE_ZB], rax
    mov [rbp+TBE_ZS], rdx
    inc dword [tb_nz]
    imul eax, ebx, TB_NPD*TB_PDSZ   ; (rbx = entry number + 1 here)
    lea r8, [tb_pd+rax-TB_NPD*TB_PDSZ+8*TB_PDSZ]
    mov esi, 1
    call tb_parse
.r: ret
.full:
    OBS tbs_full, tbs_full_l
    call ob_flush
    ret
.uniq:                              ; ecx = 1 if one of the five counts of side code edx is exactly 1
    push rdx
    mov eax, 5
.u1:test edx, 3
    jz .u2
    push rdx
    and edx, 3
    cmp edx, 1
    pop rdx
    jne .u2
    mov ecx, 1
.u2:shr edx, 2
    dec eax
    jnz .u1
    pop rdx
    ret
.side:                              ; letters of the pieces of side code esi, queen first, at rdi
    xor ecx, ecx
.s1:movzx edx, byte [tbs_pcsh+rcx]
    push rcx
    mov ecx, edx
    mov edx, esi
    shr edx, cl
    and edx, 3
    pop rcx
    mov al, [tbs_pc+rcx]
.s2:test edx, edx
    jz .s3
    stosb
    dec edx
    jmp .s2
.s3:inc ecx
    cmp ecx, 5
    jb .s1
    ret

; tb_find(rsi = extension, 4 letters; edx = magic number) -> rax = base of the first valid file <dir>/<tb_name>.<ext> of the
; directories of SyzygyPath (0 = none), rdx = its size.  clobbers rcx rsi rdi r8 r9 r10 r11
tb_find:
    push rbx
    push r12
    push r13
    mov r12, rsi
    mov r13d, edx
    mov ebx, tb_path                ; rbx = start of the next directory
.seg:
    cmp byte [rbx], 0
    je .none
    mov edi, tb_fpath
.cp:movzx eax, byte [rbx]
    test eax, eax
    jz .eos
    cmp eax, TB_SEP
    je .eos
    stosb
    inc rbx
    jmp .cp
.eos:
    cmp rdi, tb_fpath
    je .next                        ; empty entry ("a::b"): skipped
    mov al, TB_DSEP
    stosb
    mov esi, tb_name
.cn:lodsb
    test al, al
    jz .cx
    stosb
    jmp .cn
.cx:mov al, '.'
    stosb
    mov eax, [r12]
    stosd
    mov byte [rdi], 0
    mov edi, tb_fpath
    mov esi, r13d
    call tb_map
    test rax, rax
    jnz .out
.next:
    cmp byte [rbx], 0
    je .none
    inc rbx                         ; skip the separator
    jmp .seg
.none:
    xor eax, eax
    xor edx, edx
.out:
    pop r13
    pop r12
    pop rbx
    ret

; tb_map(rdi = path, NUL terminated; esi = magic number) -> rax = base of the read-only mapping of the file (0 = no file, or an
; invalid one: reported), rdx = its size.  clobbers rcx rsi rdi r8 r9 r10 r11
tb_map:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    mov r12d, esi                   ; magic number
    mov r13, rdi                    ; path
    mov eax, 2                      ; open(path, O_RDONLY)
    xor esi, esi
    xor edx, edx
    syscall
    test rax, rax
    js .none                        ; no such file (or not readable): silent
    mov rbx, rax                    ; rbx = fd
    mov eax, 5                      ; fstat(fd, tb_stat)
    mov rdi, rbx
    mov esi, tb_stat
    syscall
    test rax, rax
    jnz .badc
    mov rbp, [tb_stat+48]           ; rbp = st_size
    mov eax, ebp
    and eax, 63
    cmp eax, 16
    jne .badc
    cmp rbp, 64+16
    jb .badc
    mov eax, 9                      ; mmap(0, size, PROT_READ, MAP_SHARED, fd, 0)
    xor edi, edi
    mov rsi, rbp
    mov edx, 1
    mov r10d, 1
    mov r8, rbx
    xor r9d, r9d
    syscall
    mov r14, rax
    mov eax, 3                      ; close(fd): the mapping stays
    mov rdi, rbx
    syscall
    cmp r14, -4095
    jae .bad                        ; mmap failed
    mov eax, 28                     ; madvise(base, size, MADV_RANDOM)
    mov rdi, r14
    mov rsi, rbp
    mov edx, 1
    syscall
    cmp [r14], r12d
    je .ok
    mov eax, 11                     ; wrong magic number: unmap
    mov rdi, r14
    mov rsi, rbp
    syscall
    jmp .bad
.ok:mov rax, r14
    mov rdx, rbp
    jmp .out
.badc:
    mov eax, 3
    mov rdi, rbx
    syscall
.bad:
    OBS tbs_bad, tbs_bad_l          ; info string Syzygy: invalid file <path>
    mov rsi, r13
    xor ecx, ecx
.bl:cmp byte [rsi+rcx], 0
    je .bp
    inc ecx
    cmp ecx, 1024                   ; at most 1024 characters of the path (the output buffer holds 16 KB)
    jb .bl
.bp:call ob_str
    mov al, 10
    call ob_ch
    call ob_flush
.none:
    xor eax, eax
    xor edx, edx
.out:
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

; tb_info: console command "tbinfo" (see the header).  clobbers rax rcx rdx rsi rdi
tb_info:
    push rbx
    OBS tbs_info, tbs_info_l
    mov eax, [tb_n]
    call ob_num
    mov al, ' '
    call ob_ch
    mov eax, [tb_nz]
    call ob_num
    mov al, ' '
    call ob_ch
    mov eax, [tb_max]
    call ob_num
    mov al, ' '
    call ob_ch
    mov eax, [tb_pdepth]
    call ob_num
    mov al, ' '
    call ob_ch
    mov eax, [tb_r50]
    call ob_num
    mov al, ' '
    call ob_ch
    mov eax, [tb_plimit]
    call ob_num
    mov al, ' '
    call ob_ch
    mov eax, [tb_card]
    call ob_num
    mov al, ' '
    call ob_ch
    mov eax, [tb_pdx]
    call ob_num
    mov al, 10
    call ob_ch
    call ob_flush
    xor ebx, ebx
.l: cmp ebx, [tb_n]
    jae .e
    OBS tbs_tb, tbs_tb_l
    imul esi, ebx, TB_ESZ
    add rsi, tb_ent+TBE_NAME
    xor ecx, ecx
.n: cmp byte [rsi+rcx], 0
    je .np
    inc ecx
    jmp .n
.np:call ob_str
    mov al, ' '
    call ob_ch
    imul eax, ebx, TB_ESZ
    mov rax, [tb_ent+rax+TBE_WS]
    call ob_num
    mov al, ' '
    call ob_ch
    imul eax, ebx, TB_ESZ
    mov rax, [tb_ent+rax+TBE_ZS]
    call ob_num
    mov al, ' '
    call ob_ch
    imul eax, ebx, TB_ESZ
    movzx eax, byte [tb_ent+rax+TBE_WOK]
    call ob_num
    mov al, ' '
    call ob_ch
    imul eax, ebx, TB_ESZ
    movzx eax, byte [tb_ent+rax+TBE_ZOK]
    call ob_num
    mov al, 10
    call ob_ch
    call ob_flush
    inc ebx
    jmp .l
.e: pop rbx
    ret


; tb_tabinit: the index tables tb_b1h7, tb_a1d4, tb_kk and tb_bin (once).  clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tb_tabinit:
    push rbx
    xor ecx, ecx                    ; tb_b1h7: squares below the a1-h8 diagonal (rank < file), in square order
    xor edx, edx
.b: mov eax, ecx
    shr eax, 3
    mov r8d, ecx
    and r8d, 7
    cmp eax, r8d
    jge .bn
    mov [tb_b1h7+rcx], dl
    inc edx
.bn:inc ecx
    cmp ecx, 64
    jb .b
    xor ecx, ecx                    ; tb_a1d4: the triangle a1-d1-d4 below the diagonal 0 .. 5, then a1 b2 c3 d4 = 6 .. 9
    xor edx, edx
.a: mov eax, ecx
    shr eax, 3
    mov r8d, ecx
    and r8d, 7
    cmp r8d, 3
    ja .an
    cmp eax, r8d
    jge .an
    mov [tb_a1d4+rcx], dl
    inc edx
.an:inc ecx
    cmp ecx, 28
    jb .a
    mov [tb_a1d4+0], dl
    inc edx
    mov [tb_a1d4+9], dl
    inc edx
    mov [tb_a1d4+18], dl
    inc edx
    mov [tb_a1d4+27], dl
    xor r9d, r9d                    ; tb_kk: next code
    xor r10d, r10d                  ; king pairs with both kings on the diagonal (coded last)
    xor ebx, ebx                    ; ebx = code of the first king's square (0 .. 9)
.ki:xor esi, esi                    ; esi = first king a1 .. d4
.k1:movzx eax, byte [tb_a1d4+rsi]
    cmp eax, ebx
    jne .k1n
    test ebx, ebx                   ; code 0 is b1 (the squares outside the triangle read 0 too)
    jnz .k1y
    cmp esi, 1
    jne .k1n
.k1y:
    xor edi, edi                    ; edi = second king
.k2:mov eax, esi
    shr eax, 3
    mov ecx, edi
    shr ecx, 3
    sub eax, ecx
    mov edx, eax
    neg edx
    cmovns eax, edx                 ; |eax|
    cmp eax, 1
    ja .kf
    mov eax, esi
    and eax, 7
    mov ecx, edi
    and ecx, 7
    sub eax, ecx
    mov edx, eax
    neg edx
    cmovns eax, edx                 ; |eax|
    cmp eax, 1
    jbe .k2n                        ; same or adjacent squares: no position
.kf:mov eax, esi                    ; off-diagonal distance of both kings
    shr eax, 3
    mov ecx, esi
    and ecx, 7
    sub eax, ecx                    ; eax = rank - file of the first king
    mov edx, edi
    shr edx, 3
    mov ecx, edi
    and ecx, 7
    sub edx, ecx                    ; edx = the same of the second
    test eax, eax
    jnz .kc
    test edx, edx
    jg .k2n                         ; first on the diagonal, second above it: the mirror is coded
    jnz .kc
    mov eax, ebx                    ; both on the diagonal: later
    shl eax, 8
    or eax, edi
    mov [tb_kkd+r10*2], ax
    inc r10d
    jmp .k2n
.kc:mov eax, ebx
    shl eax, 6
    add eax, edi
    mov [tb_kk+rax*2], r9w
    inc r9d
.k2n:
    inc edi
    cmp edi, 64
    jb .k2
.k1n:
    inc esi
    cmp esi, 28
    jb .k1
    inc ebx
    cmp ebx, 10
    jb .ki
    xor ecx, ecx
.kd:cmp ecx, r10d
    jae .bin
    movzx eax, word [tb_kkd+rcx*2]
    movzx edx, al
    shr eax, 8
    shl eax, 6
    add eax, edx
    mov [tb_kk+rax*2], r9w
    inc r9d
    inc ecx
    jmp .kd
.bin:                               ; tb_bin[k][n] = tb_bin[k-1][n-1] + tb_bin[k][n-1], tb_bin[0][0] = 1
    mov dword [tb_bin], 1
    mov esi, 1                      ; n
.bn1:
    xor edi, edi                    ; k
.bk:cmp edi, esi
    ja .bkn
    xor eax, eax
    test edi, edi
    jz .b1
    lea ecx, [rdi-1]
    shl ecx, 6
    add ecx, esi
    mov eax, [tb_bin+rcx*4-4]
.b1:cmp edi, esi
    jae .b2
    mov ecx, edi
    shl ecx, 6
    add ecx, esi
    add eax, [tb_bin+rcx*4-4]
.b2:mov ecx, edi
    shl ecx, 6
    add ecx, esi
    mov [tb_bin+rcx*4], eax
.bkn:
    inc edi
    cmp edi, 6
    jb .bk
    inc esi
    cmp esi, 64
    jb .bn1
    mov edx, 47                     ; tb_mapp: files a .. d from rank 2 up, every square followed by its mirror on files h .. e
    xor ecx, ecx                    ; file
.mf:mov esi, 1                      ; rank
.mr:mov eax, esi
    shl eax, 3
    add eax, ecx
    mov [tb_mapp+rax], dl
    dec edx
    xor eax, 7
    mov [tb_mapp+rax], dl
    dec edx
    inc esi
    cmp esi, 7
    jb .mr
    inc ecx
    cmp ecx, 4
    jb .mf
    mov r8d, 1                      ; tb_lpi, tb_lps: n = 1 .. 5 leading pawns
.ln:xor ecx, ecx                    ; file
.lf:xor r9d, r9d                    ; running index
    mov esi, 1                      ; rank
.lr:mov eax, esi
    shl eax, 3
    add eax, ecx                    ; square
    mov edx, r8d
    shl edx, 6
    add edx, eax
    mov [tb_lpi+rdx*4], r9d
    movzx eax, byte [tb_mapp+rax]
    lea edx, [r8-1]
    shl edx, 6
    add edx, eax
    add r9d, [tb_bin+rdx*4]         ; the other n - 1 pawns on the squares with a lower tb_mapp
    inc esi
    cmp esi, 7
    jb .lr
    lea edx, [r8*4]
    add edx, ecx
    mov [tb_lps+rdx*4], r9d
    inc ecx
    cmp ecx, 4
    jb .lf
    inc r8d
    cmp r8d, 6
    jb .ln
    pop rbx
    ret

; tb_parse(rbp = tb_ent entry of a class whose file is mapped, r8 = the decoder record of its first table (WDL: side 0, file a;
; DTZ: file a = record 8), esi = 0 for the WDL file, 1 for the DTZ file): reads the decoder data of the file (see the header) and
; sets TBE_WOK / TBE_ZOK; an inconsistent file is reported ("info string Syzygy: invalid table <name>.rtbw / .rtbz").  A class with
; pawns has a table per file of the leading pawn (a .. d), the tables of one file next to each other.  A DTZ file holds one side
; to move per table (flag bit 0) and, after the Huffman parameters, the value maps of the tables with flag bit 1.
; clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tb_parse:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, 16                     ; [rsp] = 1: pawns on both sides (two pawn groups), [rsp+4] = tables in the file, [rsp+8] = file kind
    mov [rsp+8], esi
    mov byte [rbp+TBE_WOK+rsi], 0
    mov r14, r8                     ; r14 = record of the first table
    shl esi, 4                      ; TBE_ZB / TBE_ZS follow TBE_WB / TBE_WS at +16
    mov rbx, [rbp+TBE_WB+rsi]
    mov r15, [rbp+TBE_WS+rsi]
    lea r15, [rbx+r15-16]           ; r15 = end of the data (the checksum follows)
    add rbx, 4
    movzx eax, byte [rbx]           ; flags of the file
    mov ecx, eax
    shr ecx, 1
    and ecx, 1
    cmp cl, [rbp+TBE_PAWN]
    jne .bad
    mov ecx, eax
    and ecx, 1
    xor ecx, 1
    cmp cl, [rbp+TBE_SYM]           ; two tables per file exactly when the sides differ
    jne .bad
    inc rbx
    xor eax, eax
    cmp byte [rbp+TBE_PAWN], 0
    je .pp
    cmp byte [rbp+TBE_PC1], 0
    setne al
.pp:mov [rsp], eax
    movzx r12d, byte [rbp+TBE_SYM]
    xor r12d, 1
    inc r12d                        ; r12 = sides: 1 or 2 (a DTZ file: 1)
    cmp dword [rsp+8], 0
    je .sd
    mov r12d, 1
.sd:mov eax, 1
    cmp byte [rbp+TBE_PAWN], 0
    je .nf
    mov eax, 4
.nf:imul eax, r12d
    mov [rsp+4], eax                ; tables in the file
    xor r13d, r13d                  ; r13 = file
.fl:movzx eax, byte [rbx]           ; order bytes: per side the group order of the leading group (and of the second pawn group)
    mov r9d, 0xFF
    cmp dword [rsp], 0
    je .o1
    movzx r9d, byte [rbx+1]
.o1:mov r10d, eax                   ; side 0: low nibbles
    and r10d, 15
    mov ecx, r9d
    and ecx, 15
    shl ecx, 4
    or r10d, ecx
    mov r11d, eax                   ; side 1: high nibbles
    shr r11d, 4
    mov ecx, r9d
    and ecx, 0xF0
    or r11d, ecx
    inc rbx
    mov eax, [rsp]                  ; one order byte more with two pawn groups
    add rbx, rax
    movzx r8d, byte [rbp+TBE_MEN]
    imul edi, r13d, TB_PDSZ
    add rdi, r14                    ; record of side 0, file r13
    xor ecx, ecx
.pc:movzx eax, byte [rbx+rcx]       ; piece codes: side 0 low nibble, side 1 high nibble
    mov edx, eax
    and eax, 15
    mov [rdi+TBP_PCS+rcx], al
    cmp r12d, 1
    je .pc1                         ; one side: the high nibbles are not used (and record + 4 is not this file's)
    shr edx, 4
    mov [rdi+4*TB_PDSZ+TBP_PCS+rcx], dl
.pc1:
    inc ecx
    cmp ecx, r8d
    jb .pc
    add rbx, r8
    push r11
    push rdi
    mov esi, r10d
    mov edx, r13d
    call tb_groups
    pop rdi
    pop r11
    test eax, eax
    jz .bad
    cmp r12d, 1
    je .fn
    add rdi, 4*TB_PDSZ
    mov esi, r11d
    mov edx, r13d
    call tb_groups
    test eax, eax
    jz .bad
.fn:inc r13d
    mov eax, [rsp+4]
    xor edx, edx
    div r12d                        ; files
    cmp r13d, eax
    jb .fl
    test bl, 1
    jz .g2
    inc rbx                         ; even address
.g2:xor r13d, r13d                  ; r13 = table number t, file-major: file t / sides, side t mod sides
.sz:mov eax, r13d
    call .rec
    call tb_sizes
    test eax, eax
    jz .bad
    inc r13d
    cmp r13d, [rsp+4]
    jb .sz
    cmp dword [rsp+8], 0
    je .nomap
    mov r9, rbx                     ; DTZ: the value maps
    xor r13d, r13d
.mp:mov eax, r13d
    call .rec
    mov [rdi+TBP_MAP], r9
    movzx eax, byte [rdi+TBP_FL]
    test al, 2
    jz .mpn
    test al, 16
    jz .mn
    test bl, 1                      ; 16-bit values: from an even address
    jz .mw
    inc rbx
.mw:xor ecx, ecx
.mw1:
    mov rax, rbx
    sub rax, r9
    shr rax, 1
    inc rax
    cmp rax, 0xFFFF
    ja .bad
    mov [rdi+TBP_MAPI+rcx*2], ax
    lea rax, [rbx+2]
    cmp rax, r15
    ja .bad
    movzx eax, word [rbx]
    lea rbx, [rbx+rax*2+2]
    inc ecx
    cmp ecx, 4
    jb .mw1
    jmp .mpn
.mn:xor ecx, ecx
.mn1:
    mov rax, rbx
    sub rax, r9
    inc rax
    cmp rax, 0xFFFF
    ja .bad
    mov [rdi+TBP_MAPI+rcx*2], ax
    cmp rbx, r15
    jae .bad
    movzx eax, byte [rbx]
    lea rbx, [rbx+rax+1]
    inc ecx
    cmp ecx, 4
    jb .mn1
.mpn:
    cmp rbx, r15
    ja .bad
    inc r13d
    cmp r13d, [rsp+4]
    jb .mp
    test bl, 1
    jz .nomap
    inc rbx
.nomap:
    xor r13d, r13d
.sp:mov eax, r13d                   ; sparse indexes
    call .rec
    mov [rdi+TBP_SPAR], rbx
    mov eax, [rdi+TBP_NSPR]
    lea rax, [rax+rax*2]
    lea rbx, [rbx+rax*2]
    inc r13d
    cmp r13d, [rsp+4]
    jb .sp
    xor r13d, r13d
.bl:mov eax, r13d                   ; block lengths
    call .rec
    mov [rdi+TBP_BLEN], rbx
    mov eax, [rdi+TBP_NBL]
    lea rbx, [rbx+rax*2]
    inc r13d
    cmp r13d, [rsp+4]
    jb .bl
    xor r13d, r13d
.dt:mov eax, r13d                   ; blocks, each table from a 64-byte boundary
    call .rec
    add rbx, 63
    and rbx, -64
    mov [rdi+TBP_DATA], rbx
    lea rax, [r15+16]
    mov [rdi+TBP_END], rax
    mov eax, [rdi+TBP_NBLK]
    movzx ecx, byte [rdi+TBP_BSH]
    shl rax, cl
    add rbx, rax
    inc r13d
    cmp r13d, [rsp+4]
    jb .dt
    cmp rbx, r15
    ja .bad
    mov eax, [rsp+8]
    mov byte [rbp+TBE_WOK+rax], 1
.out:
    add rsp, 16
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
.rec:                               ; eax = table number -> rdi = its record (side * 4 + file).  clobbers ecx edx
    xor edx, edx
    cmp r12d, 1
    je .r1
    mov edx, eax
    and edx, 1                      ; side
    shr eax, 1                      ; file
.r1:lea eax, [rax+rdx*4]
    imul edi, eax, TB_PDSZ
    add rdi, r14
    ret
.bad:
    OBS tbs_badt, tbs_badt_l        ; info string Syzygy: invalid table <name>.rtbw
    lea rsi, [rbp+TBE_NAME]
    xor ecx, ecx
.bn:cmp byte [rsi+rcx], 0
    je .bp
    inc ecx
    jmp .bn
.bp:call ob_str
    OBS tbs_dot, 1
    mov esi, [rsp+8]
    lea rsi, [tbs_ext+rsi*4]
    mov ecx, 4
    call ob_str
    mov al, 10
    call ob_ch
    call ob_flush
    jmp .out

; tb_groups(rdi = decoder record with TBP_PCS, esi = order byte (low nibble: rank of the leading group in the order, high nibble:
; that of the second pawn group, 15 = none), edx = file of the leading pawn (0 .. 3; 0 without pawns), rbp = tb_ent entry): men
; per group (TBP_GL) and the factor of every group (TBP_GI).  Without pawns the leading group is three men (TBE_UNIQ) or the two
; kings; with pawns it is the pawns of the leading colour, then (pawns on both sides) the other colour's pawns; every further
; group is the men of one piece code.  The group of order rank 0 is the least significant.
; -> eax = 1, or 0 for an inconsistent order.  clobbers rax rcx rdx r8 r9 r10 r11
tb_groups:
    push rbx
    push r12
    push r13
    push r14
    mov r13d, esi                   ; r13 = order byte
    mov r14d, edx                   ; r14 = file
    xor eax, eax
    mov ecx, 8
.z: mov qword [rdi+TBP_GI+rcx*8-8], rax
    dec ecx
    jnz .z
    mov [rdi+TBP_GL], rax
    movzx r8d, byte [rbp+TBE_MEN]
    xor r9d, r9d                    ; r9 = men of the leading group still to join it whatever their code (counted down)
    cmp byte [rbp+TBE_PAWN], 0
    jne .p0
    movzx r9d, byte [rbp+TBE_UNIQ]
    add r9d, 2
.p0:mov byte [rdi+TBP_GL], 1
    xor r10d, r10d                  ; r10 = current group
    mov ecx, 1
.l: cmp ecx, r8d
    jae .le
    dec r9d
    jg .same
    mov al, [rdi+TBP_PCS+rcx]
    cmp al, [rdi+TBP_PCS+rcx-1]
    je .same
    inc r10d
    mov byte [rdi+TBP_GL+r10], 1
    jmp .nx
.same:
    inc byte [rdi+TBP_GL+r10]
.nx:inc ecx
    jmp .l
.le:inc r10d                        ; r10 = number of groups (TBP_GL is 0-terminated)
    xor r12d, r12d                  ; r12 = 1: a second pawn group
    cmp byte [rbp+TBE_PAWN], 0
    je .q0
    cmp byte [rbp+TBE_PC1], 0
    setne r12b
.q0:lea r11d, [r12+1]               ; r11 = next group after the pawn / leading groups
    movzx r8d, byte [rdi+TBP_GL]
    neg r8d
    add r8d, 64                     ; r8 = free squares
    test r12d, r12d
    jz .q1
    movzx eax, byte [rdi+TBP_GL+1]
    sub r8d, eax
.q1:mov ebx, 1                      ; rbx = factor
    mov esi, r13d
    and esi, 15                     ; esi = order rank of the leading group
    mov r9d, r13d
    shr r9d, 4                      ; r9 = order rank of the second pawn group
    test r12d, r12d
    jnz .q2
    mov r9d, 15
.q2:xor ecx, ecx                    ; k
.k: cmp r11d, r10d
    jb .kb
    cmp ecx, esi
    je .kb
    cmp ecx, r9d
    jne .kd
.kb:cmp ecx, 16
    jae .bad
    cmp ecx, esi
    jne .k2
    mov [rdi+TBP_GI], rbx           ; the leading group
    movzx eax, byte [rdi+TBP_GL]
    cmp byte [rbp+TBE_PAWN], 0
    je .k3
    cmp eax, 5
    ja .bad
    shl eax, 2
    add eax, r14d
    mov eax, [tb_lps+rax*4]         ; leading pawns: positions per file
    jmp .k4
.k3:mov eax, 462
    cmp byte [rbp+TBE_UNIQ], 0
    je .k4
    mov eax, 31332
.k4:imul rbx, rax
    jmp .kn
.k2:cmp ecx, r9d
    jne .rest
    mov [rdi+TBP_GI+8], rbx         ; the second pawn group: squares of ranks 2 .. 7 left by the leading pawns
    movzx eax, byte [rdi+TBP_GL+1]
    movzx edx, byte [rdi+TBP_GL]
    neg edx
    add edx, 48
    cmp eax, 5
    ja .bad
    cmp eax, edx
    ja .bad
    shl eax, 6
    add eax, edx
    mov eax, [tb_bin+rax*4]
    imul rbx, rax
    jmp .kn
.rest:
    cmp r11d, r10d
    jae .bad
    mov [rdi+TBP_GI+r11*8], rbx
    movzx eax, byte [rdi+TBP_GL+r11]
    cmp eax, 5
    ja .bad
    cmp eax, r8d
    ja .bad
    mov edx, eax
    shl eax, 6
    add eax, r8d
    mov eax, [tb_bin+rax*4]
    imul rbx, rax
    sub r8d, edx
    inc r11d
.kn:inc ecx
    jmp .k
.kd:mov [rdi+TBP_GI+r10*8], rbx     ; number of positions of the table
    xor eax, eax
    cmp qword [rdi+TBP_GI], 0
    je .r
    test r12d, r12d
    jz .ok
    cmp qword [rdi+TBP_GI+8], 0
    je .r
.ok:mov eax, 1
.r: pop r14
    pop r13
    pop r12
    pop rbx
    ret
.bad:
    xor eax, eax
    jmp .r

; tb_sizes(rdi = decoder record with TBP_GL / TBP_GI, rbx = Huffman parameters in the file, r15 = end of the data): reads the
; parameters, computes TBP_BASE and the symlen of every symbol (tb_symlen).  -> rbx after the parameters, eax = 1 (0 = invalid)
; clobbers rax rcx rdx rsi r8 r9 r10 r11
tb_sizes:
    cmp rbx, r15
    jae .bad
    movzx eax, byte [rbx]
    mov [rdi+TBP_FL], al
    inc rbx
    mov dword [rdi+TBP_NBLK], 0
    mov dword [rdi+TBP_NSPR], 0
    mov dword [rdi+TBP_NBL], 0
    test al, 128
    jz .multi
    mov al, [rbx]                   ; one value for every position
    mov [rdi+TBP_ONE], al
    inc rbx
    mov eax, 1
    ret
.multi:
    xor ecx, ecx
.z: cmp byte [rdi+TBP_GL+rcx], 0
    je .zf
    inc ecx
    cmp ecx, 8
    jb .z
    jmp .bad
.zf:mov r8, [rdi+TBP_GI+rcx*8]      ; r8 = positions
    lea rax, [rbx+9]
    cmp rax, r15
    ja .bad
    movzx eax, byte [rbx]           ; log2 block size
    cmp eax, 16
    ja .bad
    cmp eax, 3
    jb .bad
    mov [rdi+TBP_BSH], al
    movzx ecx, byte [rbx+1]         ; log2 span
    cmp ecx, 30
    ja .bad
    mov [rdi+TBP_SSH], cl
    mov edx, 1
    shl rdx, cl
    lea r9, [r8+rdx-1]
    shr r9, cl                      ; sparse index entries = positions / span, rounded up
    mov [rdi+TBP_NSPR], r9d
    movzx eax, byte [rbx+2]         ; padding of the block lengths
    mov edx, [rbx+3]                ; blocks
    mov [rdi+TBP_NBLK], edx
    add eax, edx
    mov [rdi+TBP_NBL], eax
    movzx eax, byte [rbx+7]         ; longest code
    movzx ecx, byte [rbx+8]         ; shortest code
    test ecx, ecx
    jz .bad
    cmp eax, 63
    ja .bad
    sub eax, ecx
    jb .bad
    inc eax
    cmp eax, TB_MAXNL
    ja .bad
    mov [rdi+TBP_MINL], cl
    mov [rdi+TBP_NL], al
    add rbx, 9
    mov [rdi+TBP_LOW], rbx
    mov r10d, eax                   ; r10 = code lengths
    lea r9, [rax*2]                 ; r9 = bytes of the lowest-symbol list
    lea rdx, [rbx+r9+2]
    cmp rdx, r15
    ja .bad
    mov qword [rdi+TBP_BASE+r10*8-8], 0
    lea r11d, [r10-2]
.bb:test r11d, r11d                 ; base[i] = (base[i+1] + lowest[i] - lowest[i+1]) / 2, longest first
    js .bs0
    mov rdx, [rdi+TBP_BASE+r11*8+8]
    movzx r8d, word [rbx+r11*2]
    add rdx, r8
    movzx r8d, word [rbx+r11*2+2]
    sub rdx, r8
    shr rdx, 1
    mov [rdi+TBP_BASE+r11*8], rdx
    dec r11d
    jmp .bb
.bs0:
    xor r11d, r11d                  ; left-align: base[i] <<= 64 - i - shortest
    movzx r8d, byte [rdi+TBP_MINL]
.bs:cmp r11d, r10d
    jae .bsd
    mov ecx, 64
    sub ecx, r11d
    sub ecx, r8d
    shl qword [rdi+TBP_BASE+r11*8], cl
    inc r11d
    jmp .bs
.bsd:
    add rbx, r9
    movzx eax, word [rbx]           ; symbols
    add rbx, 2
    test eax, eax
    jz .bad
    cmp eax, 4096
    ja .bad
    mov [rdi+TBP_NSYM], eax
    mov [rdi+TBP_TREE], rbx
    lea rdx, [rax+rax*2]
    add rdx, rbx
    cmp rdx, r15
    ja .bad
    mov rdx, [tb_slused]            ; symlen array from the pool
    lea rcx, [rdx+rax]
    cmp rcx, TB_SLPOOL
    ja .bad
    mov [tb_slused], rcx
    add rdx, tb_slpool
    mov [rdi+TBP_SLEN], rdx
    call tb_symlen
    test eax, eax
    jz .bad
    mov eax, [rdi+TBP_NSYM]
    lea rdx, [rax+rax*2]
    add rbx, rdx
    and eax, 1
    add rbx, rax                    ; the pair list is padded to an even length
    mov eax, 1
    ret
.bad:
    xor eax, eax
    ret

; tb_symlen(rdi = decoder record with TBP_TREE, TBP_NSYM, TBP_SLEN): symlen[s] = number of values of symbol s minus one (a leaf, right
; child 0xFFF: 0; a pair: symlen[left] + symlen[right] + 1), depth first with an explicit stack (the children of a symbol may
; have higher numbers).  -> eax = 1, or 0 for a child out of range, a cycle or a symbol of more than 256 values
; clobbers rax rcx rdx rsi r8 r9 r10 r11
tb_symlen:
    push rbx
    push r12
    push r13
    push rdi
    mov r12, [rdi+TBP_TREE]
    mov r13, [rdi+TBP_SLEN]
    mov r11d, [rdi+TBP_NSYM]
    mov edi, tb_dfst
    mov ecx, r11d
    xor eax, eax
    rep stosb
    xor ebx, ebx                    ; rbx = next start symbol
.s: cmp ebx, r11d
    jae .ok
    cmp byte [tb_dfst+rbx], 0
    jne .sn
    mov [tb_dfstk], bx
    mov r10d, 1                     ; r10 = stack height
.t: test r10d, r10d
    jz .sn
    movzx eax, word [tb_dfstk+r10*2-2]
    cmp byte [tb_dfst+rax], 2
    je .pop
    lea rdx, [rax+rax*2]
    movzx ecx, word [r12+rdx+1]
    shr ecx, 4                      ; right child
    cmp ecx, 0xFFF
    jne .pair
    mov byte [r13+rax], 0
    mov byte [tb_dfst+rax], 2
    jmp .pop
.pair:
    movzx r8d, word [r12+rdx]
    and r8d, 0xFFF                  ; left child
    cmp r8d, r11d
    jae .bad
    cmp ecx, r11d
    jae .bad
    mov byte [tb_dfst+rax], 1
    movzx edx, byte [tb_dfst+r8]
    test edx, edx
    jnz .l2
    mov [tb_dfstk+r10*2], r8w
    inc r10d
    jmp .t
.l2:cmp edx, 1
    je .bad                         ; a cycle
    movzx edx, byte [tb_dfst+rcx]
    test edx, edx
    jnz .r2
    mov [tb_dfstk+r10*2], cx
    inc r10d
    jmp .t
.r2:cmp edx, 1
    je .bad
    movzx edx, byte [r13+r8]
    movzx r9d, byte [r13+rcx]
    add edx, r9d
    inc edx
    cmp edx, 255
    ja .bad
    mov [r13+rax], dl
    mov byte [tb_dfst+rax], 2
.pop:
    dec r10d
    jmp .t
.sn:inc ebx
    jmp .s
.ok:mov eax, 1
    jmp .out
.bad:
    xor eax, eax
.out:
    pop rdi
    pop r13
    pop r12
    pop rbx
    ret

; A position for the decoder (tb_raw, tb_rawz, tb_locate): byte men n, byte side to move 0 / 1, n piece codes (+2), n squares
; 0 .. 63, a1 = 0 (+10); the men in any order.

; tb_raw(rsi = position): the value the WDL table stores for the position, side-to-move view -2 .. 2 (no capture resolution:
; positions whose best move is a capture or en passant may hold any value).  -> eax = value, edx = 0, or edx = 1 when there is no
; table (or no decoder).  Read-only on the shared data: callable from any thread.  clobbers rax rcx rdx rdi r8 r9 r10 r11
tb_raw:
    xor edi, edi
    call tb_locate
    test edx, edx
    jnz .f
    call tb_dec
    test edx, edx
    jnz .f
    cmp eax, 4                      ; a WDL value is 0 .. 4 before the shift
    ja .f
    sub eax, 2
    ret
.f: xor eax, eax
    mov edx, 1
    ret

; tb_rawz(rsi = position, ecx = WDL value of the position -2, -1, 1, 2): the distance the DTZ table stores for it, in plies (a
; win or loss stored in moves is doubled, a cursed win or blessed loss always is), before the correction of +1 of a probe.
; -> eax = distance, edx = 0; edx = 2 when the table holds the other side to move; edx = 1 when there is no table (or no
; decoder), for a WDL value 0 and for inconsistent data.  Read-only on the shared data.  clobbers rax rcx rdx rdi r8 r9 r10 r11
tb_rawz:
    push rbx
    lea ebx, [rcx+2]                ; rbx = WDL value + 2
    cmp ebx, 4
    ja .f
    cmp ebx, 2
    je .f
    mov edi, 1
    call tb_locate
    test edx, edx
    jnz .r
    call tb_dec
    test edx, edx
    jnz .f
    movzx ecx, byte [rdi+TBP_FL]
    test cl, 2
    jz .pl
    movzx edx, byte [tbs_wmap+rbx]  ; the value map of this WDL value
    movzx edx, word [rdi+TBP_MAPI+rdx*2]
    add edx, eax
    mov r8, [rdi+TBP_MAP]
    test cl, 16
    jz .mn
    lea r9, [r8+rdx*2]              ; 16-bit values
    lea r10, [r9+2]
    cmp r10, [rdi+TBP_END]
    ja .f
    movzx eax, word [r9]
    jmp .pl
.mn:lea r9, [r8+rdx]                ; 8-bit values
    cmp r9, [rdi+TBP_END]
    jae .f
    movzx eax, byte [r9]
.pl:cmp ebx, 4                      ; plies: a win stored in moves (flag bit 2 clear), a loss in moves (bit 3 clear), and every
    jne .p2                         ; cursed win or blessed loss are doubled
    test cl, 4
    jnz .ok
    jmp .dbl
.p2:test ebx, ebx
    jne .dbl
    test cl, 8
    jnz .ok
.dbl:
    add eax, eax
.ok:xor edx, edx
.r: pop rbx
    ret
.f: xor eax, eax
    mov edx, 1
    pop rbx
    ret

; tb_locate(rsi = position, edi = 0 WDL / 1 DTZ) -> rdi = decoder record of the table and rax = index of the position, edx = 0;
; edx = 1: no table or no decoder; edx = 2 (DTZ): the table holds the other side to move.  Read-only on the shared data.
; clobbers rax rcx rdx rdi r8 r9 r10 r11
tb_locate:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, 32                     ; [rsp] piece codes, [rsp+8] squares, both in index order, [rsp+20] = file kind
    mov [rsp+20], edi
    movzx r15d, byte [rsi]          ; r15 = men
    cmp r15d, 3
    jb .fail
    cmp r15d, TB_MEN
    ja .fail
    xor r8d, r8d                    ; side codes of White (r8) and Black (r9)
    xor r9d, r9d
    xor ecx, ecx
.c: movzx eax, byte [rsi+2+rcx]
    mov edx, eax
    and edx, 7
    jz .fail
    cmp edx, 6
    ja .fail
    je .cn                          ; king
    push rcx
    lea ecx, [rdx*2-2]
    mov edx, 1
    shl edx, cl
    pop rcx
    test eax, 8
    jnz .cb
    add r8d, edx
    jmp .cn
.cb:add r9d, edx
.cn:inc ecx
    cmp ecx, r15d
    jb .c
    cmp r8d, 1023
    ja .fail
    cmp r9d, 1023
    ja .fail
    movzx eax, byte [tb_ms+r8]
    cmp eax, 255
    je .fail
    movzx edx, byte [tb_ms+r9]
    cmp edx, 255
    je .fail
    imul eax, eax, 56
    add eax, edx
    movzx eax, word [tb_idx+rax*2]
    test eax, eax
    jz .fail
    mov r12d, eax
    shr r12d, 15                    ; r12 = 1: White is the second side of the name
    and eax, 0x7FFF
    dec eax
    mov ebx, eax                    ; rbx = entry number
    imul ebp, eax, TB_ESZ
    add rbp, tb_ent
    movzx eax, byte [rsp+20]
    cmp byte [rbp+TBE_WOK+rax], 0
    je .fail
    movzx eax, byte [rsi+1]         ; side to move
    movzx ecx, byte [rbp+TBE_SYM]
    and ecx, eax
    or r12d, ecx                    ; r12 = 1: swap the colours (and flip the board)
    xor eax, r12d
    mov r13d, eax                   ; r13 = side to move of the table
    mov edx, r12d
    shl edx, 3                      ; edx = colour swap of the piece codes (0 / 8)
    imul r14d, r12d, 56             ; r14 = vertical flip of the squares (0 / 56)
    mov dword [rsp+16], 0           ; [rsp+18] = leading pawns, [rsp+19] = 1: a second pawn group
    imul eax, ebx, TB_NPD*TB_PDSZ
    lea rdi, [tb_pd+rax]            ; rdi = records of the class
    cmp byte [rsp+20], 0
    je .wd
    add rdi, 8*TB_PDSZ              ; DTZ: records 8 .. 11
.wd:cmp byte [rbp+TBE_PAWN], 0
    jne .pw
    xor ecx, ecx
.cp:movzx eax, byte [rsi+2+rcx]
    xor eax, edx
    mov [rsp+rcx], al
    movzx eax, byte [rsi+10+rcx]
    xor eax, r14d
    mov [rsp+8+rcx], al
    inc ecx
    cmp ecx, r15d
    jb .cp
    cmp byte [rsp+20], 0            ; record of the side to move (WDL with two sides)
    jne .p2
    cmp byte [rbp+TBE_SYM], 0
    jne .p1
    test r13d, r13d
    jz .p1
    add rdi, 4*TB_PDSZ
.p1:xor ecx, ecx
    jmp .p0
.p2:cmp byte [rbp+TBE_SYM], 0       ; DTZ without pawns: equal sides store either side to move (colours swapped above)
    jne .p1
    movzx eax, byte [rdi+TBP_FL]
    and eax, 1
    cmp eax, r13d
    jne .oth
    jmp .p1
.pw:movzx r9d, byte [rdi+TBP_PCS]   ; pawns: the leading pawns first (their code is the first of the table)
    xor r9d, edx                    ; r9 = their code on the board
    xor r8d, r8d
    xor ecx, ecx
.l1:movzx eax, byte [rsi+2+rcx]
    cmp eax, r9d
    jne .l1n
    xor eax, edx
    mov [rsp+r8], al
    movzx eax, byte [rsi+10+rcx]
    xor eax, r14d
    mov [rsp+8+r8], al
    inc r8d
.l1n:
    inc ecx
    cmp ecx, r15d
    jb .l1
    test r8d, r8d
    jz .fail
    mov [rsp+18], r8b
    xor ecx, ecx
.l2:movzx eax, byte [rsi+2+rcx]     ; then the other men
    cmp eax, r9d
    je .l2n
    xor eax, edx
    mov [rsp+r8], al
    movzx eax, byte [rsi+10+rcx]
    xor eax, r14d
    mov [rsp+8+r8], al
    inc r8d
.l2n:
    inc ecx
    cmp ecx, r15d
    jb .l2
    movzx r8d, byte [rsp+18]        ; the leading pawn: the one with the highest tb_mapp (nearest the edge, then lowest)
    xor ecx, ecx
    mov edx, 1
.mx:cmp edx, r8d
    jae .mxd
    movzx eax, byte [rsp+8+rdx]
    movzx eax, byte [tb_mapp+rax]
    movzx r10d, byte [rsp+8+rcx]
    movzx r10d, byte [tb_mapp+r10]
    cmp eax, r10d
    jbe .mxn
    mov ecx, edx
.mxn:
    inc edx
    jmp .mx
.mxd:movzx eax, byte [rsp+8]
    movzx edx, byte [rsp+8+rcx]
    mov [rsp+8], dl
    mov [rsp+8+rcx], al
    movzx eax, byte [rsp+8]         ; its file, mirrored to a .. d, selects the table
    and eax, 7
    cmp eax, 3
    jbe .f0
    xor eax, 7
.f0:xor ecx, ecx
    cmp byte [rsp+20], 0
    jne .s0
    cmp byte [rbp+TBE_SYM], 0
    jne .s0
    mov ecx, r13d
.s0:lea eax, [rax+rcx*4]
    imul eax, eax, TB_PDSZ
    add rdi, rax
    cmp byte [rsp+20], 0            ; DTZ with pawns: the table of this file holds one side to move (flag bit 0)
    je .s1
    movzx eax, byte [rdi+TBP_FL]
    and eax, 1
    cmp eax, r13d
    jne .oth
.s1:
    cmp byte [rbp+TBE_PC1], 0
    setne byte [rsp+19]
    movzx ecx, byte [rsp+18]        ; the other men from here
.p0:                                ; the men in the order of the table
.ri:lea eax, [r15-1]
    cmp ecx, eax
    jae .rd
    lea edx, [rcx+1]
.rj:cmp edx, r15d
    jae .rin
    mov al, [rdi+TBP_PCS+rcx]
    cmp al, [rsp+rdx]
    jne .rjn
    movzx r8d, byte [rsp+rcx]
    movzx r9d, byte [rsp+rdx]
    mov [rsp+rcx], r9b
    mov [rsp+rdx], r8b
    movzx r8d, byte [rsp+8+rcx]
    movzx r9d, byte [rsp+8+rdx]
    mov [rsp+8+rcx], r9b
    mov [rsp+8+rdx], r8b
    jmp .rin
.rjn:
    inc edx
    jmp .rj
.rin:
    inc ecx
    jmp .ri
.rd:movzx eax, byte [rsp+8]         ; first man on files a .. d
    and eax, 7
    cmp eax, 3
    jbe .h1
    mov eax, 7
    call .flip
.h1:cmp byte [rbp+TBE_PAWN], 0
    jne .pl
    movzx eax, byte [rsp+8]         ; and ranks 1 .. 4
    cmp eax, 31
    jbe .h2
    mov eax, 56
    call .flip
.h2:movzx r9d, byte [rdi+TBP_GL]    ; the first man of the leading group off the a1-h8 diagonal below it
    xor ecx, ecx
.di:cmp ecx, r9d
    jae .dd
    movzx eax, byte [rsp+8+rcx]
    mov edx, eax
    shr eax, 3
    and edx, 7
    sub eax, edx
    jz .dn
    js .dd
    mov edx, ecx                    ; above: mirror at the diagonal from this man on
.tr:cmp edx, r15d
    jae .dd
    movzx eax, byte [rsp+8+rdx]
    mov r8d, eax
    shr eax, 3
    shl r8d, 3
    or eax, r8d
    and eax, 63
    mov [rsp+8+rdx], al
    inc edx
    jmp .tr
.dn:inc ecx
    jmp .di
.dd:movzx r8d, byte [rsp+8]         ; r8, r9, r10 = squares of the first three men
    movzx r9d, byte [rsp+9]
    cmp byte [rbp+TBE_UNIQ], 0
    je .kk
    movzx r10d, byte [rsp+10]
    xor r11d, r11d                  ; r11 = 1 if the second comes after the first
    cmp r9d, r8d
    seta r11b
    xor ecx, ecx                    ; rcx = the third's count of earlier men below it
    cmp r10d, r8d
    seta cl
    xor edx, edx
    cmp r10d, r9d
    seta dl
    add ecx, edx
    mov eax, r8d                    ; first man off the diagonal
    mov edx, r8d
    shr eax, 3
    and edx, 7
    cmp eax, edx
    je .u2
    movzx eax, byte [tb_a1d4+r8]
    imul eax, eax, 63
    add eax, r9d
    sub eax, r11d
    imul eax, eax, 62
    add eax, r10d
    sub eax, ecx
    jmp .lead
.u2:mov eax, r9d                    ; first on the diagonal, second off it
    mov edx, r9d
    shr eax, 3
    and edx, 7
    cmp eax, edx
    je .u3
    mov eax, r8d
    shr eax, 3
    imul eax, eax, 28
    movzx edx, byte [tb_b1h7+r9]
    add eax, edx
    add eax, 6*63
    imul eax, eax, 62
    add eax, r10d
    sub eax, ecx
    jmp .lead
.u3:mov eax, r10d                   ; first two on the diagonal, third off it
    mov edx, r10d
    shr eax, 3
    and edx, 7
    cmp eax, edx
    je .u4
    mov eax, r8d
    shr eax, 3
    imul eax, eax, 7*28
    mov edx, r9d
    shr edx, 3
    sub edx, r11d
    imul edx, edx, 28
    add eax, edx
    movzx edx, byte [tb_b1h7+r10]
    add eax, edx
    add eax, 6*63*62 + 4*28*62
    jmp .lead
.u4:mov eax, r8d                    ; all three on the diagonal
    shr eax, 3
    imul eax, eax, 7*6
    mov edx, r9d
    shr edx, 3
    sub edx, r11d
    imul edx, edx, 6
    add eax, edx
    mov edx, r10d
    shr edx, 3
    sub edx, ecx
    add eax, edx
    add eax, 6*63*62 + 4*28*62 + 4*7*28
    jmp .lead
.kk:movzx eax, byte [tb_a1d4+r8]    ; the two kings
    shl eax, 6
    add eax, r9d
    movzx eax, word [tb_kk+rax*2]
    jmp .lead
.pl:movzx r8d, byte [rsp+18]        ; leading pawns: the others sorted by tb_mapp
    mov ecx, 2
.ps:cmp ecx, r8d
    jae .pd
    movzx r10d, byte [rsp+8+rcx]
    movzx r11d, byte [tb_mapp+r10]
    mov edx, ecx
.pi:cmp edx, 1
    jbe .pp
    movzx eax, byte [rsp+7+rdx]
    movzx r9d, byte [tb_mapp+rax]
    cmp r9d, r11d
    jbe .pp
    mov [rsp+8+rdx], al
    dec edx
    jmp .pi
.pp:mov [rsp+8+rdx], r10b
    inc ecx
    jmp .ps
.pd:movzx eax, byte [rsp+8]
    mov edx, r8d
    shl edx, 6
    add edx, eax
    mov eax, [tb_lpi+rdx*4]         ; index = tb_lpi[n][leading] + sum tb_bin[i][tb_mapp of the i-th other]
    mov ecx, 1
.pb:cmp ecx, r8d
    jae .lead
    movzx edx, byte [rsp+8+rcx]
    movzx edx, byte [tb_mapp+rdx]
    mov r9d, ecx
    shl r9d, 6
    add r9d, edx
    add eax, [tb_bin+r9*4]
    inc ecx
    jmp .pb
.lead:
    imul rax, [rdi+TBP_GI]
    mov r14, rax                    ; r14 = index
    movzx r12d, byte [rdi+TBP_GL]   ; r12 = first man of the group
    mov r13d, 1                     ; r13 = group
.gr:movzx r9d, byte [rdi+TBP_GL+r13]
    test r9d, r9d
    jz .gd
    mov ecx, 1                      ; sort the squares of the group (insertion sort, at most 3)
.so:cmp ecx, r9d
    jae .sd
    lea eax, [r12+rcx]
    movzx r10d, byte [rsp+8+rax]    ; r10 = square to insert
    mov edx, ecx
.si:test edx, edx
    jz .sp
    lea eax, [r12+rdx-1]
    movzx r11d, byte [rsp+8+rax]
    cmp r11d, r10d
    jbe .sp
    mov [rsp+9+rax], r11b
    dec edx
    jmp .si
.sp:lea eax, [r12+rdx]
    mov [rsp+8+rax], r10b
    inc ecx
    jmp .so
.sd:xor r10d, r10d                  ; r10 = sum over the group of tb_bin[i+1][square - men of the earlier groups below it]
    xor ecx, ecx
.gi:cmp ecx, r9d
    jae .ge
    lea eax, [r12+rcx]
    movzx r11d, byte [rsp+8+rax]
    xor edx, edx
    xor eax, eax
.ga:cmp eax, r12d
    jae .gb
    movzx r8d, byte [rsp+8+rax]
    cmp r11d, r8d
    jbe .gn
    inc edx
.gn:inc eax
    jmp .ga
.gb:sub r11d, edx
    cmp r13d, 1                     ; the second pawn group: ranks 2 .. 7 only
    jne .gc
    cmp byte [rsp+19], 0
    je .gc
    sub r11d, 8
.gc:lea eax, [rcx+1]
    shl eax, 6
    add eax, r11d
    mov eax, [tb_bin+rax*4]
    add r10, rax
    inc ecx
    jmp .gi
.ge:imul r10, [rdi+TBP_GI+r13*8]
    add r14, r10
    add r12d, r9d
    inc r13d
    cmp r13d, 8
    jb .gr
.gd:mov rax, r14
    xor edx, edx
    jmp .out
.oth:
    mov edx, 2
    jmp .out
.fail:
    mov edx, 1
.out:
    add rsp, 32
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
.flip:                              ; xor every square with eax (the return address moved the frame by 8)
    xor ecx, ecx
.f1:xor [rsp+16+rcx], al
    inc ecx
    cmp ecx, r15d
    jb .f1
    ret

; tb_dec(rdi = decoder record, rax = index) -> eax = the value stored for the index (see the header), edx = 0; edx = 1 when the
; data contradict themselves (a damaged file: every read stays inside the file).  Read-only on the shared data.
; clobbers rax rcx rdx r8 r9 r10 r11
tb_dec:
    push rbx
    push r12
    push r13
    push r14
    push r15
    test byte [rdi+TBP_FL], 128
    jz .m
    movzx eax, byte [rdi+TBP_ONE]
    jmp .ok
.m: movzx ecx, byte [rdi+TBP_SSH]
    mov rdx, rax
    shr rdx, cl                     ; sparse index entry k = index / span
    mov r8d, [rdi+TBP_NSPR]
    cmp rdx, r8
    jae .bad
    mov r8, [rdi+TBP_SPAR]
    lea rdx, [rdx+rdx*2]
    lea r8, [r8+rdx*2]
    mov ebx, [r8]                   ; rbx = its block
    movzx r9d, word [r8+4]          ; r9 = offset in the block of the value k * span + span / 2
    mov r10d, 1
    shl r10, cl
    lea r11, [r10-1]
    and r11, rax
    shr r10, 1
    sub r11, r10
    add r9, r11                     ; r9 = offset of our value (signed: may fall outside the block)
    mov r12, [rdi+TBP_BLEN]
    mov r8d, [rdi+TBP_NBL]
.ng:cmp rbx, r8
    jae .bad
    test r9, r9
    jns .ps
    dec ebx
    js .bad
    movzx eax, word [r12+rbx*2]
    inc eax
    add r9, rax
    jmp .ng
.ps:movzx eax, word [r12+rbx*2]
    cmp r9, rax
    jle .blk
    inc eax
    sub r9, rax
    inc ebx
    cmp rbx, r8
    jae .bad
    jmp .ps
.blk:
    cmp ebx, [rdi+TBP_NBLK]
    jae .bad
    movzx ecx, byte [rdi+TBP_BSH]
    mov r13, rbx
    shl r13, cl
    add r13, [rdi+TBP_DATA]         ; r13 = next bytes of the block
    mov r14, [r13]
    bswap r14                       ; r14 = bit buffer (most significant bit first)
    add r13, 8
    mov r15d, 64                    ; r15 = valid bits in r14
    movzx r11d, byte [rdi+TBP_MINL]
    mov r12, [rdi+TBP_SLEN]
    mov r10, [rdi+TBP_LOW]
.sym:
    xor ecx, ecx                    ; code length - shortest
.ln:cmp r14, [rdi+TBP_BASE+rcx*8]
    jae .lf
    inc ecx
    jmp .ln
.lf:mov rax, r14
    sub rax, [rdi+TBP_BASE+rcx*8]
    mov r8d, ecx
    mov ecx, 64
    sub ecx, r8d
    sub ecx, r11d
    shr rax, cl
    movzx edx, word [r10+r8*2]
    add eax, edx                    ; eax = symbol
    cmp eax, [rdi+TBP_NSYM]
    jae .bad
    movzx edx, byte [r12+rax]
    inc edx                         ; values of the symbol
    cmp r9, rdx
    jl .fnd
    sub r9, rdx
    lea ecx, [r8+r11]               ; consume the code
    shl r14, cl
    sub r15d, ecx
    cmp r15d, 32
    jg .sym
    add r15d, 32
    lea rdx, [r13+4]
    cmp rdx, [rdi+TBP_END]
    ja .bad
    mov edx, [r13]
    bswap edx
    add r13, 4
    mov ecx, 64
    sub ecx, r15d
    shl rdx, cl
    or r14, rdx
    jmp .sym
.fnd:
    mov rbx, [rdi+TBP_TREE]
.tw:movzx edx, byte [r12+rax]
    test edx, edx
    jz .leaf
    lea rcx, [rax+rax*2]
    movzx r8d, word [rbx+rcx]
    and r8d, 0xFFF                  ; left child
    movzx edx, byte [r12+r8]
    inc edx
    cmp r9, rdx
    jl .left
    sub r9, rdx
    movzx eax, word [rbx+rcx+1]
    shr eax, 4                      ; right child
    jmp .tw
.left:
    mov eax, r8d
    jmp .tw
.leaf:
    lea rcx, [rax+rax*2]
    movzx eax, word [rbx+rcx]
    and eax, 0xFFF                  ; a leaf stores its value in the left field
.ok:xor edx, edx
.out:
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbx
    ret
.bad:
    xor eax, eax
    mov edx, 1
    jmp .out

; tb_cmdraw: console command "tbraw": "tbraw <value>" of the WDL table for the current position (tb_raw), or "tbraw fail".
tb_cmdraw:
    sub rsp, 24
    mov rdi, rsp
    call tbp_pos
    test eax, eax
    jz .fl
    mov rsi, rsp
    call tb_raw
    push rax
    push rdx
    OBS tbs_raw, tbs_raw_l
    pop rdx
    pop rax
    test edx, edx
    jnz .f2
    movsxd rax, eax
    call ob_num
    mov al, 10
    call ob_ch
    jmp .e
.fl:OBS tbs_raw, tbs_raw_l
.f2:OBS tbs_fail, tbs_fail_l
.e: call ob_flush
    add rsp, 24
    ret

; tb_cmdprobe(edi = 0: "tbprobe" -> "tbprobe <WDL value>" (tbp_wdl), 1: "tbdtz" -> "tbdtz <distance>" (tbp_dtz)), or "... fail"
; (castling rights, more than TB_MEN men, a missing table).
tb_cmdprobe:
    push rbx
    sub rsp, 32
    mov ebx, edi
    cmp dword [castle], 0
    jne .fl
    mov rdi, rsp
    call tbp_pos
    test eax, eax
    jz .fl
    test ebx, ebx
    jnz .z
    call tbp_wdl
    jmp .pr
.z: call tbp_dtz
.pr:push rax
    push rdx
    call .lbl
    pop rdx
    pop rax
    test edx, edx
    jnz .f2
    movsxd rax, eax
    call ob_num
    mov al, 10
    call ob_ch
    jmp .e
.fl:call .lbl
.f2:OBS tbs_fail, tbs_fail_l
.e: call ob_flush
    add rsp, 32
    pop rbx
    ret
.lbl:
    test ebx, ebx
    jnz .l2
    OBS tbs_probe, tbs_probe_l
    ret
.l2:OBS tbs_dtzc, tbs_dtzc_l
    ret

; tb_cmdrawz: console command "tbrawz <wdl>" (wdl = -2, -1, 1 or 2): "tbrawz <distance>" of the DTZ table for the current position
; (tb_rawz), "tbrawz other" when the table holds the other side to move, or "tbrawz fail".
tb_cmdrawz:
    push rbx
    sub rsp, 32
    mov rsi, linebuf+6              ; the argument
    xor ebx, ebx
.s: cmp byte [rsi], ' '
    jne .sg
    inc rsi
    jmp .s
.sg:xor edx, edx
    cmp byte [rsi], '-'
    jne .d
    inc edx
    inc rsi
.d: movzx eax, byte [rsi]
    sub eax, '0'
    cmp eax, 9
    ja .fl
    test edx, edx
    jz .d1
    neg eax
.d1:mov ebx, eax                    ; rbx = WDL value
    mov rdi, rsp
    call tbp_pos
    test eax, eax
    jz .fl
    mov rsi, rsp
    mov ecx, ebx
    call tb_rawz
    push rax
    push rdx
    OBS tbs_rawz, tbs_rawz_l
    pop rdx
    pop rax
    cmp edx, 2
    je .ot
    test edx, edx
    jnz .f2
    call ob_num
    mov al, 10
    call ob_ch
    jmp .e
.ot:OBS tbs_other, tbs_other_l
    jmp .e
.fl:OBS tbs_rawz, tbs_rawz_l
.f2:OBS tbs_fail, tbs_fail_l
.e: call ob_flush
    add rsp, 32
    pop rbx
    ret

; ============================================================================================
; The root.  tb_root runs before every search (think of unit 0) when the root position has at most tb_card men and no
; castling rights.  Each legal root move (of the go searchmoves list, if any) is ranked by DTZ: a move that resets the fifty-move
; counter by its WDL value (1, 101, 0, -101, -1 for a win .. a loss), any other by the DTZ of the position after it, one ply
; further away; a mating move 1.  With the fifty-move counter c of the root and dtz the distance after the move:
;   dtz > 0: rank 1000 when dtz + c <= 99 and no position since the last capture or pawn move occurred twice, else 1000 - (dtz + c)
;   dtz < 0: rank -1000 when -2 dtz + c < 100, else -1000 + (-dtz + c);   dtz = 0: rank 0
; (all sure wins rank equal, the search picks among them; when the fifty-move rule or a repetition comes near, the shorter way to
; the next capture or pawn move ranks higher; a loss that the rule may still save ranks above a sure loss).  Without a DTZ table
; for some move the WDL values rank: 1000, 899, 0, -899, -1000 for a win, a cursed win, a draw, a blessed loss, a loss.
; Only the moves of the best rank are searched: they become the go searchmoves list of the search (smoves / nsm; the next go sets
; its own list).  The score printed for the root while the search finds no mate (tb_rsc): with b = 900 under the fifty-move rule,
; else 1: rank >= b: TBW; 0 < rank < b: max(3, rank - 800) / 2 (1 .. 49: a cursed win that the rule nears); 0: 0; and the
; negatives for losses; by WDL: TBW, 1 (cursed win; TBW without the rule), 0, -1, -TBW.  The search probes no position (tb_scard
; 0) after a ranking by DTZ (the ranking alone keeps the result) or when no move wins; after a ranking by WDL with a win it
; probes as usual.  Every ranked move counts as a tablebase hit.
; ============================================================================================

; tb_hasrep -> eax = 1 if a position since the last capture or pawn move occurred twice (the game history held by ustack).
; clobbers rax rcx rdx rsi rdi r8 r9
tb_hasrep:
    mov ecx, [gply]
    mov edx, [halfm]
    cmp edx, ecx
    cmovg edx, ecx                  ; edx = plies back that can repeat (n)
    xor esi, esi                    ; a = 0 .. n - 4: the position a plies back ...
.a: lea eax, [rsi+4]
    cmp eax, edx
    jg .no
    mov r8, [hashk]
    test esi, esi
    jz .k
    mov eax, ecx
    sub eax, esi
    shl eax, 5
    mov r8, [ustack+rax]
.k: lea edi, [rsi+4]                ; ... against b = a + 4, a + 6 .. n plies back
.b: cmp edi, edx
    jg .na
    mov eax, ecx
    sub eax, edi
    shl eax, 5
    cmp [ustack+rax], r8
    je .yes
    add edi, 2
    jmp .b
.na:inc esi
    jmp .a
.yes:
    mov eax, 1
    ret
.no:xor eax, eax
    ret

; tb_rank(eax = dtz of a root move, r14d = fifty-move counter of the root, r15d = 1 after a repetition) -> eax = its rank (see the root above).
; clobbers ecx edx
tb_rank:
    test eax, eax
    jz .r
    js .l
    lea ecx, [rax+r14]              ; a win: dtz + c
    mov eax, 1000
    cmp ecx, 99
    jg .w
    test r15d, r15d
    jz .r
.w: sub eax, ecx
.r: ret
.l: neg eax                         ; a loss: -dtz
    lea edx, [rax*2+r14]
    lea ecx, [rax+r14-1000]
    mov eax, -1000
    cmp edx, 100
    cmovge eax, ecx
    ret

%ifdef TBPROF
; tb_cmdprof: console command "tbprof" (test builds -DTBPROF): "tbprof probes <n> fails <n> cycles <n> checkcycles <n> moves <n>
; reads <n> roots <n> rootcycles <n> slow <n>", the counters of the main thread since the start (tbprof, tests/t_tbspeed.py)
tb_cmdprof:
    push rbx
    push rbp
    push r12
    OBS tbs_prof, tbs_prof_l
    mov rax, [tbprof]
    call ob_num
    lea rbx, [tbs_prn]
    mov ebp, 1
.l: mov al, ' '
    call ob_ch
.c: movzx eax, byte [rbx]           ; the name
    inc rbx
    test al, al
    jz .v
    call ob_ch
    jmp .c
.v: mov al, ' '
    call ob_ch
    mov rax, [tbprof+rbp*8]
    call ob_num
    inc ebp
    cmp ebp, 9
    jb .l
    mov al, 10
    call ob_ch
    call ob_flush
    pop r12
    pop rbp
    pop rbx
    ret
%endif

; tb_root: rank the root moves (see the root above).  Sets tb_scard, tb_rin, tb_rsc, and (ranked) smoves / nsm and tbhits.  Called by think
; (never by a helper) after the go searchmoves list was checked.  clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tb_root:
%ifdef TBPROF
    rdtsc                           ; (test build) the cycles and the rankings of tb_root
    shl rdx, 32
    or rax, rdx
    push rax                        ; (one push: tb_root_core starts on the alignment of a call)
    call tb_root_core
    rdtsc
    shl rdx, 32
    or rax, rdx
    pop rcx
    sub rax, rcx
    add [tbprof+TBF_RCYC], rax
    movzx eax, byte [tb_rin]
    add [tbprof+TBF_ROOT], rax
    ret
tb_root_core:
%endif
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, 2*MOVEBUF+8            ; [rsp]: the root moves, [rsp+MOVEBUF]: their ranks
    mov eax, [tb_card]
    mov [tb_scard], eax
    mov dword [tb_rin], 0
    test eax, eax
    jz .out
    cmp dword [castle], 0
    jne .out
    mov rcx, [cnt]                  ; men on the board
    add rcx, [cnt+8]
    mov rdx, 0x0101010101010101
    imul rcx, rdx
    shr rcx, 56
    cmp ecx, eax
    ja .out
    mov rdi, rsp
    xor esi, esi
    call gen
    mov r12, rax
    mov rbx, rsp                    ; keep the legal moves of the list
    mov rbp, rsp
.c: cmp rbx, r12
    jae .cd
    mov edi, [rbx]
    add rbx, 4
    call in_smoves
    test eax, eax
    jz .c
    mov edi, [rbx-4]
    call domove
    push rax
    call undomove
    pop rax
    test eax, eax
    jz .c
    mov eax, [rbx-4]
    mov [rbp], eax
    add rbp, 4
    jmp .c
.cd:mov r12, rbp                    ; r12 = end of the root moves
    cmp r12, rsp
    je .out
    mov r14d, [halfm]
    call tb_hasrep
    mov r15d, eax
    xor r13d, r13d                  ; r13 = 0: rank by DTZ, 1: by WDL
.rk:xor ebx, ebx
.m: lea rax, [rsp+rbx*4]
    cmp rax, r12
    jae .ranked
    mov edi, [rax]
    call tbp_cls
    mov ebp, eax                    ; ebp = 0: the move does not reset the counter
    mov edi, [rsp+rbx*4]
    call domove
    test r13d, r13d
    jnz .w
    test ebp, ebp
    jz .dz
    call tbp_wdl                    ; a resetting move: by its WDL value
    cmp edx, 1
    je .fail
    mov edi, eax
    neg edi
    call tbp_dbz
    jmp .d2
.dz:call tbp_dtz                    ; else the DTZ after it, one ply further away
    cmp edx, 1
    je .fail
    neg eax
    test eax, eax
    jz .d2
    mov ecx, eax
    sar ecx, 31
    or ecx, 1
    add eax, ecx
.d2:mov ebp, eax
    cmp eax, 2                      ; a mating move: 1
    jne .d3
    call in_check
    test eax, eax
    jz .d3
    call tbp_any
    test eax, eax
    jnz .d3
    mov ebp, 1
.d3:call undomove
    mov eax, ebp
    call tb_rank
    jmp .st
.w: call tbp_wdl                    ; no DTZ table: by WDL
    cmp edx, 1
    je .fail
    neg eax
    movsxd rax, eax
    movsx ebp, word [tb_wrank+rax*2+4]
    call undomove
    mov eax, ebp
.st:mov [rsp+MOVEBUF+rbx*4], eax
    inc ebx
    jmp .m
.fail:
    call undomove
    test r13d, r13d
    jnz .out                        ; neither DTZ nor WDL: no ranking
    mov r13d, 1
    jmp .rk
.ranked:
    mov ecx, -1001                  ; ecx = best rank
    xor edx, edx
.b1:cmp edx, ebx
    jae .b2
    mov eax, [rsp+MOVEBUF+rdx*4]
    cmp eax, ecx
    cmovg ecx, eax
    inc edx
    jmp .b1
.b2:xor edx, edx                    ; the moves of the best rank become the root list
    xor esi, esi
.b3:cmp edx, ebx
    jae .b4
    cmp [rsp+MOVEBUF+rdx*4], ecx
    jne .b5
    mov eax, [rsp+rdx*4]
    mov [smoves+rsi*4], eax
    inc esi
.b5:inc edx
    jmp .b3
.b4:mov [nsm], esi
    add [tbhits], rbx
    mov dword [tb_rin], 1
    mov r8d, [tb_r50]               ; the printed score
    test r13d, r13d
    jnz .sw
    mov edx, 1                      ; b = 900 with the fifty-move rule, else 1
    test r8d, r8d
    mov eax, 900
    cmovnz edx, eax
    mov eax, TBW
    cmp ecx, edx
    jge .sc
    mov eax, -TBW
    neg edx
    cmp ecx, edx
    jle .sc
    xor eax, eax
    test ecx, ecx
    jz .sc
    mov eax, ecx                    ; 0 < |rank| < 900: max(3, |rank| - 800) / 2 with the sign of the rank
    neg eax
    cmovs eax, ecx
    sub eax, 800
    mov edx, 3
    cmp eax, edx
    cmovl eax, edx
    shr eax, 1
    test ecx, ecx
    jns .sc
    neg eax
    jmp .sc
.sw:mov eax, TBW                    ; by WDL
    cmp ecx, 1000
    je .sc
    mov eax, -TBW
    cmp ecx, -1000
    je .sc
    xor eax, eax
    test ecx, ecx
    jz .sc
    mov eax, 1                      ; cursed win / blessed loss: 1 / -1 with the rule, a win / a loss without
    test r8d, r8d
    jnz .s1
    mov eax, TBW
.s1:test ecx, ecx
    jns .sc
    neg eax
.sc:mov [tb_rsc], eax
    test r13d, r13d                 ; the search probes only after a WDL ranking with a win
    jz .nc
    test eax, eax
    jg .out
.nc:mov dword [tb_scard], 0
.out:
    add rsp, 2*MOVEBUF+8
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

%endif                              ; UNIT == 0

; ============================================================================================
; The probes of a position (every unit: the code reads and changes the unit's own board).
;
; tbp_wdl: the WDL value of the position with the captures resolved.  A table stores "don't care" values where the side to move
; has a winning capture (and may store a loss where a capture draws), and it does not know en passant; so every legal capture
; (en passant included) is made and probed first.  A winning capture decides at once; when every legal move is a capture the
; table is not read; otherwise the result is the better of the best capture and the table value.  The probe of a position
; whose best move resets the fifty-move counter (a capture, or with tbp_srch's pawn flag a pawn move) reports it (status 3):
; the DTZ table holds no value for it.
; tbp_dtz: the distance to the next capture or pawn move in plies (the sign that of the WDL value; > 100 or < -100: the win or
; loss is a draw under the fifty-move rule), +-1 inexact as the tables are (see the Syzygy documentation of DTZ50'').  A
; position whose best move resets the counter: 1 (101) for a win (cursed win), -1 (-101) for a loss (blessed loss).  A table
; that holds the other side to move is read through a one-ply search: the best non-resetting move (distance + 1), every
; resetting move counted from its own WDL value, a mating move as 1; a lost position with no legal move (checkmate): -1.
; ============================================================================================

; tbp_pos(rdi = position buffer, 18 bytes): the unit's position in decoder form (see tb_locate).  -> eax = 1, or 0 when it has
; more than TB_MEN men.  clobbers rax rcx rdx r8 r9
tbp_pos:
    mov byte [rdi], 0
    mov eax, [stm]
    shr eax, 3
    mov [rdi+1], al
    mov ecx, 1                      ; piece codes 1 .. 14
.p: mov rdx, [bbp+rcx*8]
.b: test rdx, rdx
    jz .pn
    xor eax, eax
    tzcnt rax, rdx
    lea r8, [rdx-1]
    and rdx, r8
    movzx r9d, byte [rdi]
    cmp r9d, TB_MEN
    jae .no
    mov [rdi+2+r9], cl
    mov [rdi+10+r9], al
    inc byte [rdi]
    jmp .b
.pn:inc ecx
    cmp ecx, 15
    jb .p
    mov eax, 1
    ret
.no:xor eax, eax
    ret


; tbp_dbz(edi = WDL value) -> eax = the distance of a position whose best move resets the fifty-move counter: 1 / 101 / 0 /
; -101 / -1 for 2 / 1 / 0 / -1 / -2
tbp_dbz:
    lea eax, [rdi+2]
    movsx eax, byte [tbp_dbzt+rax]
    ret

; tbp_cls(edi = move) -> eax = 1 if it captures (en passant included), 2 if a pawn moves without capturing, 0 otherwise (the move
; is not made).  clobbers rax rcx rdx
tbp_cls:
    mov eax, edi
    shr eax, 7
    and eax, 127                    ; to
    movzx edx, byte [board+rax]
    test edx, edx
    jnz .c
    mov ecx, edi
    and ecx, 127                    ; from
    movzx ecx, byte [board+rcx]
    and ecx, 7
    cmp ecx, 1
    jne .n
    mov ecx, [epsq]
    test ecx, ecx
    jz .p
    cmp eax, ecx
    je .c                           ; en passant
.p: mov eax, 2
    ret
.c: mov eax, 1
    ret
.n: xor eax, eax
    ret

; tbp_srch(edi = 1: a pawn move resets the counter as a capture does (DTZ), 0: captures only) -> eax = WDL value -2 .. 2, edx = 0
; (the value), 3 (the best move resets the counter, or every legal move is one), 1 (a table is missing: no value).  The board is
; the same afterwards.  clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tbp_srch:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, MOVEBUF+40             ; [rsp] moves, [rsp+MOVEBUF] position, [rsp+MOVEBUF+32] / +36 scratch
    mov r12d, edi                   ; r12 bit 0 = pawn moves count, bit 1 = a legal move that does not reset was made
    mov r13d, -2                    ; r13 = best value of the resetting moves
    xor r14d, r14d                  ; r14 = resetting moves made
    xor r15d, r15d                  ; r15 = legal moves
    mov rdi, rsp
    xor esi, esi
    call gen
    mov rbp, rax                    ; rbp = end of the list
    mov rbx, rsp                    ; rbx = next move
.l: cmp rbx, rbp
    jae .done
    mov edi, [rbx]
    add rbx, 4
    call tbp_cls
    cmp eax, 2
    jne .c1
    test r12d, 1
    jnz .c1
    xor eax, eax                    ; a pawn push counts only for DTZ
.c1:mov [rsp+MOVEBUF+32], eax
    test eax, eax
    jnz .mk
    test r12d, 2                    ; a move that does not reset, after a legal one: not made (only r14 = r15 matters below, and
    jnz .l                          ; r15 > r14 holds already)
.mk:mov edi, [rbx-4]
%if UNIT == 0
%ifdef TBPROF
    inc qword [tbprof+TBF_MOVES]    ; (test build)
%endif
%endif
    call domove
    test eax, eax
    jz .un
    inc r15d
    cmp dword [rsp+MOVEBUF+32], 0
    je .nr
    inc r14d
    xor edi, edi
    call tbp_srch
    mov [rsp+MOVEBUF+32], eax
    mov [rsp+MOVEBUF+36], edx
    call undomove
    cmp dword [rsp+MOVEBUF+36], 1
    je .fail
    mov eax, [rsp+MOVEBUF+32]
    neg eax
    cmp eax, r13d
    jle .l
    mov r13d, eax
    cmp eax, 2
    jl .l
    mov edx, 3                      ; a winning resetting move
    jmp .out
.nr:or r12d, 2
.un:call undomove
    jmp .l
.done:
    test r14d, r14d                 ; every legal move resets the counter: the table is not read (it may not hold the position)
    jz .tab
    cmp r14d, r15d
    jne .tab
    mov eax, r13d
    mov edx, 3
    jmp .out
.tab:
    lea rdi, [rsp+MOVEBUF]
    call tbp_pos
    test eax, eax
    jz .fail
    xor eax, eax
    cmp byte [rsp+MOVEBUF], 2       ; the two kings: a draw
    je .cmp
    lea rsi, [rsp+MOVEBUF]
%if UNIT == 0
%ifdef TBPROF
    inc qword [tbprof+TBF_READS]    ; (test build)
%endif
%endif
    call tb_raw
    test edx, edx
    jnz .fail
.cmp:cmp r13d, eax
    jl .ok
    mov eax, r13d                   ; the best resetting move is as good as the table value
    xor edx, edx
    test eax, eax
    jle .out
    mov edx, 3
    jmp .out
.ok:xor edx, edx
    jmp .out
.fail:
    xor eax, eax
    mov edx, 1
.out:
    add rsp, MOVEBUF+40
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

; tbp_wdl -> eax = WDL value -2 .. 2 of the position with the captures resolved, edx = 0, or edx = 1 (a table is missing).  The
; caller has checked that the position has no castling rights and at most TB_MEN men.  clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tbp_wdl:
%ifdef TBVERIFY
    lea rax, [tbp_wdl_core]
    jmp tbp_verify
tbp_wdl_core:
%endif
    xor edi, edi
    call tbp_srch
    cmp edx, 1
    je .r
    xor edx, edx
.r: ret

%ifdef TBVERIFY
; tbp_verify (test build -DTBVERIFY; rax = the probe to run): the probe must leave the unit's position as it found it (key, game
; ply, fifty-move counter, side to move, castling, incremental scores, piece counts, occupancy); else exit code 20.  Returns the
; probe's eax / edx.
tbp_verify:
%if PAIRS_LAZY
    cmp byte [pend], 0              ; the probe's domove adds a pending pair sum (pair_flush): add it before the snapshot, so that
    je .pf                          ; the scores compared are the complete ones on both sides
    push rax                        ; the probe to run (pair_flush clobbers rax rcx rdx rsi)
    call pair_flush
    pop rax
.pf:
%endif
    sub rsp, 72                     ; [rsp]: the state before (entry rsp = 8 mod 16 -> the call below starts aligned)
    mov rcx, [hashk]
    mov [rsp], rcx
    mov ecx, [gply]
    mov [rsp+8], ecx
    mov ecx, [halfm]
    mov [rsp+12], ecx
    mov ecx, [mgsc]
    mov [rsp+16], ecx
    mov ecx, [egsc]
    mov [rsp+20], ecx
    mov ecx, [stm]
    mov [rsp+24], ecx
    mov ecx, [castle]
    mov [rsp+28], ecx
    mov rcx, [cnt]
    mov [rsp+32], rcx
    mov rcx, [cnt+8]
    mov [rsp+40], rcx
    mov rcx, [bbc]
    mov [rsp+48], rcx
    mov rcx, [bbc+8]
    mov [rsp+56], rcx
    call rax
    mov rcx, [hashk]
    cmp rcx, [rsp]
    jne .bad
    mov ecx, [gply]
    cmp ecx, [rsp+8]
    jne .bad
    mov ecx, [halfm]
    cmp ecx, [rsp+12]
    jne .bad
    mov ecx, [mgsc]
    cmp ecx, [rsp+16]
    jne .bad
    mov ecx, [egsc]
    cmp ecx, [rsp+20]
    jne .bad
    mov ecx, [stm]
    cmp ecx, [rsp+24]
    jne .bad
    mov ecx, [castle]
    cmp ecx, [rsp+28]
    jne .bad
    mov rcx, [cnt]
    cmp rcx, [rsp+32]
    jne .bad
    mov rcx, [cnt+8]
    cmp rcx, [rsp+40]
    jne .bad
    mov rcx, [bbc]
    cmp rcx, [rsp+48]
    jne .bad
    mov rcx, [bbc+8]
    cmp rcx, [rsp+56]
    jne .bad
    add rsp, 72
    ret
.bad:
%ifdef WIN
    mov eax, 60                     ; exit -> ExitProcess
%else
    mov eax, 231                    ; exit_group
%endif
    mov edi, 20
    syscall
%endif

; tbp_any -> eax = 1 if the side to move has a legal move.  clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tbp_any:
    push rbx
    push rbp
    sub rsp, MOVEBUF+8
    mov rdi, rsp
    xor esi, esi
    call gen
    mov rbp, rax
    mov rbx, rsp
.l: cmp rbx, rbp
    jae .no
    mov edi, [rbx]
    add rbx, 4
    call domove
    mov [rsp+MOVEBUF], eax
    call undomove
    cmp dword [rsp+MOVEBUF], 0
    je .l
    mov eax, 1
    jmp .r
.no:xor eax, eax
.r: add rsp, MOVEBUF+8
    pop rbp
    pop rbx
    ret

; tbp_dtz -> eax = DTZ of the position (see the probes above), edx = 0, or edx = 1 (a table is missing).  Same preconditions as tbp_wdl.
; clobbers rax rcx rdx rsi rdi r8 r9 r10 r11
tbp_dtz:
%ifdef TBVERIFY
    lea rax, [tbp_dtz_core]
    jmp tbp_verify
tbp_dtz_core:
%endif
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, MOVEBUF+40
    mov edi, 1
    call tbp_srch
    cmp edx, 1
    je .fail
    mov r12d, eax                   ; r12 = WDL value
    test eax, eax
    jz .ok                          ; a draw: 0
    cmp edx, 3
    jne .tab
    mov edi, r12d                   ; the best move resets the counter
    call tbp_dbz
    jmp .ok
.tab:
    lea rdi, [rsp+MOVEBUF]
    call tbp_pos
    test eax, eax
    jz .fail
    lea rsi, [rsp+MOVEBUF]
    mov ecx, r12d
    call tb_rawz
    cmp edx, 1
    je .fail
    cmp edx, 2
    je .other
    inc eax                         ; the table's distance + 1
    mov ecx, r12d
    neg ecx
    cmovs ecx, r12d                 ; |WDL value|
    cmp ecx, 1
    jne .t1
    add eax, 100                    ; cursed win, blessed loss
.t1:test r12d, r12d
    jns .ok
    neg eax
    jmp .ok
.other:                             ; the table holds the other side to move: a one-ply search
    mov r13d, 0xFFFF                ; r13 = best distance
    mov rdi, rsp
    xor esi, esi
    call gen
    mov rbp, rax
    mov rbx, rsp
.l: cmp rbx, rbp
    jae .ld
    mov edi, [rbx]
    add rbx, 4
    call tbp_cls
    mov r14d, eax                   ; r14 = class (0: neither capture nor pawn move)
    mov edi, [rbx-4]
    call domove
    test eax, eax
    jz .un
    test r14d, r14d
    jz .nz
    xor edi, edi                    ; a resetting move: its distance from its WDL value
    call tbp_srch
    cmp edx, 1
    je .ufail
    mov edi, eax
    call tbp_dbz
    neg eax
    jmp .mv
.nz:call tbp_dtz
    cmp edx, 1
    je .ufail
    neg eax
.mv:mov r15d, eax                   ; r15 = distance of the move
    cmp eax, 1                      ; a mating move: 1
    jne .m2
    call in_check
    test eax, eax
    jz .m2
    call tbp_any
    test eax, eax
    jnz .m2
    mov r13d, 1
.m2:call undomove
    test r14d, r14d
    jnz .m3
    test r15d, r15d                 ; one ply more (a draw stays 0)
    jz .m3
    mov eax, r15d
    sar eax, 31
    or eax, 1
    add r15d, eax
.m3:cmp r15d, r13d
    jge .l
    mov eax, r15d                   ; same sign as the WDL value
    xor eax, r12d
    js .l
    test r15d, r15d
    jz .l
    mov r13d, r15d
    jmp .l
.un:call undomove
    jmp .l
.ufail:
    call undomove
    jmp .fail
.ld:mov eax, r13d
    cmp eax, 0xFFFF
    jne .ok
    mov eax, -1                     ; no legal move: mated
.ok:xor edx, edx
    jmp .out
.fail:
    xor eax, eax
    mov edx, 1
.out:
    add rsp, MOVEBUF+40
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

section .data
tbp_dbzt:   db -1, -101, 0, 101, 1  ; tbp_dbz by WDL value + 2
section .text
%endif                              ; SYZYGY

%ifdef WIN
section .bss
LP_BSSZ:                            ; the end of the static tables of this unit: keep it the last label of .bss
section .text
%endif
