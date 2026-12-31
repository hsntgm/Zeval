/* numamock.dll: a made-up NUMA machine for the Windows build (NUMA, src/p9_numa.asm), for tests/t_numa.py.  The test build
 * testbuild/zeval_numamock.exe (tools/build_numamock.sh) imports GetProcAddress, VirtualAlloc, VirtualFree, GetLargePageMinimum and
 * GetNumaHighestNodeNumber from here; the functions the engine looks up by name are faked too.  Affinity calls only report, allocations
 * on a node are ordinary allocations (large pages included), so the engine runs on any Windows machine and under Wine.
 *
 * Environment:
 *   ZNT  topology: processor groups separated by ';', one character per processor = its node (0-9, a-z), '.' = no processor.
 *        "0011" = 4 processors, two nodes; "0000;1111" = two groups.  Default "0000".
 *   ZNC  "group,number" of the current processor (default 0,0)
 *   ZNP  process affinity mask (hex) of group 0: the process is restricted
 *   ZNK  "n" = the n-th VirtualAllocExNuma call fails, "n+" = that call and every later one
 *   ZNF  c no SetThreadSelectedCpuSetMasks (before Windows 11)   x GetNumaProcessorNodeEx missing   a GetProcessAffinityMask fails
 *        g GetThreadGroupAffinity fails   m multi-group process (both affinity masks 0)   L large pages are there
 *        l a large page allocation on a node fails   r reserving address space fails   s the affinity calls fail
 *        o the process is in one group only, that of the current processor (before Windows 11; default: in every group)
 *        e GetProcessGroupAffinity fails   p GetProcessGroupAffinity missing
 *        q K32QueryWorkingSetEx fails   w K32QueryWorkingSetEx missing   v the page it asks about is not valid
 *   ZNW  node (0-9, a-z) of the page K32QueryWorkingSetEx asks about (default: that of the current processor)
 *
 * Output (stderr), one line "NM <event> ..." per call; numbers are hexadecimal; "NM bad <what>" is a wrong call.
 */
typedef unsigned long long u64;
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define IMP __declspec(dllimport)
IMP void *GetProcAddress(void *, const char *);
IMP void *VirtualAlloc(void *, u64, u32, u32);
IMP int VirtualFree(void *, u64, u32);
IMP u32 GetEnvironmentVariableA(const char *, char *, u32);
IMP void *GetStdHandle(u32);
IMP int WriteFile(void *, const void *, u32, u32 *, void *);
IMP u32 GetCurrentThreadId(void);
IMP void SetLastError(u32);

extern u32 nm_badcall;

typedef struct { u64 mask; u16 group; u16 reserved[3]; } GROUP_AFFINITY;
typedef struct { u16 group; u8 number; u8 reserved; } PROCESSOR_NUMBER;

extern void s_VirtualAllocExNuma(void), s_GetNumaProcessorNodeEx(void), s_GetActiveProcessorGroupCount(void), s_GetProcessAffinityMask(void),
    s_GetThreadGroupAffinity(void), s_SetThreadGroupAffinity(void), s_GetCurrentProcessorNumberEx(void), s_SetThreadSelectedCpuSetMasks(void),
    s_OpenProcessToken(void), s_AdjustTokenPrivileges(void), s_GetProcessGroupAffinity(void),
    s_K32QueryWorkingSetEx(void);

#define MAXG 8
static int ready, ngroups, xcalls;
static char topo[MAXG][65];
static char flags[32];
static int fail_from, fail_on = -1;
static int cur_g, cur_n;
static u64 restrict_mask;

static int has(char c) { for (char *p = flags; *p; p++) if (*p == c) return 1; return 0; }

static int put_s(char *b, int n, const char *s) { while (*s) b[n++] = *s++; return n; }
static int put_x(char *b, int n, u64 v)
{
    char t[16]; int k = 0;
    do { t[k++] = "0123456789abcdef"[v & 15]; v >>= 4; } while (v);
    b[n++] = ' ';
    while (k) b[n++] = t[--k];
    return n;
}
static void say(const char *ev, int nv, u64 a, u64 b_, u64 c, u64 d, u64 e)
{
    char b[200]; u64 v[5] = {a, b_, c, d, e}; u32 done; int n = put_s(b, 0, "NM ");
    n = put_s(b, n, ev);
    for (int i = 0; i < nv; i++) n = put_x(b, n, v[i]);
    b[n++] = '\n';
    WriteFile(GetStdHandle((u32)-12), b, n, &done, 0);
}

static void init(void)
{
    char buf[600];
    u32 n;
    if (nm_badcall) { say(nm_badcall == 1 ? "bad stack-alignment" : "bad direction-flag", 0, 0, 0, 0, 0, 0); nm_badcall = 0; }
    if (ready) return;
    ready = 1;
    n = GetEnvironmentVariableA("ZNF", flags, sizeof flags);
    if (n >= sizeof flags) n = 0;
    flags[n] = 0;
    n = GetEnvironmentVariableA("ZNT", buf, sizeof buf);
    if (n == 0 || n >= sizeof buf) { for (int i = 0; i < 4; i++) buf[i] = '0'; n = 4; }
    buf[n] = 0;
    int g = 0, p = 0;
    for (char *s = buf; *s && g < MAXG; s++) {
        if (*s == ';') { topo[g][p] = 0; g++; p = 0; }
        else if (p < 64) topo[g][p++] = *s;
    }
    if (g < MAXG) { topo[g][p] = 0; ngroups = g + 1; } else ngroups = MAXG;
    n = GetEnvironmentVariableA("ZNC", buf, sizeof buf);
    if (n && n < sizeof buf) {
        char *s = buf;
        for (cur_g = 0; *s >= '0' && *s <= '9'; s++) cur_g = cur_g * 10 + *s - '0';
        if (*s) s++;
        for (cur_n = 0; *s >= '0' && *s <= '9'; s++) cur_n = cur_n * 10 + *s - '0';
    }
    n = GetEnvironmentVariableA("ZNP", buf, sizeof buf);
    if (n && n < sizeof buf)
        for (u32 i = 0; i < n; i++) {
            char c = buf[i];
            restrict_mask = restrict_mask * 16 + (c >= 'a' ? c - 'a' + 10 : c >= 'A' ? c - 'A' + 10 : c - '0');
        }
    n = GetEnvironmentVariableA("ZNK", buf, sizeof buf);
    if (n && n < sizeof buf) {
        int v = 0; u32 i = 0;
        for (; i < n && buf[i] >= '0' && buf[i] <= '9'; i++) v = v * 10 + buf[i] - '0';
        fail_on = v;
        fail_from = i < n && buf[i] == '+';
    }
}

static int nodeof(int g, int p)
{
    if (g >= ngroups) return -1;
    int len = 0; while (topo[g][len]) len++;
    if (p >= len) return -1;
    char c = topo[g][p];
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'z') return c - 'a' + 10;
    return -1;
}
static u64 groupmask(int g)
{
    u64 m = 0;
    for (int p = 0; p < 64; p++) if (nodeof(g, p) >= 0) m |= 1ull << p;
    return m;
}

static int same(const char *a, const char *b) { while (*a && *a == *b) a++, b++; return *a == *b; }

void *c_GetProcAddress(void *mod, const char *name)
{
    static const struct { const char *n; void (*f)(void); } tab[] = {
        {"VirtualAllocExNuma", s_VirtualAllocExNuma}, {"GetNumaProcessorNodeEx", s_GetNumaProcessorNodeEx},
        {"GetActiveProcessorGroupCount", s_GetActiveProcessorGroupCount}, {"GetProcessAffinityMask", s_GetProcessAffinityMask},
        {"GetThreadGroupAffinity", s_GetThreadGroupAffinity}, {"SetThreadGroupAffinity", s_SetThreadGroupAffinity},
        {"GetCurrentProcessorNumberEx", s_GetCurrentProcessorNumberEx}, {"SetThreadSelectedCpuSetMasks", s_SetThreadSelectedCpuSetMasks},
        {"OpenProcessToken", s_OpenProcessToken}, {"AdjustTokenPrivileges", s_AdjustTokenPrivileges},
        {"GetProcessGroupAffinity", s_GetProcessGroupAffinity}, {"K32QueryWorkingSetEx", s_K32QueryWorkingSetEx},
    };
    init();
    for (unsigned i = 0; i < sizeof tab / sizeof tab[0]; i++)
        if (same(name, tab[i].n)) {
            if (has('c') && same(name, "SetThreadSelectedCpuSetMasks")) return 0;
            if (has('x') && same(name, "GetNumaProcessorNodeEx")) return 0;
            if (has('p') && same(name, "GetProcessGroupAffinity")) return 0;
            if (has('w') && same(name, "K32QueryWorkingSetEx")) return 0;
            return (void *)tab[i].f;
        }
    return GetProcAddress(mod, name);
}

u64 c_GetLargePageMinimum(void) { init(); return has('L') ? 0x200000 : 0; }

int c_GetNumaHighestNodeNumber(u32 *out)
{
    init();
    int hi = 0;
    for (int g = 0; g < ngroups; g++) for (int p = 0; p < 64; p++) if (nodeof(g, p) > hi) hi = nodeof(g, p);
    *out = hi;
    return 1;
}

void *c_VirtualAlloc(void *addr, u64 size, u32 type, u32 prot)
{
    init();
    if (type == 0x2000 && prot == 1) {                                  /* the address search of the sliced table */
        if (has('r')) { say("reserve", 2, size, 0, 0, 0, 0); SetLastError(8); return 0; }
        void *r = VirtualAlloc(addr, size, type, prot);
        say("reserve", 2, size, r != 0, 0, 0, 0);
        return r;
    }
    void *r = VirtualAlloc(addr, size, type & ~0x20000000u, prot);
    if (size >= 0x100000 && (type & 0x1000)) say("alloc", 4, (u64)r, size, type, prot, 0);
    return r;
}

int c_VirtualFree(void *addr, u64 size, u32 type)
{
    init();
    int r = VirtualFree(addr, size, type);
    say("free", 4, (u64)addr, size, type, r != 0, 0);
    return r;
}

void *c_VirtualAllocExNuma(void *proc, void *addr, u64 size, u32 type, u32 prot, u32 node)
{
    init();
    xcalls++;
    void *r = 0;
    int large = (type & 0x20000000u) != 0;
    if (proc != (void *)-1) say("bad process-handle", 1, (u64)proc, 0, 0, 0, 0);
    if (!(type == 0x3000 || type == 0x20003000) || prot != 4) say("bad alloc-type", 2, type, prot, 0, 0, 0);
    if ((u64)addr & 0x1FFFFF || size & 0x1FFFFF || !size) say("bad alignment", 2, (u64)addr, size, 0, 0, 0);
    if (!(xcalls == fail_on || (fail_from && fail_on >= 0 && xcalls >= fail_on) || (large && has('l'))))
        r = VirtualAlloc(addr, size, type & ~0x20000000u, prot);
    if (!r) SetLastError(1450);
    say("xalloc", 5, (u64)addr, size, type, node, r != 0);
    return r;
}

int c_GetNumaProcessorNodeEx(PROCESSOR_NUMBER *pn, u16 *node)
{
    init();
    int n = nodeof(pn->group, pn->number);
    *node = n < 0 ? 0xFFFF : (u16)n;
    return 1;
}

u16 c_GetActiveProcessorGroupCount(void) { init(); return (u16)ngroups; }

int c_GetProcessAffinityMask(void *proc, u64 *pm, u64 *sm)
{
    init();
    if (has('a')) { SetLastError(5); return 0; }
    if (has('m')) { *pm = *sm = 0; return 1; }
    *sm = groupmask(cur_g);
    *pm = restrict_mask ? restrict_mask & *sm : *sm;
    return 1;
}

int c_GetProcessGroupAffinity(void *proc, u16 *count, u16 *groups)
{
    init();
    int n = has('o') ? 1 : ngroups;
    if (proc != (void *)-1) say("bad process-handle", 1, (u64)proc, 0, 0, 0, 0);
    if ((u64)groups & 3) say("bad group-array-alignment", 1, (u64)groups, 0, 0, 0, 0);
    say("groupaff", 0, 0, 0, 0, 0, 0);
    if (has('e')) { SetLastError(5); return 0; }
    if (*count < n) { *count = (u16)n; SetLastError(122); return 0; }
    *count = (u16)n;
    for (int i = 0; i < n; i++) groups[i] = (u16)(has('o') ? cur_g : i);
    return 1;
}

int c_K32QueryWorkingSetEx(void *proc, u64 *info, u32 cb)   /* info: address, attributes (Valid bit 0, Node bits 16-21) */
{
    init();
    if (proc != (void *)-1) say("bad process-handle", 1, (u64)proc, 0, 0, 0, 0);
    if (cb != 16 || ((u64)info & 7) || (info[0] & 0xFFF)) say("bad working-set-query", 2, cb, info[0], 0, 0, 0);
    (void)*(volatile char *)info[0];            /* a page of the tables in use (LPTEST: the old ones are inaccessible) */
    say("wsquery", 0, 0, 0, 0, 0, 0);
    if (has('q')) { SetLastError(5); return 0; }
    char buf[4];
    int n = nodeof(cur_g, cur_n);
    if (GetEnvironmentVariableA("ZNW", buf, sizeof buf) == 1) n = buf[0] >= 'a' ? buf[0] - 'a' + 10 : buf[0] - '0';
    info[1] = (has('v') ? 0 : 1) | (u64)(n & 63) << 16;
    return 1;
}

int c_GetThreadGroupAffinity(void *thread, GROUP_AFFINITY *a)
{
    init();
    if (has('g')) { SetLastError(5); return 0; }
    a->group = (u16)cur_g;
    a->mask = restrict_mask ? restrict_mask & groupmask(cur_g) : groupmask(cur_g);
    a->reserved[0] = a->reserved[1] = a->reserved[2] = 0;
    return 1;
}

int c_SetThreadGroupAffinity(void *thread, const GROUP_AFFINITY *a, GROUP_AFFINITY *prev)
{
    init();
    if (thread != (void *)-2) say("bad thread-handle", 1, (u64)thread, 0, 0, 0, 0);
    if (a->reserved[0] || a->reserved[1] || a->reserved[2] || a->group >= ngroups || !a->mask || (a->mask & ~groupmask(a->group)))
        say("bad group-affinity", 2, a->group, a->mask, 0, 0, 0);
    say("group", 3, GetCurrentThreadId(), a->group, a->mask, 0, 0);
    if (has('s')) { SetLastError(87); return 0; }
    if (prev) { prev->group = (u16)cur_g; prev->mask = groupmask(cur_g); }
    return 1;
}

void c_GetCurrentProcessorNumberEx(PROCESSOR_NUMBER *pn)
{
    init();
    pn->group = (u16)cur_g;
    pn->number = (u8)cur_n;
    pn->reserved = 0;
}

int c_SetThreadSelectedCpuSetMasks(void *thread, const GROUP_AFFINITY *a, u16 count)
{
    init();
    if (thread != (void *)-2) say("bad thread-handle", 1, (u64)thread, 0, 0, 0, 0);
    if (!a && !count) say("cpusets-clear", 1, GetCurrentThreadId(), 0, 0, 0, 0);
    else if (a && count == 1) {
        if (a->group >= ngroups || !a->mask || (a->mask & ~groupmask(a->group))) say("bad cpu-set", 2, a->group, a->mask, 0, 0, 0);
        say("cpusets", 3, GetCurrentThreadId(), a->group, a->mask, 0, 0);
    } else say("bad cpu-set-count", 2, (u64)a, count, 0, 0, 0);
    if (has('s')) { SetLastError(87); return 0; }
    return 1;
}

int c_OpenProcessToken(void *proc, u32 access, void **token) { init(); *token = (void *)0x7B000001; return 1; }

int c_AdjustTokenPrivileges(void *token, int all, const void *state, u32 len, u32 *prev, u32 *retlen)
{
    init();
    if (token != (void *)0x7B000001) say("bad token", 1, (u64)token, 0, 0, 0, 0);
    if (prev) { prev[0] = 0; }
    if (retlen) *retlen = 4;
    SetLastError(0);
    return 1;
}

int _DllMainCRTStartup(void *h, u32 r, void *x) { return 1; }
