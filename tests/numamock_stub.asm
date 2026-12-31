; ============================================================================================
; Entry stubs of numamock.dll (tests/numamock.c): every faked function is entered here.  A stub checks the stack alignment and the direction
; flag of the caller, passes up to six arguments on to the C part, and returns with the caller's 32 bytes of shadow space overwritten and
; every volatile register of the Win64 ABI destroyed, so a caller that relies on more than the ABI gives fails.
; ============================================================================================
default rel
global nm_badcall

section .bss
nm_badcall: resd 1          ; 1 = a call came with a misaligned stack, 2 = with the direction flag set

section .text
%macro STUB 1
global s_%1
extern c_%1
s_%1:
    push rbp
    mov rbp, rsp
    test ebp, 15            ; entry rsp = 8 (mod 16) <=> rbp aligned
    jz %%al
    mov dword [nm_badcall], 1
%%al:
    pushfq
    pop rax
    bt eax, 10
    jnc %%df
    mov dword [nm_badcall], 2
%%df:
    and rsp, -16            ; the C part runs aligned whatever the caller did
    sub rsp, 64
    mov rax, [rbp+48]       ; arguments 5 and 6
    mov [rsp+32], rax
    mov rax, [rbp+56]
    mov [rsp+40], rax
    call c_%1
    leave
    mov rcx, 0xBADC0FFEE0DDF00D
    mov [rsp+8], rcx
    mov [rsp+16], rcx
    mov [rsp+24], rcx
    mov [rsp+32], rcx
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
    ret
%endmacro

STUB GetProcAddress
STUB VirtualAlloc
STUB VirtualFree
STUB GetLargePageMinimum
STUB GetNumaHighestNodeNumber
STUB VirtualAllocExNuma
STUB GetNumaProcessorNodeEx
STUB GetActiveProcessorGroupCount
STUB GetProcessAffinityMask
STUB GetThreadGroupAffinity
STUB SetThreadGroupAffinity
STUB GetCurrentProcessorNumberEx
STUB SetThreadSelectedCpuSetMasks
STUB OpenProcessToken
STUB AdjustTokenPrivileges
STUB GetProcessGroupAffinity
STUB K32QueryWorkingSetEx
