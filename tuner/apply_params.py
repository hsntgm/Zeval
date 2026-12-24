#!/usr/bin/env python3
"""Write the tables of a params.json (tune.py) into src/eval.asm: pst_mg / pst_eg, evp, ppv and the defaults of BP_MG, BP_EG and TEMPO.
Material stays; the tuned piece-square values are written minus the material.

usage: python3 tuner/apply_params.py params.json [--force]         patch src/eval.asm (the original is saved as tuner/eval.asm.orig)
       python3 tuner/apply_params.py params.json --out-dir DIR     write DIR/eval.asm, src/ stays as it is
       python3 tuner/apply_params.py --revert [--force]            restore the saved original
       --src FILE                                                  another eval.asm; its original is saved as FILE.orig
Refused unless --force is given:
  * a file without the loss of the start tables,
  * rounded tables with a higher validation loss than the start tables,
  * a mean |eval| outside 0.5 .. 2 times that of the start tables,
  * a table entry beyond 3000 cp (a value that the data does not determine).
The gate stops broken output; whether the tables play better is for a match to say.  The written tables are read back and compared.
The original is saved again only when the source is not the file that the last patch wrote (its SHA-256: tuner/eval.asm.orig.written).
--revert refuses when the source changed after the last patch (an edit, an update by git): it would undo that too."""
import argparse, hashlib, json, os, re, shutil, sys, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def rows(vals):
    return "\n".join("    dw " + ", ".join(f"{int(x):4d}" for x in vals[i:i + 8]) for i in range(0, 384, 8))


def evp_rows(mg, eg, lo=0, hi=model.EVP_TAB):
    """the SC lines of the terms lo .. hi-1 (evp: the terms before ppairs; ppv: ppairs, with the name of each slot)"""
    out, prev = [], None
    for j in range(lo, hi):
        name = model.param_name(model.EVP0 + j).split("[")[0]
        if name != prev:
            out.append(f"; {name}"); prev = name
        sc = f"    SC {int(mg[j]):4d}, {int(eg[j]):4d}"
        out.append(sc if name != "ppairs" else f"{sc:22s}; {j - model.TERM_OFS['ppairs']:3d} {model.pp_slot_name(j - model.TERM_OFS['ppairs'])}")
    return "\n".join(out) + "\n"


def patch(src, tab, note):
    a = src.index("pst_mg:\n"); c = src.index("\nevp:") + 1
    d = src.index("\n", c) + 1; e = src.index("evp_end:")
    f = src.index("\nppv:", e) + 1; g = src.index("\n", f) + 1; h = src.index("ppv_end:", g)     # EV_PPAIRS
    new = (src[:a] + "pst_mg:\n" + rows(tab["pst_mg"]) + "\n" + "pst_eg:\n" + rows(tab["pst_eg"]) + "\n\n" + src[c:d]
           + evp_rows(tab["evp_mg"], tab["evp_eg"]) + src[e:g] + evp_rows(tab["evp_mg"], tab["evp_eg"], model.EVP_TAB, model.EV_N) + src[h:])
    for name, key in (("BP_MG", "bp_mg"), ("BP_EG", "bp_eg"), ("TEMPO", "tempo")):
        new, n = re.subn(r"(?m)^(%ifndef " + name + r"\n%define " + name + r"\s+)-?\d+", lambda m: m.group(1) + str(tab[key]), new)
        if n != 1:
            raise SystemExit(f"{name} default not found in the source (is this an eval.asm with the expected layout?)")
    anchor = "; piece-square tables: rank 8 first"
    if anchor not in new:
        raise SystemExit("the comment line in front of pst_mg was not found (is this an eval.asm with the expected layout?)")
    # one note only: the one of an earlier tune does not describe these tables
    new = re.sub(r"(?m)^; \(tuned by tuner/tune\.py: .*\n(?=(?:; \(tuned by tuner/tune\.py: .*\n)*" + re.escape(anchor) + ")", "", new)
    return new.replace(anchor, note + "\n" + anchor, 1) if note + "\n" + anchor not in new else new


VMAX = 3000                     # cp; the largest entry of a sane table is a few hundred (the engine stores int16)


def gate(P, tab):
    """list of reasons why params P must not be applied (empty = fine)"""
    why = []
    L = P.get("loss", {})
    if "asm_val" not in L or "rounded_val" not in L:
        why.append("no baseline in this params.json: cannot tell whether it beats the asm tables")
    elif L["rounded_val"] > L["asm_val"] + 1e-9:
        why.append(f"validation loss of the rounded tables {L['rounded_val']:.6f} is WORSE than that of the asm tables {L['asm_val']:.6f}")
    m = P.get("mean_abs_eval")
    if m and m.get("asm", 0) > 0:
        ratio = m["tuned"] / m["asm"]
        if not 0.5 <= ratio <= 2.0:
            why.append(f"mean |eval| changed by a factor {ratio:.2f} (allowed 0.5 .. 2.0): the eval collapsed or exploded")
    big = max((int(np.abs(np.asarray(v)).max()) for v in (tab or {}).values()), default=0)
    if big > VMAX:
        why.append(f"a table entry of {big} cp (allowed {VMAX}): the data does not determine it - use a prior")
    return why


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("params", nargs="?"); ap.add_argument("--src", default=model.ASM)
    ap.add_argument("--out-dir", default=""); ap.add_argument("--revert", action="store_true")
    ap.add_argument("--force", action="store_true", help="apply although the safety gate refuses")
    a = ap.parse_args()
    if not os.path.isfile(a.src): raise SystemExit(f"{a.src}: no such file")
    backup = os.path.join(HERE, "eval.asm.orig") if os.path.abspath(a.src) == os.path.abspath(model.ASM) else a.src + ".orig"
    written = backup + ".written"                                          # SHA-256 of the file the last in-place patch wrote
    if a.revert:
        if not os.path.exists(backup): raise SystemExit("no saved original")
        now = open(a.src).read()
        if now == open(backup).read(): print(a.src, "is the original already"); return
        if not a.force and (not os.path.exists(written) or open(written).read().strip() != sha256(now)):
            raise SystemExit(f"{a.src} changed after the last patch: nothing restored (--force restores {backup} and drops these changes)")
        shutil.copyfile(backup, a.src)
        if os.path.exists(written): os.remove(written)
        print("restored", a.src); return
    if not a.params: ap.error("params.json needed")
    try:
        P = json.load(open(a.params))
        P["tables"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise SystemExit(f"{a.params} is not a params.json written by tune.py ({type(e).__name__}: {e})")
    tab = {k: (np.array(v, np.int64) if isinstance(v, list) else int(v)) for k, v in P["tables"].items()}
    if "evp_mg" not in tab:
        raise SystemExit(f"{a.params} has no evp tables: it was written by a tuner for an older evaluation - re-extract the data and re-tune")
    if not (tab["pst_mg"].size == tab["pst_eg"].size == 384 and tab["evp_mg"].size == tab["evp_eg"].size == model.EV_N):
        raise SystemExit(f"{a.params} was made for another set of terms ({tab['evp_mg'].size} instead of {model.EV_N}): extract the data again and tune again")
    # pawns never stand on ranks 1 and 8 (table rows 0 .. 7 and 56 .. 63): those entries are never read.  No position trains them, so
    # they keep their start value and only --norm-scale moves them (the factor applied to pst + material); they are written as 0.
    for k in ("pst_mg", "pst_eg"):
        if tab[k][0:8].any() or tab[k][56:64].any():
            print(f"apply_params: note: {k} pawn rows 1 and 8 set to 0 (never read)")
        tab[k][0:8] = 0; tab[k][56:64] = 0
    why = gate(P, tab)
    if why:
        print("apply_params: SAFETY GATE refuses " + a.params + ":")
        for w in why: print("   - " + w)
        if not a.force:
            raise SystemExit("nothing written (use --force to override)")
        print("   --force given: applying anyway")
    ci = P.get("loss", {}).get("delta_val_ci")
    if ci and ci[2] >= 0:
        print(f"apply_params: note: the validation gain over the asm tables is not statistically significant (95 % interval [{ci[1]:+.6f}, {ci[2]:+.6f}]); only an SPRT can say whether this is better")
    m = P.get("mean_abs_eval")
    if m and m.get("asm", 0) > 0 and abs(m["tuned"] / m["asm"] - 1.0) > 0.02:
        print(f"apply_params: note: mean |eval| of the tuned tables is {m['tuned'] / m['asm']:.3f} x that of the asm tables.  The search margins (RFP, futility, razor, NMP, delta; SPSA T0..T19, T58) "
              f"are tuned for the old scale: such a shift alone costs Elo and hides the gain of the tuning in an SPRT.  "
              f"Run tune.py with --norm-scale asm (or re-tune the margins with SPSA) before measuring.")
    was = dict(x.split("=") for x in P.get("switches", model.cfg_text()).split(", "))
    diff = [f"-D{n}={was.get(n, 0)}" for n in model.FLAG_BITS if str(was.get(n, 0)) != str(model.CFG[n])]      # a switch the file does not know: off
    if diff:
        print("apply_params: note: tuned for a build with other switches than the defaults of the source: "
              + ", ".join(diff))
    src = open(a.src).read()
    note = (f"; (tuned by tuner/tune.py: {time.strftime('%Y-%m-%d')}, {P['positions_train'] + P['positions_val']} positions, K {P['K']:.3f}, prior {P['prior']:g}, free '{P['free']}';"
            f" the tables below are pst = tuned(pst + material) - material, BP {tab['bp_mg']}/{tab['bp_eg']}, tempo {tab['tempo']})")
    new = patch(src, tab, note)
    if a.out_dir:
        os.makedirs(a.out_dir, exist_ok=True); dst = os.path.join(a.out_dir, "eval.asm")
    else:
        dst = a.src
        last = open(written).read().strip() if os.path.exists(written) else ""
        if not os.path.exists(backup) or last != sha256(src):
            shutil.copyfile(a.src, backup)                                 # not the output of the last patch: this source is the original
            print(f"apply_params: original saved as {backup}")
    open(dst, "w", newline="\n").write(new)
    if not a.out_dir:
        open(written, "w").write(sha256(new) + "\n")
    # read back and compare
    t = model.load_tables(dst)
    ok = all(np.array_equal(t[k], tab[k]) for k in ("pst_mg", "pst_eg", "evp_mg", "evp_eg")) and all(t[k] == tab[k] for k in ("bp_mg", "bp_eg", "tempo"))
    if not ok: raise SystemExit("read-back mismatch - file NOT trustworthy")
    print(f"apply_params: {dst} patched (read-back check OK): BP {t['bp_mg']}/{t['bp_eg']}, tempo {t['tempo']}")
    if not a.out_dir:
        print("next: rebuild the engine, then  python3 tuner/check_eval.py --engine <new exe>   (and tests/t_eval.py, tests/t_golden.py --make ...)")


if __name__ == "__main__":
    main()
