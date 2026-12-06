#!/usr/bin/env python3
"""Lint of the decided-score comparisons in the engine source (DECB, see src/p1_data.asm).

The search asks two different questions of a score: "is it a mate?" (MATEB: the mate distance, the "mate" output, the stop on a
proven mate) and "is it decided?" (DECB: a mate, or with Syzygy tables a tablebase win / loss; the TT stores such scores relative to
the node and no pruning, static cutoff or eval estimate uses them).  A new comparison with MATEB that should have been DECB is a
silent bug of the tablebase build, so every MATEB in the code of src/*.asm must say which one it means: a comment containing
"MATEB:mate" (a mate is meant) or "DECB" (the SYZYGY 0 spelling of a DECB comparison inside %else of %if SYZYGY).  The %define
lines of src/p1_data.asm and comment-only lines are exempt.

usage: python3 tools/check_decb.py [SRC_DIR]          exit code 0 = every MATEB is marked, 1 = unmarked ones (listed)"""
import os, re, sys

src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
bad = []
for name in sorted(os.listdir(src)):
    if not name.endswith((".asm", ".inc")):
        continue
    for no, line in enumerate(open(os.path.join(src, name), encoding="utf-8", errors="replace"), 1):
        code, _, comment = line.partition(";")
        if not re.search(r"\bMATEB\b", code):
            continue
        if re.match(r"\s*%(define|assign|xdefine)\b", code):
            continue
        if "MATEB:mate" in comment or "DECB" in comment:
            continue
        bad.append(f"{name}:{no}: {line.rstrip()}")
for b in bad:
    print(b)
print(f"check_decb: {len(bad)} unmarked MATEB comparison(s)" if bad else "check_decb: every MATEB comparison is marked")
sys.exit(1 if bad else 0)
