#!/usr/bin/env python3
"""Exactness of the divisions by a constant: the taper (src/eval.asm, macro DIV1536), SDIVCL and the EV_SCMG factor.

The evaluation divides the tapered numerator n = 64 * mg * ph + sf * eg * (24 - ph) by 1536 with truncation towards zero.  The code does not use
idiv: it computes q = (|n| * EV_RCP) >> EV_RSH and restores the sign.  This script reads EV_RCP / EV_RSH from src/eval.asm and checks
  1. the error bound: with e = EV_RCP * 1536 - 2^EV_RSH (0 <= e), floor(|n| * EV_RCP / 2^EV_RSH) == floor(|n| / 1536) holds for every |n| < 2^EV_RSH / e;
     that bound must cover every int32 numerator (|n| < 2^31), and |n| * EV_RCP must fit in 63 bits;
  2. exhaustively every |n| in 0 .. 2^27 - 1 (the numerator of a real position stays below about 10^8 < 2^27), plus 2 million random int32 values
     of both signs, against Python's exact integer division (truncation towards zero).
The same for the two other divisions by a constant:
  3. SDIVCL (src/p4_search.asm, correction history update): trunc(n / CORR_LIMIT) for |n| <= CORR_BMAX * CORR_LIMIT, CORR_LIMIT = CORR_CAP * 256.
     For a power of two the asm shifts, (n + (n < 0 ? CORR_LIMIT - 1 : 0)) >> log2(CORR_LIMIT) (otherwise it uses idiv): exhaustively for the
     default CORR_CAP (both signs), 200,000 random n for every other CORR_CAP that is a power of two;
  4. the EV_SCMG factor (src/eval.asm, EVTOTAL): x * 2731 >> 16 == x // 24 for every x in 0 .. 64 * 23.
Needs numpy (pip install numpy).  About 10 seconds.
Exit code 0 = PASSED, 1 = a check failed, 2 = numpy or the constants are missing."""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    import numpy as np
except ImportError:
    sys.stderr.write("ERROR: numpy is needed (pip install numpy)\n"); sys.exit(2)
src = open(os.path.join(HERE, "..", "src", "eval.asm")).read()
m1 = re.search(r"^%define\s+EV_RCP\s+(0x[0-9A-Fa-f]+|\d+)", src, re.M)
m2 = re.search(r"^%define\s+EV_RSH\s+(\d+)", src, re.M)
if not (m1 and m2):
    sys.stderr.write("ERROR: EV_RCP / EV_RSH not found in src/eval.asm\n"); sys.exit(2)
RCP, RSH, D = int(m1.group(1), 0), int(m2.group(1)), 1536
fails = 0
def check(name, cond, detail=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail))); fails += (not cond)

e = RCP * D - (1 << RSH)
check("reciprocal rounds up (0 <= e < 1536)", 0 <= e < D, e)
check("error bound covers every int32 numerator", e == 0 or (1 << RSH) // e >= (1 << 31), (1 << RSH) // max(e, 1))
check("|n| * EV_RCP fits in 63 bits for |n| <= 2^31", (1 << 31) * RCP < (1 << 63))

def q_code(n):                       # the asm: |n| * RCP >> RSH, then the sign
    a = np.abs(n).astype(np.uint64)
    q = ((a * np.uint64(RCP)) >> np.uint64(RSH)).astype(np.int64)
    return np.where(n < 0, -q, q)

def q_exact(n):                      # truncation towards zero
    q = np.abs(n) // D
    return np.where(n < 0, -q, q)

bad = 0
step = 1 << 22
for lo in range(0, 1 << 27, step):
    n = np.arange(lo, lo + step, dtype=np.int64)
    bad += int(np.count_nonzero(q_code(n) != q_exact(n)))
check("exhaustive 0 .. 2^27 - 1", bad == 0, f"{bad} differences")
rng = np.random.default_rng(1536)
n = rng.integers(-(1 << 31) + 1, 1 << 31, 2_000_000, dtype=np.int64)
n[:6] = [-(1 << 31) + 1, (1 << 31) - 1, -1, 1, -1535, -1536]
check("2,000,000 random int32 numerators (both signs)", np.array_equal(q_code(n), q_exact(n)))

# ---- 3. SDIVCL
data = open(os.path.join(HERE, "..", "src", "p1_data.asm")).read()
mc = re.search(r"^%define\s+CORR_CAP\s+(\d+)", data, re.M)
if not mc:
    sys.stderr.write("ERROR: CORR_CAP not found in src/p1_data.asm\n"); sys.exit(2)
def q_shift(n, d):                   # the asm for CORR_LIMIT = d, a power of two: (n + (n < 0 ? d - 1 : 0)) >> log2(d), arithmetic
    return (n + np.where(n < 0, d - 1, 0)) >> (d.bit_length() - 1)
def q_trunc(n, d):
    q = np.abs(n) // d
    return np.where(n < 0, -q, q)
cap = int(mc.group(1)); d = cap * 256; b = (d // 4) * d
if d & (d - 1):
    print(f"SKIP SDIVCL: CORR_CAP {cap} is no power of two, the asm uses idiv")
else:
    bad = 0
    for lo in range(-b, b + 1, step):
        n = np.arange(lo, min(lo + step, b + 1), dtype=np.int64)
        bad += int(np.count_nonzero(q_shift(n, d) != q_trunc(n, d)))
    check(f"SDIVCL: exhaustive |n| <= {b} (CORR_CAP {cap})", bad == 0, f"{bad} differences")
bad = 0
for c in (1, 2, 4, 8, 16, 32, 64):
    d = c * 256; b = (d // 4) * d
    n = rng.integers(-b, b + 1, 200_000, dtype=np.int64)
    n[:4] = [-b, b, -1, -(d - 1)]
    bad += int(np.count_nonzero(q_shift(n, d) != q_trunc(n, d)))
check("SDIVCL: 200,000 random n for every CORR_CAP 1, 2, 4 .. 64", bad == 0, f"{bad} differences")

# ---- 4. EV_SCMG: / 24
ms = re.search(r"imul eax, eax, (\d+)\s+; / 24", src)
check("EV_SCMG reciprocal found in src/eval.asm", ms is not None)
if ms:
    r = int(ms.group(1)); x = np.arange(0, 64 * 23 + 1, dtype=np.int64)
    check(f"EV_SCMG: x * {r} >> 16 == x // 24 for x in 0 .. 1472", np.array_equal((x * r) >> 16, x // 24))
print("PASSED" if not fails else f"{fails} CHECK(S) FAILED")
sys.exit(1 if fails else 0)
