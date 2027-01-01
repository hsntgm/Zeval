%if UNIT == 0

%ifdef WIN
; ============================================================================================
; Windows x64 platform layer.  Assembled only with -DWIN; the Linux build never sees this file.
;
; The engine talks to the OS through eight Linux system calls.  p1_data.asm redefines the
; mnemonic "syscall" as "call os_syscall", so the engine core (movegen, search, eval, UCI) is
; the same code as on Linux.  os_syscall emulates the calls on top
; of kernel32.dll (present on every Windows installation; no C runtime, no other DLL):
;
;      0 read           -> data from the stdin reader thread (ReadFile runs there)
;      1 write          -> WriteFile (loops until everything is written)
;      7 poll           -> look at the reader thread's flags / WaitForSingleObject for the timeout
;      9 mmap           -> VirtualAlloc (anonymous read/write memory: the transposition table, option Hash)
;     11 munmap         -> VirtualFree
;     16 ioctl TCGETS   -> "is stdin a console?"  (GetConsoleMode)
;     60 exit           -> ExitProcess
;    228 clock_gettime  -> QueryPerformanceCounter (monotonic, sub-microsecond)
; With SYZYGY 1 (the tablebase files, p8_tb.asm) also:
;      2 open           -> CreateFileW (read only; the UTF-8 path converted with MultiByteToWideChar), returns the handle
;      3 close          -> CloseHandle
;      5 fstat          -> GetFileSizeEx (fills st_size only)
;      9 mmap of a file -> CreateFileMappingW + MapViewOfFile (read only; mmap without MAP_ANONYMOUS)
;     11 munmap         -> UnmapViewOfFile, and VirtualFree when the address is not a mapped view
;     28 madvise        -> nothing (the random-access hint is given to CreateFileW)
;
; Why a reader thread: the engine must notice "stop"/"quit" while it searches.  A blocking
; ReadFile in a helper thread works the same for pipes (GUIs), consoles and redirected files and
; does not depend on PeekNamedPipe (which not every pipe type supports).  While searching, the
; engine's poll costs two memory reads - no system call at all.
;
; Register contract of os_syscall = Linux syscall contract: every register is preserved
; except rax (result), rcx and r11.  (Windows API calls destroy rdx, r8-r11, so those are
; saved here; rbx, rbp, rsi, rdi, r12-r15 are preserved by the Windows ABI itself.)
; The engine does not keep the stack 16-byte aligned, so os_syscall aligns it itself and
; reserves the 32-byte shadow space required by the Windows x64 calling convention.
; ============================================================================================
extern GetStdHandle, ReadFile, WriteFile, ExitProcess, GetConsoleMode
extern QueryPerformanceCounter, QueryPerformanceFrequency
extern CreateEventA, CreateThread, SetEvent, WaitForSingleObject, CloseHandle
extern VirtualAlloc, VirtualFree
%if TT_HUGE || BSS_HUGE
extern VirtualQuery, VirtualProtect, FlushInstructionCache
extern GetLargePageMinimum, GetNumaHighestNodeNumber, GetCurrentProcess, GetLastError, GetModuleHandleA, GetProcAddress
%elif NUMA && SMP
extern GetCurrentProcess, GetModuleHandleA, GetProcAddress     ; p9_numa.asm
%endif
%if SYZYGY
extern CreateFileW, GetFileSizeEx, CreateFileMappingW, MapViewOfFile, UnmapViewOfFile, MultiByteToWideChar
%endif
global win_entry

section .bss
w_hin:      resq 1              ; stdin handle
w_hout:     resq 1              ; stdout handle
w_qpf:      resq 1              ; QueryPerformanceFrequency (ticks per second)
w_iscon:    resd 1              ; 1 if stdin is a console
w_n:        resd 1              ; DWORD out parameter shared by the API calls
w_rdn:      resd 1              ; bytes read by the reader thread's ReadFile
w_rdsz:     resd 1              ; reader chunk size (console reads stay small)
w_slen:     resd 1              ; bytes in w_stage            (valid while w_avail = 1)
w_spos:     resd 1              ; bytes of w_stage already handed to the engine
w_avail:    resd 1              ; 1: w_stage holds unread input
w_eof:      resd 1              ; 1: end of file / broken pipe / read error reached
w_pfd:      resq 1              ; pollfd pointer of the poll call in progress
w_evdata:   resq 1              ; auto-reset event: reader -> engine, "w_avail or w_eof was set"
w_evfree:   resq 1              ; auto-reset event: engine -> reader, "w_stage was consumed"
w_tmp:      resq 2              ; LARGE_INTEGER scratch
%if SYZYGY
w_fsz:      resq 1              ; LARGE_INTEGER: GetFileSizeEx
w_wpath:    resw LINEMAX+32     ; UTF-16 path for CreateFileW
%endif
alignb 16
w_stage:    resb 65536          ; hand-over buffer between reader thread and engine
section .text

; --------------------------------------------------------------------------------------------
; Process entry point (linker option /ENTRY:win_entry).
; The loader enters with rsp = 8 (mod 16) and a return address on the stack.
win_entry:
    sub rsp, 56                 ; 32 bytes shadow space + 2 stack args + alignment
%if TT_HUGE || BSS_HUGE
    call lp_init                ; large pages; first, because it moves .bss: nothing may have written there yet
%endif
    mov ecx, -10                ; STD_INPUT_HANDLE
    call GetStdHandle
    mov [w_hin], rax
    mov ecx, -11                ; STD_OUTPUT_HANDLE
    call GetStdHandle
    mov [w_hout], rax
    lea rcx, [w_qpf]
    call QueryPerformanceFrequency
    mov dword [w_rdsz], 65536
    mov rcx, [w_hin]
    lea rdx, [w_n]
    call GetConsoleMode
    test eax, eax
    jz .nc
    mov dword [w_iscon], 1      ; interactive console
    mov dword [w_rdsz], 4096
.nc:
    ; two auto-reset events (initially not signaled)
    xor ecx, ecx
    xor edx, edx
    xor r8d, r8d
    xor r9d, r9d
    call CreateEventA
    mov [w_evdata], rax
    xor ecx, ecx
    xor edx, edx
    xor r8d, r8d
    xor r9d, r9d
    call CreateEventA
    mov [w_evfree], rax
    cmp qword [w_evdata], 0     ; an event could not be created: behave like an empty stdin
    je .noth
    test rax, rax
    jz .noth
    ; stdin reader thread (256 KB stack reservation)
    xor ecx, ecx
    mov edx, 0x40000
    lea r8, [w_reader]
    xor r9d, r9d
    mov dword [rsp+32], 0x10000 ; STACK_SIZE_PARAM_IS_A_RESERVATION
    mov qword [rsp+40], 0
    call CreateThread
    test rax, rax
    jnz .th
.noth:
    mov dword [w_eof], 1        ; no thread: behave like an empty stdin
.th:
    ; Linux starts a process with the x87 control word 0x037F (64-bit mantissa); Windows starts
    ; with 0x027F (53-bit).  init_lmr builds the late-move-reduction table with x87 fyl2x, so the
    ; control word is pinned to the Linux value: the search tree stays identical to the Linux build.
    mov word [w_n], 0x037F
    fldcw word [w_n]
    add rsp, 56
    and rsp, -16                ; same alignment the Linux _start sees
    jmp _start

; --------------------------------------------------------------------------------------------
; stdin reader thread: ReadFile -> w_stage -> signal -> wait until the engine consumed it.
; Entered as a Windows thread start routine: rsp = 8 (mod 16).
w_reader:
    sub rsp, 56
.rl:mov rcx, [w_hin]
    lea rdx, [w_stage]
    mov r8d, [w_rdsz]
    lea r9, [w_rdn]
    mov qword [rsp+32], 0       ; lpOverlapped
    call ReadFile
    test eax, eax
    jz .re                      ; error / broken pipe -> end of input
    mov eax, [w_rdn]
    test eax, eax
    jz .re                      ; 0 bytes -> end of input
    mov [w_slen], eax
    mov dword [w_spos], 0
    mov dword [w_avail], 1      ; publish (x86 keeps the stores in order)
    mov rcx, [w_evdata]
    call SetEvent
    mov rcx, [w_evfree]
    mov edx, -1                 ; INFINITE: wait until the engine has taken the whole chunk
    call WaitForSingleObject
    jmp .rl
.re:mov dword [w_eof], 1
    mov rcx, [w_evdata]
    call SetEvent
    xor eax, eax
    add rsp, 56
    ret

; --------------------------------------------------------------------------------------------
; os_syscall: eax = Linux syscall number; arguments in rdi, rsi, rdx as on Linux.
os_syscall:
    push rbp
    mov rbp, rsp
    push rdx                    ; [rbp- 8] original rdx (byte count / timeout)
    push r8
    push r9
    push r10
    push rbx
    push r12                    ; [rbp-48]
    sub rsp, 64                 ; shadow space + stack arguments
    and rsp, -16
    cmp eax, 1
    je .write
    test eax, eax
    jz .read
    cmp eax, 7
    je .poll
    cmp eax, 9
    je .mmap
    cmp eax, 11
    je .munmap
    cmp eax, 228
    je .clock
    cmp eax, 60
    je .exit
    cmp eax, 16
    je .ioctl
%if SYZYGY
    cmp eax, 2
    je .open
    cmp eax, 3
    je .close
    cmp eax, 5
    je .fstat
    cmp eax, 28
    je .madvise
%endif
    mov rax, -38                ; ENOSYS
.ret:
    lea rsp, [rbp-48]
    pop r12
    pop rbx
    pop r10
    pop r9
    pop r8
    pop rdx
    pop rbp
    ret

; write(fd=1, rsi=buf, rdx=len): loop until everything is written
.write:
    mov rbx, rsi
    mov r12, rdx
.w1:test r12, r12
    jle .wok
    mov rcx, [w_hout]
    mov rdx, rbx
    mov r8, r12
    cmp r8, 32768
    jbe .w2
    mov r8d, 32768
.w2:lea r9, [w_n]
    mov qword [rsp+32], 0       ; lpOverlapped
    call WriteFile
    test eax, eax
    jz .werr
    mov eax, [w_n]
    test eax, eax
    jz .werr
    add rbx, rax
    sub r12, rax
    jmp .w1
.wok:
    mov rax, [rbp-8]
    jmp .ret
.werr:
    mov rax, -5                 ; EIO (the engine ignores the result of write)
    jmp .ret

; read(fd=0, rsi=buf, rdx=len) -> bytes read; 0 at end of file / broken pipe / error
.read:
    mov r12, rsi                ; r12 = destination
    mov rbx, [rbp-8]            ; rbx = requested length
.rw:cmp dword [w_avail], 0
    jne .rhave
    cmp dword [w_eof], 0
    jne .reof
    mov rcx, [w_evdata]
    mov edx, -1                 ; INFINITE
    call WaitForSingleObject
    jmp .rw
.rhave:
    mov eax, [w_slen]
    sub eax, [w_spos]           ; bytes still in the stage
    cmp rax, rbx
    jae .rn
    mov rbx, rax                ; rbx = n = min(left, requested)
.rn:push rsi                    ; the engine expects rsi / rdi back unchanged
    push rdi
    mov rcx, rbx
    mov rdi, r12
    lea rsi, [w_stage]
    mov eax, [w_spos]
    add rsi, rax
    rep movsb
    pop rdi
    pop rsi
    add [w_spos], ebx
    mov eax, [w_spos]
    cmp eax, [w_slen]
    jb .rdone                   ; part of the chunk is left
    mov dword [w_avail], 0      ; chunk fully consumed:
    mov rcx, [w_evdata]         ;   clear a possibly stale "data" signal,
    xor edx, edx
    call WaitForSingleObject
    mov rcx, [w_evfree]         ;   and let the reader fetch the next chunk
    call SetEvent
.rdone:
    mov rax, rbx
    jmp .ret
.reof:
    xor eax, eax
    jmp .ret

; poll(rdi=pollfd[1], 1, timeout ms): revents (word at pollfd+6) = 1 POLLIN or 0x10 POLLHUP
.poll:
    mov [w_pfd], rdi
    movsxd r12, dword [rbp-8]   ; timeout (0 while searching, 100 while waiting for "stop")
.pl:cmp dword [w_avail], 0
    jne .pdata
    cmp dword [w_eof], 0
    jne .phup
    test r12, r12
    jz .pnone
    mov rcx, [w_evdata]
    mov edx, r12d               ; a negative timeout becomes INFINITE
    call WaitForSingleObject
    test eax, eax
    jnz .pnone                  ; WAIT_TIMEOUT
    xor r12d, r12d              ; woken by the reader: look at the flags once more
    jmp .pl
.pdata:
    mov rdx, [w_pfd]
    mov word [rdx+6], 1
    mov eax, 1
    jmp .ret
.phup:
    mov rdx, [w_pfd]
    mov word [rdx+6], 0x10
    mov eax, 1
    jmp .ret
.pnone:
    mov rdx, [w_pfd]
    mov word [rdx+6], 0
    xor eax, eax
    jmp .ret

; mmap(0, rsi=len, ...) -> zeroed read/write memory, or -ENOMEM
.mmap:
%if SYZYGY
    test r10d, 0x20             ; no MAP_ANONYMOUS: a read-only view of the file r8 (handle from open)
    jz .mmapf
%endif
    xor ecx, ecx                ; lpAddress = NULL
    mov rdx, rsi                ; dwSize
    mov r8d, 0x3000             ; MEM_COMMIT | MEM_RESERVE
    mov r9d, 4                  ; PAGE_READWRITE
    call VirtualAlloc
    test rax, rax
    jnz .ret
    mov rax, -12                ; ENOMEM
    jmp .ret

; munmap(rdi=addr, rsi=len)
.munmap:
%if SYZYGY
    mov rbx, rdi
    mov rcx, rdi                ; a view of a file (tablebase)?
    call UnmapViewOfFile
    test eax, eax
    jnz .mu0
    mov rdi, rbx
%endif
    mov rcx, rdi
    xor edx, edx                ; dwSize must be 0 with MEM_RELEASE
    mov r8d, 0x8000             ; MEM_RELEASE
    call VirtualFree
    xor eax, eax
    jmp .ret
%if SYZYGY
.mu0:
    mov rdi, rbx
    xor eax, eax
    jmp .ret

; open(rdi=path UTF-8, O_RDONLY) -> handle, or -ENOENT
.open:
    mov rbx, rdi
    mov ecx, 65001              ; CP_UTF8
    xor edx, edx
    mov r8, rdi
    mov r9d, -1                 ; NUL terminated
    mov qword [rsp+32], w_wpath
    mov qword [rsp+40], LINEMAX+32
    call MultiByteToWideChar
    mov rdi, rbx
    test eax, eax
    jz .enoent
    mov rcx, w_wpath
    mov edx, 0x80000000         ; GENERIC_READ
    mov r8d, 1                  ; FILE_SHARE_READ
    xor r9d, r9d
    mov qword [rsp+32], 3       ; OPEN_EXISTING
    mov qword [rsp+40], 0x10000080 ; FILE_FLAG_RANDOM_ACCESS | FILE_ATTRIBUTE_NORMAL
    mov qword [rsp+48], 0
    call CreateFileW
    cmp rax, -1                 ; INVALID_HANDLE_VALUE
    jne .ret
.enoent:
    mov rax, -2                 ; ENOENT
    jmp .ret

; close(rdi=handle)
.close:
    mov rcx, rdi
    call CloseHandle
    xor eax, eax
    jmp .ret

; fstat(rdi=handle, rsi=struct stat): st_size (offset 48) only
.fstat:
    mov rbx, rsi
    mov rcx, rdi
    lea rdx, [w_fsz]
    call GetFileSizeEx
    test eax, eax
    jz .ebadf
    mov rax, [w_fsz]
    mov [rbx+48], rax
    xor eax, eax
    jmp .ret
.ebadf:
    mov rax, -9                 ; EBADF
    jmp .ret

; madvise: the hint (MADV_RANDOM) was given to CreateFileW
.madvise:
    xor eax, eax
    jmp .ret

; mmap(0, len, PROT_READ, flags without MAP_ANONYMOUS, r8=handle, 0): read-only view of the whole file
.mmapf:
    mov rcx, r8
    xor edx, edx
    mov r8d, 2                  ; PAGE_READONLY
    xor r9d, r9d
    mov qword [rsp+32], 0       ; maximum size 0 = the size of the file
    mov qword [rsp+40], 0
    call CreateFileMappingW
    test rax, rax
    jz .enomem
    mov rbx, rax
    mov rcx, rax
    mov edx, 4                  ; FILE_MAP_READ
    xor r8d, r8d
    xor r9d, r9d
    mov qword [rsp+32], 0       ; the whole file
    call MapViewOfFile
    mov r12, rax
    mov rcx, rbx                ; the view keeps the mapping alive
    call CloseHandle
    mov rax, r12
    test rax, rax
    jnz .ret
.enomem:
    mov rax, -12                ; ENOMEM
    jmp .ret
%endif

; clock_gettime(CLOCK_MONOTONIC, rsi=timespec{sec, nsec})
.clock:
    mov rbx, rsi
    lea rcx, [w_tmp]
    call QueryPerformanceCounter
    mov rax, [w_tmp]
    xor edx, edx
    div qword [w_qpf]           ; rax = seconds, rdx = remaining ticks
    mov [rbx], rax
    mov rax, rdx
    mov ecx, 1000000000
    mul rcx
    div qword [w_qpf]           ; remaining ticks * 1e9 / freq: quotient < 1e9, no overflow
    mov [rbx+8], rax
    xor eax, eax
    jmp .ret

.exit:
    mov ecx, edi
    call ExitProcess

; ioctl(0, TCGETS): 0 if stdin is a console, -ENOTTY otherwise
.ioctl:
    mov eax, -25
    cmp dword [w_iscon], 0
    je .ret
    xor eax, eax
    jmp .ret

%if TT_HUGE || BSS_HUGE
; ============================================================================================
; Large pages (TT_HUGE, BSS_HUGE): 2 MB pages for the transposition table and for the static tables.  Speed only, same search tree.
;
; Windows gives large pages only through VirtualAlloc with MEM_LARGE_PAGES and only to an account that holds the right "Lock pages in memory"
; (SeLockMemoryPrivilege); such memory is resident and never paged out.  Without the right, or when no contiguous memory is free, everything
; stays as it is without large pages.  The right is enabled only while memory is allocated.
;
; The transposition table is reached through a pointer (ttbase): lp_tt allocates it.  The static tables (.bss of each unit) are reached with
; 32-bit absolute addresses in the code.  lp_tables allocates a block below 2 GB for them and then does for .bss what the Windows loader does for
; a whole image: it walks the relocation table of the program (build: /fixed:no) and adds the distance to every address that points into the
; .bss of that unit.  A dry run checks every entry before anything is changed.  The old .bss is never touched and takes no memory.
; When: unit 0 as the first act of the program (lp_init), a helper unit when Threads includes it for the first time (lp_threads), before
; its thread exists.  A unit is moved once at most: its histories live there.  A machine with more than one NUMA node: helper units stay where
; they are, because normal pages come from the node of the thread that touches them first.
; NUMA (threads bound, p9_numa.asm): lp_threads places every helper unit up to Threads on a block of its node instead (large pages with the
; right, else normal pages from VirtualAllocExNuma).  No search runs then, the pool threads wait in unit 0 code and hold no address of a unit.
; A unit that searched before the binding was made starts with empty tables there, as after ucinewgame (with the right too: on a machine with
; several nodes an unbound helper never goes to large pages).
;
; Rules for the rest of the source (tests/t_largepage.py checks all three):
;   - an address made from a .bss label lies inside the .bss of the same unit (or is its end, in .data only)
;   - nothing writes to the .bss of a helper unit before Threads includes it: the contents are not copied (NUMA: a unit that has searched
;     may be moved too; it must be valid with all of its .bss zero, as before its first search)
;   - LP_BSSZ (p9_numa.asm) stays the last label of .bss
;
; -DLPTEST (test build, with tests/lpmock.asm): the old .bss must be zero when it is given up and becomes inaccessible, and a second walk must
; find no address that points there: a violation stops the engine.
; ============================================================================================
%define LP_TOP  0x7FF00000          ; the static tables end below this address (32-bit absolute addresses are sign-extended)

section .data
align 8
lp_min:     dq 0                    ; GetLargePageMinimum (0 = the processor or Windows has no large pages)
lp_open:    dq 0                    ; kernelbase: OpenProcessToken, AdjustTokenPrivileges
lp_adj:     dq 0
lp_next:    dq 0                    ; where the search for free addresses goes on
lp_base:    dq 0                    ; address of the program (image base)
lp_text:    dq 0                    ; address and size of .text
lp_textz:   dq 0
lp_dat:     dq 0                    ; address and size of .data (with .bss)
lp_datz:    dq 0
lp_rel:     dq 0                    ; relocation table: first byte, end
lp_relz:    dq 0
lp_ok:      dd 0                    ; 1 = the right is there
lp_nodes:   dd 0                    ; highest NUMA node number
lp_err:     dd 0                    ; Windows error codes, 0 = none: the right,
lp_tte:     dd 0                    ;   the transposition table in use,
lp_bse:     dd 0                    ;   the static tables of a unit that stays on normal pages
lp_ttl:     dd 0                    ; 1 = the transposition table lies on large pages
align 8                             ; unit masks: bit k = unit k
lp_done:    dq 0                    ; bit k = the static tables of unit k lie on large pages
lp_tried:   dq 0                    ; bit k = the static tables of unit k stay where they are now
%if NUMA && SMP
lp_byn:     dd 0                    ; 1 = lp_tables places each unit on its NUMA node (lp_threads, threads bound)
align 8
lp_onnode:  dq 0                    ; bit k = the static tables of unit k were placed on its node,
lp_smallm:  dq 0                    ;   of them on normal pages (no right, or no large page to be had)
lp_small:   dd 0                    ;   lp_get: the block just made is of normal pages
%ifdef LPTEST
align 8
lp_ran:     dq 0                    ; bit k = unit k has searched: its tables need not be zero when they are given up
%endif
%endif
lp_lo:      times NUNITS dd 0       ; first address and size of .bss of each unit, as linked
lp_sz:      times NUNITS dd 0
lp_dl:      times NUNITS dd 0       ; distance to the new place
lp_bss:                             ; the source of lp_lo / lp_sz, read once: the relocation changes these addresses too
%assign lp_i 0
%rep NUNITS
%if lp_i != 0
    extern bssa_ %+ lp_i, bssz_ %+ lp_i
%endif
    dq bssa_ %+ lp_i, bssz_ %+ lp_i
%assign lp_i lp_i+1
%endrep
s_kbase:    db "kernelbase.dll",0
s_opt:      db "OpenProcessToken",0
s_atp:      db "AdjustTokenPrivileges",0
s_lp1:      db 'info string large pages: right "Lock pages in memory" '
s_lp1_l     equ $-s_lp1
s_lph:      db ", Hash "
s_lph_l     equ $-s_lph
s_lpm:      db " MB "
s_lpt:      db ", static tables of units: "
s_lpt_l     equ $-s_lpt
s_lpe:      db " (error "
s_lpe_l     equ $-s_lpe
s_lpyes:    db "yes"
s_lpno:     db "no"
section .text

; lp_gle -> eax = GetLastError, 1 if that is 0.  Entered with rsp = 8 (mod 16) as every Win64 function.
lp_gle:
    sub rsp, 40
    call GetLastError
    cmp eax, 1
    adc eax, 0
    add rsp, 40
    ret

; lp_alloc(rcx = address or 0, rdx = bytes, a multiple of lp_min) -> rax = zeroed memory on large pages or 0, edx = 0 or the error (1300: the
; account does not hold the right; 1450: no contiguous memory).  rdx = 0: only asks whether the right is there.  Main thread only, Win64 ABI.
; The right is enabled around the one VirtualAlloc and then put back as it was.
; Frame: [0] shadow, [32] / [40] 5th / 6th argument, [48] token, [56] TOKEN_PRIVILEGES (count, LUID, attributes), [72] the state before, [88] its size.
lp_alloc:
    push rbx
    push rsi
    push rdi
    push r12
    push r13
    sub rsp, 112
    mov rsi, rcx
    mov rdi, rdx
    xor r12d, r12d                  ; r12 = memory
    xor ebx, ebx                    ; ebx = error
    call GetCurrentProcess
    mov rcx, rax
    mov edx, 0x28                   ; TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY
    lea r8, [rsp+48]
    call [lp_open]
    test eax, eax
    jnz .on
    call lp_gle
    mov ebx, eax
    jmp .r
.on:mov dword [rsp+56], 1
    mov qword [rsp+60], 4           ; the LUID of SeLockMemoryPrivilege (SE_LOCK_MEMORY_PRIVILEGE), the same in every Windows
    mov dword [rsp+68], 2           ; SE_PRIVILEGE_ENABLED
    mov rcx, [rsp+48]
    xor edx, edx                    ; DisableAllPrivileges = FALSE
    lea r8, [rsp+56]
    mov r9d, 16
    lea rax, [rsp+72]
    mov [rsp+32], rax
    lea rax, [rsp+88]
    mov [rsp+40], rax
    call [lp_adj]
    test eax, eax
    jz .e
    call GetLastError               ; success with ERROR_NOT_ALL_ASSIGNED: nothing was enabled
    mov ebx, eax
    test eax, eax
    jnz .c
    test rdi, rdi
    jz .b
    mov rcx, rsi
    mov rdx, rdi
    mov r8d, 0x20003000             ; MEM_LARGE_PAGES | MEM_COMMIT | MEM_RESERVE
    mov r9d, 4                      ; PAGE_READWRITE
%if NUMA && SMP
    mov eax, [numa_vnode]           ; NUMA (numa_tt_alloc, p9_numa.asm): on this node
    test eax, eax
    js .any
    mov [rsp+40], rax
    mov qword [rsp+32], 4           ; PAGE_READWRITE
    call GetCurrentProcess
    mov rcx, rax
    mov rdx, rsi
    mov r8, rdi
    mov r9d, 0x20003000
    call [numa_fn+0*8]              ; VirtualAllocExNuma
    jmp .done
.any:
%endif
    call VirtualAlloc
.done:
    mov r12, rax
    test rax, rax
    jnz .b
    call lp_gle
    mov ebx, eax
.b: mov rcx, [rsp+48]               ; back (a count of 0: it was enabled already, nothing changes)
    xor edx, edx
    lea r8, [rsp+72]
    xor r9d, r9d
    mov [rsp+32], r9
    mov [rsp+40], r9
    call [lp_adj]
    jmp .c
.e: call lp_gle
    mov ebx, eax
.c: mov rcx, [rsp+48]
    call CloseHandle
.r: mov rax, r12
    mov edx, ebx
    add rsp, 112
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbx
    ret

; lp_init: is there a right to large pages?  Then the static tables of unit 0 go to them.  Called before anything has written to .bss.
; Win64 ABI.
lp_init:
    push rbx
    push rsi
    push rdi
    sub rsp, 32
    or qword [lp_tried], 1
    xor ecx, ecx
.b: mov eax, ecx
    add eax, eax
    mov edx, [lp_bss+rax*8]
    mov [lp_lo+rcx*4], edx
    mov eax, [lp_bss+rax*8+8]
    sub eax, edx
    mov [lp_sz+rcx*4], eax
    inc ecx
    cmp ecx, NUNITS
    jb .b
    mov dword [lp_err], 50          ; ERROR_NOT_SUPPORTED
    call GetLargePageMinimum
    test rax, rax
    jz .r
    lea rcx, [rax-1]
    test rax, rcx
    jnz .r                          ; not a power of two: not a size this code can align to
    mov [lp_min], rax
    mov rcx, s_kbase                ; part of every process.  Nothing is loaded here (advapi32.dll has these functions, too): the loader of
    call GetModuleHandleA           ; Windows 10 and later starts worker threads for a DLL, which stay for 30 seconds
    test rax, rax
    jz .e
    mov rbx, rax
    mov rcx, rax
    mov rdx, s_opt
    call GetProcAddress
    mov [lp_open], rax
    test rax, rax
    jz .e
    mov rcx, rbx
    mov rdx, s_atp
    call GetProcAddress
    mov [lp_adj], rax
    test rax, rax
    jz .e
    xor ecx, ecx
    xor edx, edx
    call lp_alloc
    mov [lp_err], edx
    test edx, edx
    jnz .r
    mov dword [lp_ok], 1
%if BSS_HUGE
    mov rcx, lp_nodes
    call GetNumaHighestNodeNumber
    call lp_image
    mov dword [lp_bse], 193         ; ERROR_BAD_EXE_FORMAT
    test eax, eax
    jz .r
    mov dword [lp_bse], 0
    and qword [lp_tried], -2
    xor ecx, ecx
    mov edx, 1
    call lp_tables
%endif
    jmp .r
.e: call lp_gle
    mov [lp_err], eax
.r: add rsp, 32
    pop rdi
    pop rsi
    pop rbx
    ret

%if BSS_HUGE
; lp_image: .text, .data and the relocation table from the headers of the program -> eax = 1 found, 0 something is missing (lp_rel stays 0)
lp_image:
    push rbx
    push rsi
    push rdi
    sub rsp, 32
    xor ecx, ecx
    call GetModuleHandleA
    mov rbx, rax
    mov [lp_base], rax
    test rax, rax
    jz .no
    mov esi, [rbx+0x3C]
    add rsi, rbx                    ; PE header
    cmp dword [rsi], 0x4550
    jne .no
    cmp word [rsi+24], 0x20B        ; PE32+
    jne .no
    test byte [rsi+22], 1           ; IMAGE_FILE_RELOCS_STRIPPED
    jnz .no
    mov eax, [rsi+24+56]            ; SizeOfImage: free addresses are looked for behind the image
    add rax, rbx
    mov [lp_next], rax
    movzx ecx, word [rsi+6]         ; number of sections
    movzx edx, word [rsi+20]
    lea rdx, [rsi+rdx+24]           ; section table
.s: test ecx, ecx
    jz .d
    mov eax, [rdx+12]
    add rax, rbx                    ; address
    mov edi, [rdx+8]                ; VirtualSize
    mov r8, [rdx]                   ; name
    mov r9, '.text'
    cmp r8, r9
    jne .s1
    mov [lp_text], rax
    mov [lp_textz], rdi
.s1:mov r9, '.data'
    cmp r8, r9
    jne .s2
    mov [lp_dat], rax
    mov [lp_datz], rdi
.s2:add rdx, 40
    dec ecx
    jmp .s
.d: cmp qword [lp_text], 0
    je .no
    cmp qword [lp_dat], 0
    je .no
    mov eax, [rsi+24+112+5*8]       ; data directory 5: base relocation table
    mov edx, [rsi+24+112+5*8+4]
    test eax, eax
    jz .no
    test edx, edx
    jz .no
    add rax, rbx
    add rdx, rax
    mov [lp_rel], rax
    mov [lp_relz], rdx
    mov eax, 1
    jmp .r
.no:xor eax, eax
.r: add rsp, 32
    pop rdi
    pop rsi
    pop rbx
    ret

; lp_place(ecx = unit) -> rax = a block for its .bss below LP_TOP, or 0 and edx = the error
lp_place:
    push rbx
    push rsi
    push rdi
    sub rsp, 96                     ; [rsp+32]: MEMORY_BASIC_INFORMATION, [rsp+80]: the alignment of the block
    mov edi, [lp_sz+rcx*4]
    mov rax, [lp_min]
%if NUMA && SMP
    cmp dword [lp_byn], 0
    je .al
    cmp rax, 0x200000               ; by node: normal pages are possible, GetLargePageMinimum may be 0
    jae .al
    mov eax, 0x200000
.al:
%endif
%if NUMA && SMP
    mov [rsp+80], rax
%endif
    dec rax
    add rdi, rax
    not rax
    and rdi, rax                    ; rdi = bytes
    mov rbx, [lp_next]
.a:
%if NUMA && SMP
    mov rax, [rsp+80]               ; rbx = next address, a multiple of the large page size
%else
    mov rax, [lp_min]               ; rbx = next address, a multiple of the large page size
%endif
    dec rax
    add rbx, rax
    not rax
    and rbx, rax
    lea rax, [rbx+rdi]
    mov edx, 487                    ; ERROR_INVALID_ADDRESS: no free place
    cmp rax, LP_TOP
    ja .no
    mov rcx, rbx
    lea rdx, [rsp+32]
    mov r8d, 48
    call VirtualQuery
    mov edx, 487
    test rax, rax
    jz .no
    mov rsi, [rsp+32]
    add rsi, [rsp+32+24]            ; rsi = end of the region
    cmp dword [rsp+32+32], 0x10000  ; MEM_FREE
    jne .n
    lea rax, [rbx+rdi]
    cmp rax, rsi
    ja .n
    mov rcx, rbx
    mov rdx, rdi
%if NUMA && SMP
    call lp_get
%else
    call lp_alloc
%endif
    test rax, rax
    jnz .y
    cmp edx, 487                    ; taken in the meantime, or not for us: the next place
    jne .no
    lea rsi, [rbx+1]
.n: mov rbx, rsi
    jmp .a
.y: lea rcx, [rax+rdi]
    mov [lp_next], rcx
    jmp .r
.no:xor eax, eax
.r: add rsp, 96
    pop rdi
    pop rsi
    pop rbx
    ret

%if NUMA && SMP
; lp_get(rcx = address, rdx = bytes) -> rax = zeroed memory or 0, edx = 0 or the error.  numa_vnode < 0: lp_alloc.  Else on that node:
; large pages with the right, else (and when there are none to be had) normal pages: the node matters more than the page size.  Win64 ABI.
lp_get:
    cmp dword [numa_vnode], 0
    jl lp_alloc
    push rsi
    push rdi
    sub rsp, 56                     ; shadow space, the 5th and 6th argument
    mov rsi, rcx
    mov rdi, rdx
    mov dword [lp_small], 0
    cmp dword [lp_ok], 0
    je .n
    call lp_alloc
    test rax, rax
    jnz .r
    cmp edx, 487                    ; the address is taken: the caller looks for another one
    je .r
.n: mov dword [lp_small], 1
    call GetCurrentProcess
    mov rcx, rax
    mov rdx, rsi
    mov r8, rdi
    mov r9d, 0x3000                 ; MEM_COMMIT | MEM_RESERVE
    mov qword [rsp+32], 4           ; PAGE_READWRITE
    mov eax, [numa_vnode]
    mov [rsp+40], rax               ; preferred node: every page comes from it, whichever thread touches it first
    call [numa_fn+0*8]              ; VirtualAllocExNuma
    xor edx, edx
    test rax, rax
    jnz .r
    call lp_gle
    mov edx, eax
    xor eax, eax
.r: add rsp, 56
    pop rdi
    pop rsi
    ret
%endif

; lp_walk(rcx = mask of units, edx = 0 dry run / 1 change) -> eax = number of addresses that point into the .bss of these units, -1 = the table has
; an entry this code does not know, or an address of these units lies outside .text and .data.  No calls; keeps rbx, rbp, rsi, rdi, r12 .. r15.
lp_walk:
    push rbx
    push rbp
    push rsi
    push rdi
    push r12
    push r13
    push r14
    push r15
    mov r14, rcx                    ; mask
    mov r15d, edx
    xor ebp, ebp                    ; count
    mov rsi, [lp_rel]
    mov rdi, [lp_relz]
    mov r13, [lp_base]
.b: lea rax, [rsi+8]
    cmp rax, rdi
    ja .end                         ; fewer than 8 bytes left: the end
    mov r12d, [rsi]                 ; address of the page
    add r12, r13
    mov ebx, [rsi+4]                ; bytes of the block
    test ebx, ebx
    jz .end
    cmp ebx, 8
    jb .bad
    add rbx, rsi
    cmp rbx, rdi
    ja .bad
    add rsi, 8
.e: cmp rsi, rbx
    jae .b
    movzx eax, word [rsi]
    add rsi, 2
    mov edx, eax
    and edx, 0xFFF
    add rdx, r12                    ; rdx = where the address is stored
    shr eax, 12
    jz .e                           ; 0 = padding
    cmp eax, 3                      ; IMAGE_REL_BASED_HIGHLOW: 32 bits
    je .w32
    cmp eax, 10                     ; IMAGE_REL_BASED_DIR64
    jne .bad
    mov r8, [rdx]
    jmp .t
.w32:
    mov r8d, [rdx]
.t: mov r10, r14                    ; r8 = the address; which unit does it belong to?
.u: bsf r9, r10
    jz .e                           ; none of these
    lea r11, [r10-1]
    and r10, r11
    mov r11d, [lp_lo+r9*4]
    mov rcx, r8
    sub rcx, r11
    mov r11d, [lp_sz+r9*4]
    cmp rcx, r11
    jae .u
    inc ebp
    test r15d, r15d
    jnz .do
    mov r8d, 4                      ; dry run: do its 4 or 8 bytes lie inside .text or .data?
    cmp eax, 3
    je .w
    mov r8d, 8
.w: mov rcx, rdx
    sub rcx, [lp_text]
    jb .d
    add rcx, r8
    cmp rcx, [lp_textz]
    jbe .e
.d: mov rcx, rdx
    sub rcx, [lp_dat]
    jb .bad
    add rcx, r8
    cmp rcx, [lp_datz]
    jbe .e
.bad:
    mov ebp, -1
.end:
    mov eax, ebp
    pop r15
    pop r14
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbp
    pop rbx
    ret
.do:mov ecx, [lp_dl+r9*4]           ; the distance is positive and the sum stays below 2 GB
    add [rdx], ecx                  ; (a 64-bit entry: its upper half is 0 and stays 0)
    jmp .e

; lp_tables(ecx = first unit, edx = end): the .bss of these units to large pages, those already tried left out
lp_tables:
    push rbx
    push rsi
    push rdi
    push r12
    push r13
    sub rsp, 48                     ; [rsp+32]: old protection of .text
    mov ebx, ecx
    mov esi, edx
    xor r12d, r12d                  ; units with a new place
    xor r13d, r13d                  ; 1 = no more memory: do not ask again for the other units
    cmp qword [lp_rel], 0
    je .r
.p: cmp ebx, esi
    jae .m
    bts qword [lp_tried], rbx
    jc .pn
    test r13d, r13d
    jnz .pn
%if NUMA && SMP
    mov dword [numa_vnode], -1
    cmp dword [lp_byn], 0
    je .nv
    movzx eax, byte [numa_unit+rbx]
    mov eax, [numa_os+rax*4]
    mov [numa_vnode], eax
.nv:
%endif
    mov ecx, ebx
    call lp_place
    test rax, rax
    jz .pf
%ifdef LPTEST
    ; test build: the old tables, whose contents are not copied, must be zero (not those of a unit that searched: a binding made
    ; later moves them away and it starts with empty ones)
    mov r8, rax
%if NUMA && SMP
    bt qword [lp_ran], rbx
    jc .z
%endif
    mov edi, [lp_lo+rbx*4]
    mov ecx, [lp_sz+rbx*4]
    xor eax, eax
    repe scasb
    je .z
    ud2
.z: mov rax, r8
%endif
    sub eax, [lp_lo+rbx*4]
    mov [lp_dl+rbx*4], eax
    bts r12, rbx
%if NUMA && SMP
    cmp dword [lp_byn], 0
    je .pn
    bts qword [lp_onnode], rbx
    cmp dword [lp_small], 0
    je .pn
    bts qword [lp_smallm], rbx
%endif
    jmp .pn
.pf:mov r13d, 1
    mov [lp_bse], edx
.pn:inc ebx
    jmp .p
.m:
%if NUMA && SMP
    mov dword [numa_vnode], -1
%endif
    test r12, r12
    jz .r
    mov rcx, r12
    xor edx, edx
    call lp_walk
    test eax, eax
    jg .prot
    mov dword [lp_bse], 193         ; the relocation table is not as expected
    jmp .undo
.prot:
    mov rcx, [lp_text]
    mov rdx, [lp_textz]
    mov r8d, 0x40                   ; PAGE_EXECUTE_READWRITE: this code runs from these pages
    lea r9, [rsp+32]
    call VirtualProtect
    test eax, eax
    jnz .go
    call lp_gle
    mov [lp_bse], eax
    jmp .undo
.go:mov rcx, r12
    mov edx, 1
    call lp_walk
%if NUMA && SMP
    mov rax, [lp_smallm]            ; lp_done counts large pages only
    not rax
    and rax, r12
    or [lp_done], rax
%else
    or [lp_done], r12
%endif
    mov rcx, [lp_text]
    mov rdx, [lp_textz]
    mov r8d, [rsp+32]
    lea r9, [rsp+36]
    call VirtualProtect
    call GetCurrentProcess
    mov rcx, rax
    mov rdx, [lp_text]
    mov r8, [lp_textz]
    call FlushInstructionCache
%ifdef LPTEST
    mov rcx, r12                    ; test build: no entry of the relocation table points to the old place any more
    xor edx, edx
    call lp_walk
    test eax, eax
    jz .na
    ud2
.na:bsf rbx, r12                    ; the old place becomes inaccessible (its whole pages), so an address that was missed stops the engine
    jz .r
    btr r12, rbx
    mov ecx, [lp_lo+rbx*4]
    mov edx, ecx
    add edx, [lp_sz+rbx*4]
    and edx, -4096
    add ecx, 4095
    and ecx, -4096
    sub edx, ecx
    mov r8d, 1                      ; PAGE_NOACCESS
    lea r9, [rsp+36]
    call VirtualProtect
    jmp .na
%endif
    jmp .r
.undo:                              ; nothing was changed: give the blocks back
    bsf rbx, r12
    jz .r
    btr r12, rbx
%if NUMA && SMP
    btr qword [lp_onnode], rbx
    btr qword [lp_smallm], rbx
%endif
    mov ecx, [lp_lo+rbx*4]
    add ecx, [lp_dl+rbx*4]
    xor edx, edx
    mov r8d, 0x8000                 ; MEM_RELEASE
    call VirtualFree
    jmp .undo
.r: add rsp, 48
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbx
    ret
%endif

; lp_threads: after setoption Threads (nthreads is set, no search runs).  Called by the engine: any alignment; keeps rbx, rbp, rsi, rdi, r12 .. r15.
lp_threads:
%if BSS_HUGE && NUNITS > 1 && SMP    ; (UNITTEST and NOSMP builds have no Threads)
%if NUMA
    push rbp
    mov rbp, rsp
    sub rsp, 32
    and rsp, -16
    cmp dword [numa_on], 0
    je .sys
    cmp qword [lp_rel], 0           ; bound: each unit to its node, with or without the right (without it lp_init has not read
    jne .byn                        ; the relocation table)
    call lp_image
    test eax, eax
    jz .r
.byn:
    mov dword [lp_byn], 1
    jmp .go
.sys:
%endif
    cmp dword [lp_ok], 0
    je .r
    cmp dword [lp_nodes], 0
    jne .r
%if NUMA == 0
    push rbp
    mov rbp, rsp
    sub rsp, 32
    and rsp, -16
%endif
.go:mov ecx, 1
    mov edx, [nthreads]
    cmp edx, NUNITS
    jbe .n
    mov edx, NUNITS
.n: call lp_tables
%if NUMA
    mov dword [lp_byn], 0
.r:
%endif
    mov rsp, rbp
    pop rbp
%if NUMA == 0
.r:
%endif
%endif
    ret

; lp_tt(ebx = MB) -> rax = zeroed memory on large pages for the transposition table, or 0.  Called by the engine: any alignment; clobbers
; rcx, rdx, r8 .. r11.
lp_tt:
    xor eax, eax
    mov [lp_ttl], eax
    mov [lp_tte], eax
    cmp dword [lp_ok], 0
    je .r
    mov edx, ebx
    shl rdx, 20
    mov rcx, [lp_min]
    dec rcx
    test rdx, rcx
    jnz .r                          ; less than a large page
    push rbp
    mov rbp, rsp
    sub rsp, 32
    and rsp, -16
    xor ecx, ecx
    call lp_alloc
    mov rsp, rbp
    pop rbp
    mov [lp_tte], edx
    test rax, rax
    setnz byte [lp_ttl]
.r: ret

; lp_say: after "uci" and setoption Hash / Threads, only for an account with the right.   lp_info: console command "lpinfo", always.
lp_say:
    cmp dword [lp_ok], 0
    jne lp_info
    ret

lp_info:
    OBS s_lp1, s_lp1_l
    mov eax, [lp_ok]
    mov ecx, [lp_err]
    call .ye
    OBS s_lph, s_lph_l
    mov eax, [ttmb]
    call ob_num
    OBS s_lpm, 4
    mov eax, [lp_ttl]
    mov ecx, [lp_tte]
    call .ye
    OBS s_lpt, s_lpt_l
    mov rcx, [lp_done]              ; the number of its bits, on every processor
    xor eax, eax
.c: shr rcx, 1
    adc eax, 0
    test rcx, rcx
    jnz .c
    call ob_num
    mov ecx, [lp_bse]
    call .er
    mov al, 10
    call ob_ch
    jmp ob_flush
.ye:push rcx                        ; yes / no by eax, then the error in ecx
    test eax, eax
    jz .no
    OBS s_lpyes, 3
    jmp .e1
.no:OBS s_lpno, 2
.e1:pop rcx
.er:test ecx, ecx
    jz .r                           ; no error: nothing
    push rcx
    OBS s_lpe, s_lpe_l
    pop rax
    call ob_num
    mov al, ')'
    jmp ob_ch
.r: ret
%endif
%endif
%endif                          ; UNIT == 0
