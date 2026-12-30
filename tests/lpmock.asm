; ============================================================================================
; lpmock.dll: stand-in for the calls of the large page code (lp_* in src/p6_win.asm), for tests/t_largepage.py.  A test build of the engine
; (testbuild/zeval_lpmock.exe, tools/build_lpmock.sh) imports these names from here instead of kernel32.  No real privilege and no large page
; is needed, so every branch runs on any Windows machine and under Wine.
;
; Environment variable ZLP selects what happens (default o):
;   o  everything succeeds          e  the same, the privilege was already enabled (empty previous state)
;   z  no large pages on this CPU   g  large pages of 1 GB                     4  large pages of 4 MB
;   l  advapi32 cannot be loaded    p  its first function is missing           q  its last function is missing
;   t  OpenProcessToken fails       k  LookupPrivilegeValueA fails             a  AdjustTokenPrivileges fails
;   n  the account does not hold the privilege (success + ERROR_NOT_ALL_ASSIGNED)
;   f  no contiguous memory         h  large pages up to 64 MB only            x  nothing above 64 MB, large or not
; The static tables (blocks at a fixed address):
;   s  no contiguous memory         y  none after the second block             i  each address is refused once with ERROR_INVALID_ADDRESS
;   v  VirtualProtect refuses       m  no module handle                        r  a relocation entry of an unknown type
;   u  two NUMA nodes
;
; Every function checks that it was entered with an aligned stack, overwrites the caller's 32 bytes of shadow space, and returns with every
; volatile register of the Win64 ABI destroyed, so a caller that relies on more than the ABI gives fails.  Events go to stderr, one line
; "LP <event> <value, hex>"; "LP BAD <what>" is a wrong argument or order.
; ============================================================================================
default rel

extern __imp_GetEnvironmentVariableA, __imp_GetStdHandle, __imp_WriteFile
extern __imp_VirtualAlloc, __imp_VirtualFree, __imp_CloseHandle, __imp_VirtualProtect, __imp_GetModuleHandleA
global m_GetLargePageMinimum, m_GetCurrentProcess, m_GetLastError, m_LoadLibraryExA, m_GetProcAddress
global m_VirtualAlloc, m_VirtualFree, m_CloseHandle, m_VirtualProtect, m_GetModuleHandleA, m_GetNumaHighestNodeNumber

%define H_ADVAPI 0x7A000001
%define H_TOKEN  0x7B000001
%define LUID_LO  0x00C0FFEE
%define MB64     0x4000000

section .bss
alignb 16
scen:       resb 16
ready:      resd 1
lasterr:    resd 1
enabled:    resd 1          ; 1 between the call that enables the privilege and the call that restores it
tokens:     resd 1          ; token handles that are open
lpbase:     resq 64         ; large-page allocations not freed yet
refused:    resq 1          ; scenario i: the last address refused
blocks:     resd 1          ; blocks at a fixed address handed out
oldprot:    resd 1
line:       resb 128

section .data
s_var:      db "ZLP",0
s_advapi:   db "advapi32.dll",0
s_optok:    db "OpenProcessToken",0
s_lookup:   db "LookupPrivilegeValueA",0
s_adjust:   db "AdjustTokenPrivileges",0
s_lockpriv: db "SeLockMemoryPrivilege",0
t_loadlib:  db "LOADLIB",0
t_open:     db "OPEN",0
t_lookup:   db "LOOKUP",0
t_enable:   db "ENABLE",0
t_restore:  db "RESTORE",0
t_large:    db "LARGE",0
t_largefail: db "LARGEFAIL",0
t_plain:    db "PLAIN",0
t_tables:   db "TABLES",0
t_rwx:      db "RWX",0
t_rx:       db "RX",0
t_freel:    db "FREELARGE",0
t_close:    db "CLOSE",0
t_bad:      db "BAD",0
b_align:    equ 1           ; values of "LP BAD"
b_loadlib:  equ 2
b_gpa:      equ 3
b_open:     equ 4
b_lookup:   equ 5
b_enable:   equ 6
b_restore:  equ 7
b_large:    equ 8
b_nopriv:   equ 9
b_free:     equ 10
b_close:    equ 11
b_df:       equ 12
b_protect:  equ 13

; --------------------------------------------------------------------------------------------
; MOCK name: prologue of an exported (or handed out) function.  Afterwards rsi, rdi, r12, r13 = the four register arguments,
; [rbp+48] / [rbp+56] = arguments 5 and 6, rsp is 16-byte aligned with shadow space.  Leave with "jmp leave_mock", rax = result.
%macro MOCK 1
%1:
    push rbp
    mov rbp, rsp
    push rbx
    push rsi
    push rdi
    push r12
    push r13
    push r14
    sub rsp, 64
    mov rsi, rcx
    mov rdi, rdx
    mov r12, r8
    mov r13, r9
    call enter_mock
%endmacro

%macro BAD 1
    mov edx, %1
    call bad
%endmacro

section .text
; leaf-like helpers below are called with rsp aligned at the call instruction
enter_mock:                     ; rbp = frame of the mock
    push rbx
    sub rsp, 32
    test ebp, 15                ; entry rsp = 8 (mod 16) <=> rbp aligned
    jz .al
    BAD b_align
.al:
    pushfq
    pop rax
    bt eax, 10                  ; direction flag
    jnc .df
    BAD b_df
.df:
    mov rax, 0xBADC0FFEE0DDF00D ; the shadow space belongs to the callee
    mov [rbp+16], rax
    mov [rbp+24], rax
    mov [rbp+32], rax
    mov [rbp+40], rax
    cmp dword [ready], 0
    jne .r
    mov byte [scen], 'o'
    lea rcx, [s_var]
    lea rdx, [scen]
    mov r8d, 16
    call [__imp_GetEnvironmentVariableA]
    mov dword [ready], 1
.r: add rsp, 32
    pop rbx
    ret

leave_mock:                     ; rax = result
    mov rcx, 0xDEADBEEFDEADBEEF
    mov rdx, rcx
    mov r8, rcx
    mov r9, rcx
    mov r10, rcx
    mov r11, rcx
    pcmpeqd xmm0, xmm0
    pcmpeqd xmm1, xmm1
    pcmpeqd xmm2, xmm2
    pcmpeqd xmm3, xmm3
    pcmpeqd xmm4, xmm4
    pcmpeqd xmm5, xmm5
    add rsp, 64
    pop r14
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbx
    pop rbp
    ret

bad:                            ; edx = what
    lea rcx, [t_bad]
    ; fall through
; log(rcx = event name, rdx = value): "LP <name> <16 hex digits>\n" to stderr.  Keeps rbx, rsi, rdi, r12 - r14.
log:
    push rbp
    mov rbp, rsp
    push rsi
    push rdi
    sub rsp, 48                 ; aligned
    mov r8, rcx
    mov r9, rdx
    lea rdi, [line]
    mov eax, 'LP '
    stosd
    dec rdi
.n: mov al, [r8]
    test al, al
    jz .v
    stosb
    inc r8
    jmp .n
.v: mov al, ' '
    stosb
    mov ecx, 16
.h: rol r9, 4
    mov eax, r9d
    and eax, 15
    cmp al, 10
    jb .d
    add al, 'a'-10-'0'
.d: add al, '0'
    stosb
    dec ecx
    jnz .h
    mov al, 10
    stosb
    mov rsi, rdi
    mov ecx, -12                ; STD_ERROR_HANDLE
    call [__imp_GetStdHandle]
    mov rcx, rax
    lea rdx, [line]
    mov r8, rsi
    sub r8, rdx
    lea r9, [rsp+40]
    mov qword [rsp+32], 0
    call [__imp_WriteFile]
    add rsp, 48
    pop rdi
    pop rsi
    pop rbp
    ret

; streq(rsi, rdi) -> ZF = 1 if the NUL terminated strings are equal
streq:
    xor ecx, ecx
.l: mov al, [rsi+rcx]
    cmp al, [rdi+rcx]
    jne .r
    inc ecx
    test al, al
    jnz .l
.r: ret

; lpmin -> rax = large page size of the scenario
lpmin:
    mov eax, 0x200000
    cmp byte [scen], 'z'
    jne .g
    xor eax, eax
.g: cmp byte [scen], 'g'
    jne .f
    mov eax, 0x40000000
.f: cmp byte [scen], '4'
    jne .r
    mov eax, 0x400000
.r: ret

; ---------------------------------------------------------------- kernel32 names
MOCK m_GetLargePageMinimum
    call lpmin
    jmp leave_mock

MOCK m_GetCurrentProcess
    mov rax, -1
    jmp leave_mock

MOCK m_GetLastError
    mov eax, [lasterr]
    jmp leave_mock

MOCK m_LoadLibraryExA           ; (name, reserved, flags)
    test rdi, rdi
    jnz .b
    cmp r12d, 0x800
    jne .b
    mov r14, rsi
    lea rdi, [s_advapi]
    call streq
    jz .a
.b: BAD b_loadlib
.a: lea rcx, [t_loadlib]
    xor edx, edx
    call log
    xor eax, eax
    cmp byte [scen], 'l'
    je leave_mock
    mov eax, H_ADVAPI
    jmp leave_mock

MOCK m_GetProcAddress           ; (module, name)
    cmp rsi, H_ADVAPI
    je .h
    BAD b_gpa
.h: mov rsi, rdi
    lea rdi, [s_optok]
    call streq
    jnz .n1
    xor eax, eax
    cmp byte [scen], 'p'
    je leave_mock
    lea rax, [m_OpenProcessToken]
    jmp leave_mock
.n1:lea rdi, [s_lookup]
    call streq
    jnz .n2
    lea rax, [m_LookupPrivilegeValueA]
    jmp leave_mock
.n2:lea rdi, [s_adjust]
    call streq
    jnz .n3
    xor eax, eax
    cmp byte [scen], 'q'
    je leave_mock
    lea rax, [m_AdjustTokenPrivileges]
    jmp leave_mock
.n3:BAD b_gpa
    xor eax, eax
    jmp leave_mock

MOCK m_VirtualAlloc             ; (address, size, type, protection)
    test r12d, 0x20000000       ; MEM_LARGE_PAGES
    jnz .large
    cmp byte [scen], 'x'
    jne .p
    cmp rdi, MB64
    ja .none
.p: cmp rdi, 0x100000
    jb .pass
    lea rcx, [t_plain]
    mov rdx, rdi
    call log
.pass:
    mov rcx, rsi
    mov rdx, rdi
    mov r8, r12
    mov r9, r13
    call [__imp_VirtualAlloc]
    jmp leave_mock
.large:
    cmp r12d, 0x20003000
    jne .b
    cmp r13d, 4
    jne .b
    call lpmin
    mov rcx, rax
    cmp rdi, rcx
    jb .b
    dec rcx
    test rdi, rcx
    jz .s
.b: BAD b_large
.s: test rsi, rcx                ; an address is a multiple of the large page, too
    jnz .b
    cmp dword [enabled], 1
    je .e
    BAD b_nopriv
.e: cmp byte [scen], 'f'
    je .fail
    test rsi, rsi
    jz .hash
    lea rax, [rsi+rdi]
    mov ecx, 0x7FF00000             ; 32-bit absolute addresses are sign-extended
    cmp rax, rcx
    ja .b
    cmp byte [scen], 's'
    je .fail
    cmp byte [scen], 'y'
    jne .i
    cmp dword [blocks], 2
    jae .fail
.i: cmp byte [scen], 'i'
    jne .ok
    cmp [refused], rsi
    je .ok                          ; (asked again for the same address: an endless loop otherwise)
    cmp qword [refused], 0
    mov [refused], rsi
    je .inv
    mov qword [refused], 0
    jmp .ok
.inv:
    mov dword [lasterr], 487
    xor eax, eax
    jmp leave_mock
.hash:
    cmp byte [scen], 'h'
    je .lim
    cmp byte [scen], 'x'
    jne .ok
.lim:
    cmp rdi, MB64
    ja .fail
.ok:mov rcx, rsi
    mov rdx, rdi
    mov r8d, 0x3000
    mov r9d, 4
    call [__imp_VirtualAlloc]
    mov r14, rax
    test rax, rax
    jz .fail
    xor ecx, ecx
    lea rdx, [lpbase]
.sl:cmp qword [rdx+rcx*8], 0
    je .st
    inc ecx
    cmp ecx, 64
    jb .sl
    BAD b_large
    jmp .r
.st:mov [rdx+rcx*8], r14
.r: lea rcx, [t_large]
    test rsi, rsi
    jz .lg
    inc dword [blocks]
    lea rcx, [t_tables]
.lg:    mov rdx, rdi
    call log
    mov rax, r14
    jmp leave_mock
.fail:
    lea rcx, [t_largefail]
    mov rdx, rdi
    call log
    mov dword [lasterr], 1450   ; ERROR_NO_SYSTEM_RESOURCES
.none:
    xor eax, eax
    jmp leave_mock

MOCK m_VirtualFree              ; (address, size, type)
    test rdi, rdi
    jnz .b
    cmp r12d, 0x8000
    je .a
.b: BAD b_free
.a: xor ecx, ecx
    lea rdx, [lpbase]
.sl:cmp [rdx+rcx*8], rsi
    je .lp
    inc ecx
    cmp ecx, 64
    jb .sl
    jmp .go
.lp:mov qword [rdx+rcx*8], 0
    lea rcx, [t_freel]
    mov rdx, rsi
    call log
.go:mov rcx, rsi
    mov rdx, rdi
    mov r8, r12
    call [__imp_VirtualFree]
    test eax, eax
    jnz leave_mock
    BAD b_free
    xor eax, eax
    jmp leave_mock

MOCK m_VirtualProtect           ; (address, size, protection, pold)
    cmp r12d, 0x40                  ; PAGE_EXECUTE_READWRITE
    jne .n
    lea rcx, [t_rwx]
    mov rdx, rdi
    call log
    mov dword [lasterr], 5
    xor eax, eax
    cmp byte [scen], 'v'
    je leave_mock
    jmp .go
.n: cmp r12d, 0x20                  ; back to PAGE_EXECUTE_READ
    jne .o
    lea rcx, [t_rx]
    mov rdx, rdi
    call log
    jmp .go
.o: cmp r12d, 1                     ; PAGE_NOACCESS: the old tables (-DLPTEST)
    je .go
    BAD b_protect
.go:mov rcx, rsi
    mov rdx, rdi
    mov r8, r12
    mov r9, r13
    call [__imp_VirtualProtect]
    test eax, eax
    jnz leave_mock
    BAD b_protect
    xor eax, eax
    jmp leave_mock

MOCK m_GetNumaHighestNodeNumber  ; (pnumber)
    xor eax, eax
    cmp byte [scen], 'u'
    sete al
    mov [rsi], eax
    mov eax, 1
    jmp leave_mock

MOCK m_GetModuleHandleA         ; (name)
    xor eax, eax
    cmp byte [scen], 'm'
    je leave_mock
    mov rcx, rsi
    call [__imp_GetModuleHandleA]
    cmp byte [scen], 'r'
    jne leave_mock
    mov rbx, rax                    ; the first entry of the relocation table gets type 5
    mov eax, [rbx+0x3C]
    mov esi, [rbx+rax+24+112+40]
    add rsi, rbx
    mov rcx, rsi
    mov edx, 4096
    mov r8d, 4
    lea r9, [oldprot]
    call [__imp_VirtualProtect]
    mov ax, [rsi+8]
    and ax, 0x0FFF
    or ax, 0x5000
    mov [rsi+8], ax
    mov rax, rbx
    jmp leave_mock

MOCK m_CloseHandle              ; (handle)
    cmp rsi, H_TOKEN
    je .t
    mov rcx, rsi
    call [__imp_CloseHandle]
    jmp leave_mock
.t: cmp dword [tokens], 0
    jg .c
    BAD b_close
.c: cmp dword [enabled], 0      ; the privilege is put back before the token is closed
    je .d
    BAD b_close
.d: dec dword [tokens]
    lea rcx, [t_close]
    mov edx, [tokens]
    call log
    mov eax, 1
    jmp leave_mock

; ---------------------------------------------------------------- advapi32 functions (handed out by GetProcAddress)
MOCK m_OpenProcessToken         ; (process, access, phandle)
    cmp rsi, -1
    jne .b
    cmp edi, 0x28
    je .a
.b: BAD b_open
.a: lea rcx, [t_open]
    xor edx, edx
    call log
    xor eax, eax
    cmp byte [scen], 't'
    je leave_mock
    mov qword [r12], H_TOKEN
    inc dword [tokens]
    mov eax, 1
    jmp leave_mock

MOCK m_LookupPrivilegeValueA    ; (system, name, pluid)
    test rsi, rsi
    jnz .b
    mov rsi, rdi
    lea rdi, [s_lockpriv]
    call streq
    jz .a
.b: BAD b_lookup
.a: lea rcx, [t_lookup]
    xor edx, edx
    call log
    xor eax, eax
    cmp byte [scen], 'k'
    je leave_mock
    mov dword [r12], LUID_LO
    mov dword [r12+4], 0
    mov eax, 1
    jmp leave_mock

MOCK m_AdjustTokenPrivileges    ; (token, disableAll, newState, bufferLength, previousState, returnLength)
    cmp rsi, H_TOKEN
    jne .bad
    test edi, edi
    jnz .bad
    cmp qword [rbp+48], 0       ; restore: no previous state asked for
    je .restore
    ; ---- enable
    cmp dword [r12], 1
    jne .bad
    cmp dword [r12+4], LUID_LO
    jne .bad
    cmp dword [r12+8], 0
    jne .bad
    cmp dword [r12+12], 2       ; SE_PRIVILEGE_ENABLED
    jne .bad
    cmp r13d, 16
    jb .bad
    cmp qword [rbp+56], 0
    je .bad
    cmp dword [enabled], 0
    jne .bad
    lea rcx, [t_enable]
    xor edx, edx
    call log
    xor eax, eax
    mov dword [lasterr], 87
    cmp byte [scen], 'a'
    je leave_mock
    mov rcx, [rbp+48]           ; previous state: nothing changed until proven otherwise
    mov dword [rcx], 0
    mov rdx, [rbp+56]
    mov dword [rdx], 16
    mov dword [lasterr], 1300   ; ERROR_NOT_ALL_ASSIGNED
    mov eax, 1
    cmp byte [scen], 'n'
    je leave_mock
    mov dword [lasterr], 0
    mov dword [enabled], 1
    cmp byte [scen], 'e'
    je leave_mock
    mov dword [rcx], 1
    mov dword [rcx+4], LUID_LO
    mov dword [rcx+8], 0
    mov dword [rcx+12], 0       ; it was disabled
    jmp leave_mock
.restore:
    cmp r13d, 0
    jne .bad
    cmp qword [rbp+56], 0
    jne .bad
    cmp dword [enabled], 1
    jne .bad
    cmp byte [scen], 'e'
    jne .r1
    cmp dword [r12], 0
    jne .bad
    jmp .r2
.r1:cmp dword [r12], 1
    jne .bad
    cmp dword [r12+4], LUID_LO
    jne .bad
    cmp dword [r12+12], 0
    jne .bad
.r2:mov dword [enabled], 0
    lea rcx, [t_restore]
    xor edx, edx
    call log
    mov eax, 1
    jmp leave_mock
.bad:
    mov edx, b_enable
    cmp qword [rbp+48], 0
    jne .b2
    mov edx, b_restore
.b2:call bad
    xor eax, eax
    jmp leave_mock
