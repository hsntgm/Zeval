
; ============================================================
; NUMA (NUMA 1, Lazy SMP builds): placement of the search threads and of their memory on a machine with several NUMA nodes.
; No effect on the search.  Option NumaPolicy: auto (default) / system / none.
;
; Active only when there are 2 or more nodes with processors this process may use, Threads is 2 or more and
;   auto:   Threads > half of the largest node, or Threads >= 4 * the number of nodes larger than 60 % of the largest one;
;   system: always.
; "Node" means an entry of the list.  Linux: a NUMA node.  Windows: a pair of node and processor group, so a node of more than 64
; logical processors is two entries, and a process that is in both groups is bound there (the table is not placed: one node).
; Otherwise nothing is bound or placed, and with Threads 1 or NumaPolicy none the topology is not even read.
;
; Active:
;   - thread k belongs to a node (fill rule: the node with the smallest (threads + 1) / processors, so the node of a unit does not
;     change with Threads) and binds itself to the processors of that node (the main thread too); inactive again, the affinity is restored.
;     The main thread (unit 0) always takes the first entry of the list: its tables are placed at start-up, before any binding.  Windows:
;     the list begins with the node they lie on (K32QueryWorkingSetEx), else with that of the current processor;
;   - Linux: the transposition table is interleaved over the nodes in use, the tables of a unit are preferred on its node
;     (mbind; BSS_HUGE: in whole 2 MB blocks, numa_place_units).  Not when the process already has a memory policy (numactl);
;   - Windows: the transposition table is one slice per node (VirtualAllocExNuma, large pages when the account may); the static tables
;     of each helper unit up to Threads are moved to a block of its node (lp_threads, p6_win.asm; BSS_HUGE 0: they stay, and a page
;     comes from the node of the thread that writes it first).  A unit that searched unbound starts with empty tables.  A unit is
;     moved once at most.  Unit 0's tables stay where the program put them at its start.
; A change of the nodes of the table allocates it again (it is then empty).
; ============================================================
%if NUMA && SMP && UNIT == 0

%define NUMA_MAXN  64               ; nodes (Windows: pairs of node and processor group)
%define NUMA_SET   1024             ; bytes of a Linux cpu set (8192 processors)
%ifndef NUMAROOT
%define NUMAROOT "/sys/devices/system/node/"   ; (test builds point it at a made-up tree: -DNUMAROOT=...)
%endif

global numa_bind

section .data
numa_s0:    db "info string NUMA: policy ",0
numa_auto:  db "auto",0
numa_sys:   db "system",0
numa_none:  db "none",0
align 8
numa_names: dq numa_auto, numa_sys, numa_none
numa_s_n:   db ", nodes "
numa_s_nl   equ $-numa_s_n
numa_s_b:   db ", threads bound:"
numa_s_bl   equ $-numa_s_b
numa_s_nb:  db ", threads not bound"
numa_s_nbl  equ $-numa_s_nb
numa_s_nd:  db " node"
numa_s_h:   db ", hash spread over "
numa_s_hl   equ $-numa_s_h
numa_s_hn:  db " nodes"
numa_s_hd:  db ", hash not placed"
numa_s_hdl  equ $-numa_s_hd
%ifndef WIN
numa_s_mp:  db ", memory policy of the process left alone"
numa_s_mpl  equ $-numa_s_mp
numa_p_on:  db NUMAROOT, "online", 0
numa_p_nd:  db NUMAROOT, "node", 0
numa_p_cl:  db "/cpulist", 0
%else
numa_s_t:   db ", helper tables on their node: "
numa_s_tl   equ $-numa_s_t
numa_s_k32: db "kernel32.dll",0
numa_s_f0:  db "VirtualAllocExNuma",0
numa_s_f1:  db "GetNumaProcessorNodeEx",0
numa_s_f2:  db "GetActiveProcessorGroupCount",0
numa_s_f3:  db "GetProcessAffinityMask",0
numa_s_f4:  db "GetThreadGroupAffinity",0
numa_s_f5:  db "SetThreadGroupAffinity",0
numa_s_f6:  db "GetCurrentThread",0
numa_s_f7:  db "GetCurrentProcessorNumberEx",0
numa_s_f8:  db "SetThreadSelectedCpuSetMasks",0   ; Windows 11 / Server 2022; optional
numa_s_f9:  db "GetProcessGroupAffinity",0        ; optional
numa_s_f10: db "K32QueryWorkingSetEx",0           ; optional
align 8
numa_fnames: dq numa_s_f0, numa_s_f1, numa_s_f2, numa_s_f3, numa_s_f4, numa_s_f5, numa_s_f6, numa_s_f7, numa_s_f8, numa_s_f9, numa_s_f10
%define NUMA_NFN   11
%define NUMA_NREQ  8                ; the first 8 are required
global numa_vnode
numa_vnode: dd -1                   ; lp_alloc (p6_win.asm): the node of the next large page allocation, -1 = the system's choice
%endif

section .bss
alignb 8
numa_mode:  resd 1                  ; 0 auto, 1 system, 2 none
numa_known: resd 1                  ; 1 = the topology has been read
numa_nn:    resd 1                  ; nodes with processors this process may use
numa_on:    resd 1                  ; 1 = threads are bound
numa_gen:   resd 1                  ; raised when numa_on changes (0 = never bound)
numa_os:    resd NUMA_MAXN          ; the system's node number
numa_cnt:   resd NUMA_MAXN          ; its processors
numa_occ:   resd NUMA_MAXN
numa_unit:  resb NUNITS             ; index of the node of unit k
alignb 8
numa_ttmask: resq 16                ; system node numbers the table is placed on (all 0 = not placed)
numa_ttnew:  resq 16
numa_ttok:  resd 1                  ; Linux: 1 = the node policy was set on the table in use
%ifndef WIN
numa_memok: resd 1                  ; 1 = the process has no memory policy of its own: the engine may set one
alignb 8
numa_placed: resq 1                 ; bit k = the state block of unit k has a policy
numa_polv:  resd 1
numa_cur:   resd 1                  ; the node the engine's tables lie on (the list of nodes begins with it)
alignb 8
numa_mems:  resq 16                 ; nodes this process may take memory from (memory, cpuset)
numa_one:   resq 16
numa_page:  resq 1
numa_status: resd 1
numa_allowed: resb NUMA_SET         ; the affinity before the first bind (numa_detect)
numa_tmp:   resb NUMA_SET
numa_online: resb NUMA_SET
numa_mask:  resb NUMA_MAXN * NUMA_SET
numa_buf:   resb 4096
numa_path:  resb 256
%else
alignb 8
numa_fn:    resq NUMA_NFN
numa_ga:    resb 16 * NUMA_MAXN     ; GROUP_AFFINITY of the node: mask (8), group (2), 6 reserved
numa_ga2:   resb 16 * NUMA_MAXN
numa_os2:   resd NUMA_MAXN
numa_cnt2:  resd NUMA_MAXN
numa_prev:  resb 16                 ; main thread's affinity before the first bind (without CPU sets every unbound thread gets it)
numa_pm:    resq 1
numa_sm:    resq 1
numa_pn:    resd 1                  ; PROCESSOR_NUMBER
numa_curp:  resd 1
numa_nodew: resd 1
numa_restr: resd 1                  ; 1 = the process is limited to processors of one group
numa_rgrp:  resd 1
alignb 4
numa_grp:   resw 1                  ; GetProcessGroupAffinity: room for one group (the array must lie on a 4 byte boundary)
numa_ngrp:  resw 1
alignb 8
numa_wsx:   resq 2                  ; K32QueryWorkingSetEx: an address, the attributes of its page
numa_tn:    resd NUMA_MAXN          ; the nodes of the slices of the table
numa_ntn:   resd 1
numa_ttptr: resq 1                  ; a table of slices: first address (0 = the table is one allocation),
numa_ttn:   resd 1                  ;   the number of slices
numa_ttch:  resq 1                  ;   and the bytes of each but the last
%endif

section .text

; numa_update: main thread, no search running (after setoption Threads / NumaPolicy).  Decides, binds the main thread, places the unit
; blocks, and allocates the table again when the set of its nodes changes.  Keeps rbx, rbp, rsi, rdi, r12 .. r15.
numa_update:
    push rbx
    push rbp
    push rsi
    push rdi
    push r12
    push r13
    push r14
    push r15
    call numa_decide                ; eax = 1: bind
    cmp eax, [numa_on]
    je .g
    mov [numa_on], eax
    inc dword [numa_gen]
    xor edi, edi                    ; the main thread; a helper follows before its next search (pool_loop)
    call numa_bind
.g:
%ifndef WIN
    call numa_place_units
%endif
    call numa_ttnodes               ; numa_ttnew
    mov esi, numa_ttnew
    mov edi, numa_ttmask
    mov ecx, 16
    repe cmpsq
    je .d
    mov esi, numa_ttnew
    mov edi, numa_ttmask
    mov ecx, 16
    rep movsq
    call tt_realloc                 ; (p5_main.asm) the same size, placed anew
.d:
%ifdef WIN
%ifdef WINLP
    call lp_threads                 ; (p6_win.asm) helper tables, after the larger hash table: bound, to their nodes; else as without NUMA
%endif
%endif
    pop r15
    pop r14
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbp
    pop rbx
    ret

; numa_decide -> eax = 1 when threads are to be bound
numa_decide:
    cmp dword [numa_mode], 2
    je .no
    cmp dword [nthreads], 2
    jb .no
    call numa_detect
    mov ecx, [numa_nn]
    cmp ecx, 2
    jb .no
    cmp dword [numa_mode], 1
    je .yes
    xor ebx, ebx                    ; ebx = processors of the largest node
    xor esi, esi
.l: cmp [numa_cnt+rsi*4], ebx
    jbe .l1
    mov ebx, [numa_cnt+rsi*4]
.l1:inc esi
    cmp esi, ecx
    jb .l
    lea edx, [rbx+rbx*2]
    add edx, edx                    ; 6 * largest
    xor edi, edi                    ; edi = nodes larger than 60 % of it
    xor esi, esi
.s: mov eax, [numa_cnt+rsi*4]
    lea eax, [rax+rax*4]
    add eax, eax                    ; 10 * cnt
    cmp eax, edx
    jbe .s1
    inc edi
.s1:inc esi
    cmp esi, ecx
    jb .s
    mov eax, [nthreads]
    shr ebx, 1
    cmp eax, ebx
    ja .yes
    shl edi, 2
    cmp eax, edi
    jae .yes
.no:xor eax, eax
    ret
.yes:
    mov eax, 1
    ret

; numa_distribute: numa_unit[k] for every unit: unit 0 the first entry; the others the node with the smallest (units + 1) /
; processors, the first on a tie
numa_distribute:
    push rbx
    mov ecx, [numa_nn]
    test ecx, ecx
    jz .r
    mov edi, numa_occ
    xor eax, eax
    push rcx
    mov ecx, NUMA_MAXN
    rep stosd
    pop rcx
    mov byte [numa_unit], 0         ; unit 0 (the main thread) takes the first entry, whatever its size: that of its tables
    mov dword [numa_occ], 1
    mov r8d, 1                      ; unit
    jmp .u
.k: xor ebx, ebx                    ; best node
    mov esi, 1
.i: cmp esi, ecx
    jae .p
    mov eax, [numa_occ+rsi*4]
    inc eax
    imul eax, [numa_cnt+rbx*4]
    mov edx, [numa_occ+rbx*4]
    inc edx
    imul edx, [numa_cnt+rsi*4]
    cmp eax, edx
    cmovb ebx, esi
    inc esi
    jmp .i
.p: mov [numa_unit+r8], bl
    inc dword [numa_occ+rbx*4]
    inc r8d
.u: cmp r8d, NUNITS
    jb .k
.r: pop rbx
    ret

; numa_ttnodes: numa_ttnew = the system nodes of the threads in use; nothing when unbound, when the engine may not place memory, or
; when all of them are on one node
numa_ttnodes:
    mov edi, numa_ttnew
    mov ecx, 16
    xor eax, eax
    rep stosq
    cmp dword [numa_on], 0
    je .r
%ifndef WIN
    cmp dword [numa_memok], 0
    je .r
%endif
    mov ecx, [nthreads]
    cmp ecx, NUNITS
    jbe .c
    mov ecx, NUNITS
.c: xor esi, esi
.l: movzx eax, byte [numa_unit+rsi]
    mov eax, [numa_os+rax*4]
    bts dword [numa_ttnew], eax     ; (bit string: eax up to 1023)
    inc esi
    cmp esi, ecx
    jb .l
%ifndef WIN
    xor ecx, ecx                    ; a node without memory (or closed by the cpuset) takes no part
.m: mov rax, [numa_mems+rcx*8]
    and [numa_ttnew+rcx*8], rax
    inc ecx
    cmp ecx, 16
    jb .m
%endif
    call numa_popnew
    cmp eax, 2
    jae .r
    mov edi, numa_ttnew
    mov ecx, 16
    xor eax, eax
    rep stosq
.r: ret

numa_popnew:                        ; -> eax = bits set in numa_ttnew
    xor eax, eax
    xor ecx, ecx
.w: mov rdx, [numa_ttnew+rcx*8]
.b: test rdx, rdx
    jz .n
    lea rsi, [rdx-1]
    and rdx, rsi
    inc eax
    jmp .b
.n: inc ecx
    cmp ecx, 16
    jb .w
    ret

; numa_option(rsi = value text, or 0): setoption name NumaPolicy value auto | system | none; anything else is ignored
numa_option:
    test rsi, rsi
    jz .r
    push rbx
.s: cmp byte [rsi], ' '
    jne .e
    inc rsi
    jmp .s
.e: mov r8, rsi
    mov rdx, rsi
.z: cmp byte [rdx], 0
    je .n
    inc rdx
    jmp .z
.n: xor ebx, ebx
.c: mov rsi, r8
    mov rdi, [numa_names+rbx*8]
    call name_is
    test eax, eax
    jnz .set
    inc ebx
    cmp ebx, 3
    jb .c
    pop rbx
    ret
.set:
    mov [numa_mode], ebx
    pop rbx
    call numa_update
    jmp numa_say
.r: ret

; numa_dup(ebx = entry) -> eax = 1: an earlier entry is of the same node.  Keeps rbx, r12.
numa_dup:
    xor edx, edx
.l: cmp edx, ebx
    jae .no
    mov eax, [numa_os+rdx*4]
    cmp eax, [numa_os+rbx*4]
    je .yes
    inc edx
    jmp .l
.yes:
    mov eax, 1
    ret
.no:xor eax, eax
    ret

; numa_say: the state line, only with 2 or more entries in the list.  numa_info (console command "numainfo"): always.
numa_say:
    cmp dword [numa_known], 0
    je .r
    cmp dword [numa_nn], 2
    jae numa_print
.r: ret
numa_info:
    call numa_detect
numa_print:
    push rbx
    push r12
    mov rsi, numa_s0
.s0:mov al, [rsi]
    test al, al
    jz .s1
    push rsi
    call ob_ch
    pop rsi
    inc rsi
    jmp .s0
.s1:mov eax, [numa_mode]
    mov r12, [numa_names+rax*8]
.m: mov al, [r12]
    test al, al
    jz .m1
    call ob_ch
    inc r12
    jmp .m
.m1:OBS numa_s_n, numa_s_nl
    xor ebx, ebx                    ; nodes, each once (Windows: a node of two processor groups has two entries)
    xor r12d, r12d
.cnt:cmp ebx, [numa_nn]
    jae .cn
    call numa_dup
    test eax, eax
    jnz .cs
    inc r12d
.cs:inc ebx
    jmp .cnt
.cn:mov eax, r12d
    call ob_num
    cmp dword [numa_on], 0
    jne .b
    OBS numa_s_nb, numa_s_nbl
    jmp .h
.b: OBS numa_s_b, numa_s_bl
    xor ebx, ebx                    ; node index
.bn:cmp ebx, [numa_nn]
    jae .h
    call numa_dup
    test eax, eax
    jnz .bs
    OBS numa_s_nd, 5
    mov eax, [numa_os+rbx*4]
    call ob_num
    mov al, '='
    call ob_ch
    xor eax, eax                    ; threads of this node
    xor ecx, ecx
    mov r12d, [numa_os+rbx*4]
.bc:cmp ecx, [nthreads]
    jae .bp
    cmp ecx, NUNITS
    jae .bp
    movzx edx, byte [numa_unit+rcx]
    cmp [numa_os+rdx*4], r12d
    jne .bk
    inc eax
.bk:inc ecx
    jmp .bc
.bp:call ob_num
.bs:inc ebx
    jmp .bn
.h:
%ifdef WIN
    mov rax, [numa_ttptr]           ; the table in use is one of slices
    test rax, rax
    jz .hd
    cmp rax, [ttbase]
    jne .hd
%else
    cmp dword [numa_ttok], 0
    je .hd
%endif
    mov esi, numa_ttmask
    mov edi, numa_ttnew
    mov ecx, 16
    rep movsq
    call numa_popnew
    mov r12d, eax
    OBS numa_s_h, numa_s_hl
    mov eax, r12d
    call ob_num
    OBS numa_s_hn, 6
    jmp .p
.hd:OBS numa_s_hd, numa_s_hdl
.p:
%ifdef WIN
%if BSS_HUGE
    mov rax, [lp_onnode]            ; helper units whose tables were placed on their node
    xor r12d, r12d
.ct:shr rax, 1
    adc r12d, 0
    test rax, rax
    jnz .ct
    test r12d, r12d
    jz .nt
    OBS numa_s_t, numa_s_tl
    mov eax, r12d
    call ob_num
.nt:
%endif
%endif
%ifndef WIN
    cmp dword [numa_memok], 0
    jne .nl
    cmp dword [numa_known], 0
    je .nl
    OBS numa_s_mp, numa_s_mpl
.nl:
%endif
    mov al, 10
    call ob_ch
    call ob_flush
    pop r12
    pop rbx
    ret

%ifndef WIN
; ---------------------------------------------------------------- Linux
extern _end

; numa_detect (once): allowed processors, the memory policy and memory nodes of the process, the nodes of sysfs with allowed
; processors, beginning with the node that holds the engine's tables (so the main thread stays with them).  Before the first bind.
numa_detect:
    cmp dword [numa_known], 0
    jne .r
    mov dword [numa_known], 1
    push rbx
    push r12
    push r13
    push r14
    mov eax, 204                    ; sched_getaffinity(0, size, mask) -> bytes written
    xor edi, edi
    mov esi, NUMA_SET
    mov edx, numa_allowed
    syscall
    test rax, rax
    js .done
    mov dword [numa_polv], -1
    mov eax, 239                    ; get_mempolicy(&mode, NULL, 0, NULL, 0)
    mov edi, numa_polv
    xor esi, esi
    xor edx, edx
    xor r10d, r10d
    xor r8d, r8d
    syscall
    test rax, rax
    jnz .nm
    cmp dword [numa_polv], 0        ; MPOL_DEFAULT
    jne .nm
    mov eax, 239                    ; get_mempolicy(NULL, mask, maxnode, NULL, MPOL_F_MEMS_ALLOWED)
    xor edi, edi
    mov esi, numa_mems
    mov edx, 1025
    xor r10d, r10d
    mov r8d, 4
    syscall
    test rax, rax
    jnz .nm
    mov dword [numa_memok], 1
.nm:mov qword [numa_page], lmrtab   ; a table written at start-up: move_pages without a target tells its node
    and qword [numa_page], -4096
    mov dword [numa_status], -1
    mov eax, 279                    ; move_pages(0, 1, &page, NULL, &status, 0)
    xor edi, edi
    mov esi, 1
    mov edx, numa_page
    xor r10d, r10d
    mov r8d, numa_status
    xor r9d, r9d
    syscall
    test rax, rax
    jnz .gc
    mov eax, [numa_status]
    cmp eax, 1023
    ja .gc                          ; (a negative errno: refused)
    mov [numa_cur], eax
    jmp .cur
.gc:mov eax, 309                    ; else the node of the processor: getcpu(NULL, &node, NULL)
    xor edi, edi
    mov esi, numa_cur
    xor edx, edx
    syscall
.cur:
    mov edi, numa_p_on
    call numa_read
    test eax, eax
    jz .done
    mov edi, numa_online
    mov esi, numa_buf
    call numa_parse
    xor r12d, r12d                  ; j: node (numa_cur + j) mod 1024
.n: mov r13d, [numa_cur]
    add r13d, r12d
    and r13d, 1023
    bt dword [numa_online], r13d
    jnc .nx
    cmp dword [numa_nn], NUMA_MAXN
    jae .nx
    mov esi, numa_p_nd              ; "<root>node<n>/cpulist"
    mov edi, numa_path
.c1:lodsb
    test al, al
    jz .c2
    stosb
    jmp .c1
.c2:mov eax, r13d
    mov ebx, 10
    xor ecx, ecx
.d1:xor edx, edx
    div ebx
    add edx, '0'
    push rdx
    inc ecx
    test eax, eax
    jnz .d1
.d2:pop rax
    stosb
    dec ecx
    jnz .d2
    mov esi, numa_p_cl
.c3:lodsb
    stosb
    test al, al
    jnz .c3
    mov edi, numa_path
    call numa_read
    test eax, eax
    jz .nx
    mov edi, numa_tmp
    mov ecx, NUMA_SET / 8
    xor eax, eax
    rep stosq
    mov edi, numa_tmp
    mov esi, numa_buf
    call numa_parse
    mov ebx, [numa_nn]
    mov edi, ebx
    shl edi, 10
    add edi, numa_mask
    xor ecx, ecx
    xor r14d, r14d                  ; processors
.a: mov rax, [numa_tmp+rcx*8]
    and rax, [numa_allowed+rcx*8]
    mov [rdi+rcx*8], rax
.pc:test rax, rax
    jz .pn
    lea rdx, [rax-1]
    and rax, rdx
    inc r14d
    jmp .pc
.pn:inc ecx
    cmp ecx, NUMA_SET / 8
    jb .a
    test r14d, r14d                 ; a node without (allowed) processors gets no thread
    jz .nx
    mov [numa_os+rbx*4], r13d
    mov [numa_cnt+rbx*4], r14d
    inc dword [numa_nn]
.nx:inc r12d
    cmp r12d, 1024
    jb .n
    call numa_distribute
.done:
    pop r14
    pop r13
    pop r12
    pop rbx
.r: ret

; numa_read(edi = path) -> eax = bytes read into numa_buf (NUL terminated), 0 = nothing
numa_read:
    mov eax, 2                      ; open(path, O_RDONLY)
    xor esi, esi
    xor edx, edx
    syscall
    test rax, rax
    js .no
    mov r8d, eax
    xor r9d, r9d
.l: mov edx, 4095
    sub edx, r9d
    jz .c
    xor eax, eax                    ; read
    mov edi, r8d
    lea esi, [numa_buf+r9]
    syscall
    test rax, rax
    jle .c
    add r9d, eax
    jmp .l
.c: mov byte [numa_buf+r9], 0
    mov eax, 3                      ; close
    mov edi, r8d
    syscall
    mov eax, r9d
    ret
.no:xor eax, eax
    ret

; numa_parse(esi = "0-3,8,10-11\n", edi = bit set of NUMA_SET bytes): sets the listed bits below NUMA_SET * 8
numa_parse:
.s: movzx eax, byte [rsi]
    test eax, eax
    jz .r
    sub eax, '0'
    cmp eax, 9
    jbe .a
    inc rsi
    jmp .s
.a: call .int
    mov r8d, eax                    ; first
    mov r9d, eax                    ; last
    cmp byte [rsi], '-'
    jne .b
    inc rsi
    call .int
    mov r9d, eax
.b: cmp r8d, r9d
    ja .s
    cmp r8d, NUMA_SET * 8
    jae .s
    bts dword [rdi], r8d
    inc r8d
    jmp .b
.r: ret
.int:                               ; -> eax = number at rsi, saturated at 2^20
    xor eax, eax
.i: movzx ecx, byte [rsi]
    sub ecx, '0'
    cmp ecx, 9
    ja .e
    inc rsi
    cmp eax, 1 << 20
    jae .i
    lea eax, [rax+rax*4]
    lea eax, [rcx+rax*2]
    jmp .i
.e: ret

; numa_bind(edi = unit of the calling thread): applies the current state to this thread.  Keeps rbx, rbp, rsi, rdi, r12 .. r15.
; Writes no shared variable: a pool thread keeps the numa_gen it has applied in its own register (pool_loop).
numa_bind:
    cmp dword [numa_gen], 0
    je .r                           ; nothing was ever bound
    push rsi
    push rdi
    mov edx, numa_allowed
    cmp dword [numa_on], 0
    je .s
    movzx eax, byte [numa_unit+rdi]
    shl eax, 10
    mov edx, numa_mask
    add edx, eax
.s: mov eax, 203                    ; sched_setaffinity(0 = this thread, size, mask); a refusal leaves the thread where it may run
    xor edi, edi
    mov esi, NUMA_SET
    syscall
    pop rdi
    pop rsi
.r: ret

; numa_place_units (main thread): bound, the state block of each unit in use prefers its node, pages already there are moved; unbound,
; the policies are taken back.  The block of unit k: from tlb_k to the block of the next unit, its evaluation caches included; unit 0:
; tlb_0 .. tlb_end.  BSS_HUGE: in whole 2 MB blocks (the .bss of every unit starts on one, p1_data.asm; unit 0's first block holds
; shared tables too), so no large page is split.  Else the whole pages inside.
numa_place_units:
    push rbx
    push r12
    push r13
    xor ebx, ebx
.k: mov r12, [unit_tab+rbx*8]
%if BSS_HUGE
    and r12, -0x200000              ; the 2 MB block in which the unit's tables begin
%else
    add r12, 4095
    and r12, -4096
%endif
    mov r13d, tlb_end               ; unit 0: its own block only (the shared tables that follow are left alone)
%if BSS_HUGE
    add r13, 0x1FFFFF               ; to the end of its last 2 MB block: unit 1 starts behind it
    and r13, -0x200000
%endif
    test ebx, ebx
    jz .hi
    lea ecx, [rbx+1]
    cmp ecx, NUNITS
    jae .last
    mov r13, [unit_tab+rcx*8]
%if BSS_HUGE
    and r13, -0x200000              ; the next unit's first block
%endif
    jmp .hi
.last:
    mov r13d, _end
%if BSS_HUGE
    add r13, 4095                   ; the end of the mapping (mbind refuses a range with a hole)
%endif
.hi:and r13, -4096
    sub r13, r12
    jbe .nx
    cmp dword [numa_on], 0
    je .off
    cmp dword [numa_memok], 0
    je .nx
    cmp ebx, [nthreads]
    jae .nx
    bts qword [numa_placed], rbx
    jc .nx
    mov edi, numa_one
    mov ecx, 16
    xor eax, eax
    rep stosq
    movzx eax, byte [numa_unit+rbx]
    mov eax, [numa_os+rax*4]
    bt dword [numa_mems], eax
    jnc .nx                         ; a node without memory: nothing to prefer
    bts dword [numa_one], eax
    mov eax, 237                    ; mbind(addr, len, MPOL_PREFERRED, mask, maxnode, MPOL_MF_MOVE); refused: first touch decides
    mov rdi, r12
    mov rsi, r13
    mov edx, 1
    mov r10d, numa_one
    mov r8d, 1025
    mov r9d, 2
    syscall
    jmp .nx
.off:
    btr qword [numa_placed], rbx
    jnc .nx
    mov eax, 237                    ; mbind(addr, len, MPOL_DEFAULT, NULL, 0, 0)
    mov rdi, r12
    mov rsi, r13
    xor edx, edx
    xor r10d, r10d
    xor r8d, r8d
    xor r9d, r9d
    syscall
.nx:inc ebx
    cmp ebx, NUNITS
    jb .k
    pop r13
    pop r12
    pop rbx
    ret

; numa_tt_place (tt_set, before the table is written): interleave a new table over numa_ttmask.  Keeps rax, rbx, r12 .. r15.
numa_tt_place:
    push rax
    mov dword [numa_ttok], 0
    xor eax, eax
    xor ecx, ecx
.o: or rax, [numa_ttmask+rcx*8]
    inc ecx
    cmp ecx, 16
    jb .o
    test rax, rax
    jz .r
    mov rdi, [ttbase]
    cmp rdi, ttfb
    je .r
    mov rsi, [ttbytes]
    mov eax, 237                    ; mbind(base, len, MPOL_INTERLEAVE, mask, maxnode, 0)
    mov edx, 3
    mov r10d, numa_ttmask
    mov r8d, 1025
    xor r9d, r9d
    syscall
    test rax, rax
    jnz .r
    mov dword [numa_ttok], 1
.r: pop rax
    ret

%else
; ---------------------------------------------------------------- Windows
; numa_detect (once): the functions (looked up, so the program still loads where one is missing), the processors this process may use,
; and one entry per (node, processor group); first the entry of the node unit 0's tables lie on, else that of the current processor.
; Before the first bind.
numa_detect:
    cmp dword [numa_known], 0
    jne .r0
    mov dword [numa_known], 1
    push rbp
    mov rbp, rsp
    push rbx
    push rsi
    push rdi
    push r12
    push r13
    push r14
    sub rsp, 64
    and rsp, -16
    mov rcx, numa_s_k32
    call GetModuleHandleA
    test rax, rax
    jz .done
    mov rbx, rax
    xor esi, esi
.f: mov rcx, rbx
    mov rdx, [numa_fnames+rsi*8]
    call GetProcAddress
    mov [numa_fn+rsi*8], rax
    test rax, rax
    jnz .f1
    cmp esi, NUMA_NREQ
    jb .done
.f1:inc esi
    cmp esi, NUMA_NFN
    jb .f
    call GetCurrentProcess
    mov rcx, rax
    mov rdx, numa_pm
    mov r8, numa_sm
    call [numa_fn+3*8]              ; GetProcessAffinityMask
    test eax, eax
    jz .done
    mov rax, [numa_pm]
    test rax, rax                   ; 0 = the process has threads in several groups: not limited
    jz .un
    cmp rax, [numa_sm]
    jne .lim
    ; The mask is the whole group.  With several groups, a process that is in no other one is limited to it (before Windows 11
    ; every process starts so); one in several is not, and the call fails then, there being room for one.
    call [numa_fn+2*8]              ; GetActiveProcessorGroupCount
    cmp ax, 1
    jbe .un
    cmp qword [numa_fn+9*8], 0
    je .un
    call GetCurrentProcess
    mov rcx, rax
    mov rdx, numa_ngrp
    mov word [rdx], 1
    mov r8, numa_grp
    call [numa_fn+9*8]              ; GetProcessGroupAffinity
    test eax, eax
    jz .un
.lim:
    mov dword [numa_restr], 1
.un:call [numa_fn+6*8]              ; GetCurrentThread
    mov rcx, rax
    mov rdx, numa_prev
    call [numa_fn+4*8]              ; GetThreadGroupAffinity
    test eax, eax
    jz .done
    movzx eax, word [numa_prev+8]
    mov [numa_rgrp], eax
    mov rcx, numa_curp
    call [numa_fn+7*8]              ; GetCurrentProcessorNumberEx
    call [numa_fn+2*8]              ; GetActiveProcessorGroupCount
    movzx r12d, ax                  ; groups
    xor r13d, r13d                  ; group
.g: cmp r13d, r12d
    jae .rot
    cmp dword [numa_restr], 0
    je .g1
    cmp r13d, [numa_rgrp]
    jne .gn
.g1:xor r14d, r14d                  ; processor of the group
.p: cmp dword [numa_restr], 0
    je .p1
    mov rax, [numa_pm]
    bt rax, r14
    jnc .pn
.p1:mov eax, r14d
    shl eax, 16
    or eax, r13d
    mov [numa_pn], eax
    mov dword [numa_nodew], 0xFFFF
    mov rcx, numa_pn
    mov rdx, numa_nodew
    call [numa_fn+1*8]              ; GetNumaProcessorNodeEx
    test eax, eax
    jz .pn
    movzx eax, word [numa_nodew]
    cmp eax, 1023
    ja .pn
    xor esi, esi                    ; its entry
.e: cmp esi, [numa_nn]
    jae .new
    mov edi, esi
    shl edi, 4
    cmp [numa_os+rsi*4], eax
    jne .en
    cmp [numa_ga+rdi+8], r13w
    je .add
.en:inc esi
    jmp .e
.new:
    cmp esi, NUMA_MAXN
    jae .pn
    mov [numa_os+rsi*4], eax
    mov edi, esi
    shl edi, 4
    mov qword [numa_ga+rdi], 0
    mov [numa_ga+rdi+8], r13        ; group, reserved words 0
    inc dword [numa_nn]
.add:
    mov rax, [numa_ga+rdi]
    bts rax, r14
    mov [numa_ga+rdi], rax
    inc dword [numa_cnt+rsi*4]
.pn:inc r14d
    cmp r14d, 64
    jb .p
.gn:inc r13d
    jmp .g
.rot:
    ; The first entry is the main thread's (numa_distribute).  Its tables were placed at start-up, on the node of the processor
    ; Windows prefers for it, which need not be the one it runs on now: ask where a page written then lies.
    cmp dword [numa_nn], 2
    jb .dist
    cmp qword [numa_fn+10*8], 0
    je .cur
    mov rax, lmrtab                 ; a table written at start-up
    and rax, -4096
    mov [numa_wsx], rax
    mov qword [numa_wsx+8], 0
    call GetCurrentProcess
    mov rcx, rax
    mov rdx, numa_wsx
    mov r8d, 16
    call [numa_fn+10*8]             ; K32QueryWorkingSetEx
    test eax, eax
    jz .cur
    mov rax, [numa_wsx+8]
    test al, 1                      ; Valid
    jz .cur
    shr eax, 16
    and eax, 63                     ; Node (bits 16 - 21)
    mov r14d, -1                    ; an entry of that node: of the current group when it has one there
    xor esi, esi
.t: cmp esi, [numa_nn]
    jae .tn
    cmp [numa_os+rsi*4], eax
    jne .tx
    mov r14d, esi
    mov edi, esi
    shl edi, 4
    movzx edx, word [numa_curp]
    cmp [numa_ga+rdi+8], dx
    je .found
.tx:inc esi
    jmp .t
.tn:mov esi, r14d
    test esi, esi
    jns .found
.cur:                               ; else the entry of the current processor
    xor esi, esi
.c: cmp esi, [numa_nn]
    jae .dist
    mov edi, esi
    shl edi, 4
    movzx eax, word [numa_curp]
    cmp [numa_ga+rdi+8], ax
    jne .cn
    movzx eax, byte [numa_curp+2]
    mov rdx, [numa_ga+rdi]
    bt rdx, rax
    jc .found
.cn:inc esi
    jmp .c
.found:
    test esi, esi
    jz .dist
    xor ecx, ecx                    ; j: entry (esi + j) mod nn to the copy
.cp:mov eax, esi
    add eax, ecx
    cmp eax, [numa_nn]
    jb .cq
    sub eax, [numa_nn]
.cq:mov edx, [numa_os+rax*4]
    mov [numa_os2+rcx*4], edx
    mov edx, [numa_cnt+rax*4]
    mov [numa_cnt2+rcx*4], edx
    shl eax, 4
    mov edi, ecx
    shl edi, 4
    mov rdx, [numa_ga+rax]
    mov [numa_ga2+rdi], rdx
    mov rdx, [numa_ga+rax+8]
    mov [numa_ga2+rdi+8], rdx
    inc ecx
    cmp ecx, [numa_nn]
    jb .cp
    mov esi, numa_os2
    mov edi, numa_os
    mov ecx, NUMA_MAXN
    rep movsd
    mov esi, numa_cnt2
    mov edi, numa_cnt
    mov ecx, NUMA_MAXN
    rep movsd
    mov esi, numa_ga2
    mov edi, numa_ga
    mov ecx, 2*NUMA_MAXN
    rep movsq
.dist:
    call numa_distribute
.done:
    lea rsp, [rbp-48]
    pop r14
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbx
    pop rbp
.r0:ret

; numa_bind(edi = unit of the calling thread): applies the current state to this thread.  CPU sets where Windows has them (taken back
; without a trace), else the group affinity (unbound: the one of the main thread before the first bind).  Keeps rbx, rbp, rsi, rdi, r12 .. r15.
numa_bind:
    cmp dword [numa_gen], 0
    je .r                           ; nothing was ever bound
    push rbp
    mov rbp, rsp
    push rbx
    push rsi
    push rdi
    sub rsp, 40
    and rsp, -16
    mov ebx, edi
    movzx esi, byte [numa_unit+rbx]
    shl esi, 4
    add esi, numa_ga                ; the node of the unit
    call [numa_fn+6*8]              ; GetCurrentThread
    mov rcx, rax
    cmp qword [numa_fn+8*8], 0
    je .grp
    xor edx, edx                    ; SetThreadSelectedCpuSetMasks(thread, masks, count); NULL, 0 = back to the default
    xor r8d, r8d
    cmp dword [numa_on], 0
    je .cs
    mov rdx, rsi
    mov r8d, 1
.cs:call [numa_fn+8*8]
    jmp .x
.grp:
    mov rdx, rsi
    cmp dword [numa_on], 0
    jne .set
    mov edx, numa_prev
.set:
    xor r8d, r8d
    call [numa_fn+5*8]              ; SetThreadGroupAffinity(thread, affinity, NULL)
.x: lea rsp, [rbp-24]
    pop rdi
    pop rsi
    pop rbx
    pop rbp
.r: ret

; numa_tt_alloc(ebx = MB) -> rax = a zeroed table of one slice per node of numa_ttmask, or 0 (not placed, or it cannot be done: tt_alloc
; goes on as without NUMA).  The slices are separate allocations at adjacent addresses: the preferred node counts only for a new one.
; Keeps rbx, rsi, rdi, r12 .. r15.
numa_tt_alloc:
    push rbp
    mov rbp, rsp
    push rbx
    push rsi
    push rdi
    push r12
    push r13
    push r14
    push r15
    sub rsp, 88                     ; shadow space, two stack arguments
    and rsp, -16
    mov qword [numa_ttptr], 0
    xor ecx, ecx                    ; the nodes, ascending
    xor edx, edx
.n: bt dword [numa_ttmask], ecx
    jnc .nn
    cmp edx, NUMA_MAXN
    jae .nn
    mov [numa_tn+rdx*4], ecx
    inc edx
.nn:inc ecx
    cmp ecx, 1024
    jb .n
    mov [numa_ntn], edx
    cmp edx, 2
    jb .no
    mov r12d, ebx
    shl r12, 20                     ; r12 = bytes
    mov r13d, 0x200000              ; r13 = alignment of the slices
    xor r15d, r15d                  ; r15 = 1: large pages
%if TT_HUGE
    mov dword [lp_tte], 0
    cmp dword [lp_ok], 0
    je .sm
    mov rax, [lp_min]
    cmp rax, r13
    cmova r13, rax
    lea rcx, [rax-1]
    test r12, rcx
    jnz .sm
    mov r15d, 1
.sm:
%endif
    mov rax, r12
    xor edx, edx
    mov ecx, [numa_ntn]
    div rcx
    mov rcx, r13
    neg rcx
    and rax, rcx
    jz .no                          ; fewer bytes than one unit of alignment per node
    mov [numa_ttch], rax
    mov edi, 8                      ; tries (the addresses may be taken in between, large pages may run out)
.try:
    dec edi
    js .no
    xor ecx, ecx                    ; find free addresses: reserve, then give back
    lea rdx, [r12+r13]
    mov r8d, 0x2000                 ; MEM_RESERVE
    mov r9d, 1                      ; PAGE_NOACCESS
    call VirtualAlloc
    test rax, rax
    jz .no
    lea r14, [rax+r13-1]
    mov rcx, r13
    neg rcx
    and r14, rcx                    ; r14 = base
    mov rcx, rax
    xor edx, edx
    mov r8d, 0x8000                 ; MEM_RELEASE
    call VirtualFree
    xor esi, esi                    ; slice
.s: mov rbx, rsi
    imul rbx, [numa_ttch]           ; offset
    mov rdx, [numa_ttch]
    mov eax, [numa_ntn]
    dec eax
    cmp esi, eax
    jne .sz
    mov rdx, r12
    sub rdx, rbx                    ; the last slice takes the rest
.sz:add rbx, r14                    ; rbx = address, rdx = bytes
%if TT_HUGE
    test r15d, r15d
    jz .small
    mov eax, [numa_tn+rsi*4]
    mov [numa_vnode], eax
    mov rcx, rbx
    call lp_alloc                   ; (p6_win.asm) with the privilege, on [numa_vnode]; rax, edx = error
    mov dword [numa_vnode], -1
    test rax, rax
    jnz .got
    mov [lp_tte], edx
    jmp .got
.small:
%endif
    mov [rsp+64], rdx
    call GetCurrentProcess
    mov rcx, rax
    mov rdx, rbx
    mov r8, [rsp+64]
    mov r9d, 0x3000                 ; MEM_COMMIT | MEM_RESERVE
    mov qword [rsp+32], 4           ; PAGE_READWRITE
    mov eax, [numa_tn+rsi*4]
    mov [rsp+40], rax               ; preferred node
    call [numa_fn+0*8]              ; VirtualAllocExNuma
.got:
    cmp rax, rbx
    jne .fail
    inc esi
    cmp esi, [numa_ntn]
    jb .s
    mov [numa_ttptr], r14
    mov eax, [numa_ntn]
    mov [numa_ttn], eax
%if TT_HUGE
    mov [lp_ttl], r15d              ; what lp_info says about the table
    test r15d, r15d
    jz .kept
    mov dword [lp_tte], 0           ; on large pages after a retry: drop the error of the failed try
.kept:
%endif
    mov rax, r14
    jmp .x
.fail:
    test rax, rax                   ; (an allocation elsewhere than asked for cannot happen; give it back all the same)
    jz .fl
    mov rcx, rax
    xor edx, edx
    mov r8d, 0x8000
    call VirtualFree
.fl:test esi, esi                   ; give the earlier slices back
    jz .f2
    dec esi
    mov rcx, rsi
    imul rcx, [numa_ttch]
    add rcx, r14
    xor edx, edx
    mov r8d, 0x8000
    call VirtualFree
    jmp .fl
.f2:test edi, 1                     ; every second failure: go on with normal pages
    jnz .try
    xor r15d, r15d
    jmp .try
.no:xor eax, eax
.x: lea rsp, [rbp-56]
    pop r15
    pop r14
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbx
    pop rbp
    ret

; numa_tt_free(rdi = table) -> eax = 1: it was a table of slices and is given back.  Keeps rbx, rsi, rdi, r12 .. r15.
numa_tt_free:
    test rdi, rdi
    jz .no
    cmp rdi, [numa_ttptr]
    jne .no
    push rbp
    mov rbp, rsp
    push rbx
    push rdi
    sub rsp, 32
    and rsp, -16
    xor ebx, ebx
.l: mov rcx, rbx
    imul rcx, [numa_ttch]
    add rcx, [numa_ttptr]
    xor edx, edx
    mov r8d, 0x8000                 ; MEM_RELEASE
    call VirtualFree
    inc ebx
    cmp ebx, [numa_ttn]
    jb .l
    mov qword [numa_ttptr], 0
    lea rsp, [rbp-16]
    pop rdi
    pop rbx
    pop rbp
    mov eax, 1
    ret
.no:xor eax, eax
    ret
%endif                              ; WIN
section .text
%endif                              ; NUMA && SMP && UNIT == 0

%ifdef WIN
section .bss
LP_BSSZ:                            ; the end of the static tables of this unit: keep it the last label of .bss
section .text
%endif
