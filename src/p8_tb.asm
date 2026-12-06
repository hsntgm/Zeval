; ============================================================================================
; Syzygy endgame tablebases (build switch SYZYGY, see p1_data.asm; off by default).
;
; Part 1: the table files.
;
; "setoption name SyzygyPath value <dir>[<sep><dir> ...]" (sep ':' on Linux, ';' on Windows; empty or "<empty>" = no tables)
; looks for the WDL file (.rtbw) and the DTZ file (.rtbz) of every material class of 3 .. TB_MEN men in the directories, maps the
; files read-only and records them in tb_ent.  For each file the first directory that holds a valid one is used.  A file is valid
; when its size is 16 mod 64 (the data, a multiple of 64 bytes, then a 16-byte checksum) and it starts with the magic number of
; its kind; an invalid file is reported ("info string Syzygy: invalid file <path>") and skipped.  A DTZ file is only looked for
; when the WDL file of the class was found.  The files are mapped when the option is set, never during a search (UCI sends
; setoption only while the engine waits), so the search never opens a file and needs no lock.  Setting the option again unmaps
; every file first.  The operating system reads a page of a mapped file at its first access (madvise MADV_RANDOM on Linux,
; FILE_FLAG_RANDOM_ACCESS on Windows: no read-ahead).
;
; Material classes.  The pieces of a side other than its king are coded P + 4N + 16B + 64R + 256Q (every count 0 .. 3); tb_ms
; maps the 56 codes of at most 3 pieces to 0 .. 55.  A file is named after its two sides, the stronger first: more pieces, or as
; many pieces and, from the queen down to the pawn, more of the first piece type in which the sides differ (KRPvKR, KQvKR,
; KBNvKR, KRvKR).  tb_idx[tb_ms[white] * 56 + tb_ms[black]] = entry number + 1 (0 = no table), bit 15 set when White is the
; second side of the name (the probe then swaps the colours).
;
; Console command "tbinfo": "tbinfo <tables> <with DTZ> <most men> <SyzygyProbeDepth> <Syzygy50MoveRule 1/0> <SyzygyProbeLimit>",
; then "tb <name> <WDL bytes> <DTZ bytes>" per table (tests/t_syzygy.py).
; ============================================================================================

%if SYZYGY
%if UNIT == 0

%define TB_NENT  160                ; capacity of tb_ent (3 .. 5 men: 145 classes)
%define TB_ESZ   64                 ; one tb_ent entry:
%define TBE_WB   0                  ;   qword: WDL file, base address of the mapping (0 = none)
%define TBE_WS   8                  ;   qword:   its size in bytes
%define TBE_ZB   16                 ;   qword: DTZ file, base address (0 = none)
%define TBE_ZS   24                 ;   qword:   its size
%define TBE_NAME 32                 ;   16 bytes: class name, NUL terminated (e.g. "KRPvKR")
%define TBE_CA   48                 ;   word: code of the first side of the name
%define TBE_CB   50                 ;   word: code of the second side
%define TBE_MEN  52                 ;   byte: men, kings included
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
tbs_info:   db "tbinfo "
tbs_info_l  equ $-tbs_info
tbs_tb:     db "tb "
tbs_tb_l    equ $-tbs_tb
tbs_empty:  db "<empty>",0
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
tb_msok:    resd 1                  ; tb_ms built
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
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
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
.mx:movzx eax, byte [tb_ms+r12]     ; tb_idx: White = second side (colours swapped) first, then White = first side, so that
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
.r: ret
.full:
    OBS tbs_full, tbs_full_l
    call ob_flush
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
    mov al, 10
    call ob_ch
    call ob_flush
    inc ebx
    jmp .l
.e: pop rbx
    ret

%endif                              ; UNIT == 0
%endif                              ; SYZYGY
