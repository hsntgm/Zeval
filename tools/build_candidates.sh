#!/bin/sh
# Rebuilds every candidate exe listed in candidates/FLAGS.txt from src/ (Linux, same toolchain as build/build.sh) into candidates/.
#
# usage:  [JOBS=n] sh tools/build_candidates.sh   (from anywhere; needs nasm, ld, lld-link, llvm-dlltool, llvm-rc = what build/build.sh needs)
#   JOBS   builds at the same time (default: the number of processors); every build runs in its own copy of src/ and build/
#
# Behaviour:
#   - a failed build stops the script with exit code 1 and the last lines of its build log;
#   - the checkout's dist/ and zeval.asm are not touched (the builds run in copies);
#   - a candidate exe is replaced only after a successful build (copied via a temporary name);
#   - after every build the SHA-256 is compared with SHA256SUMS.txt (build/build.sh links with /brepro, so the same toolchain reproduces the shipped exe bit for bit:
#     "matches" = reproduced; "DIFFERS" = another toolchain version or other flags, not necessarily a defect);
#   - zeval.asm (which build/build.sh regenerates) is restored.
# Takes about 1-2 minutes per candidate and processor (32 thread units, two assembler runs each).
ROOT=$(cd "$(dirname "$0")/.." 2>/dev/null && pwd) || { echo "build_candidates.sh: cannot find the package folder" >&2; exit 1; }
cd "$ROOT" || exit 1
[ -f candidates/FLAGS.txt ] || { echo "build_candidates.sh: candidates/FLAGS.txt not found" >&2; exit 1; }
[ -f build/build.sh ] || { echo "build_candidates.sh: build/build.sh not found" >&2; exit 1; }
for t in nasm ld lld-link llvm-dlltool llvm-rc; do
  command -v "$t" >/dev/null 2>&1 || { echo "build_candidates.sh: '$t' not found (apt install nasm lld llvm)" >&2; exit 1; }
done

TMP=$(mktemp -d "${TMPDIR:-/tmp}/zeval_cand.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT
trap 'exit 130' INT TERM HUP
NPROC=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)
case "$NPROC" in ''|*[!0-9]*|0) NPROC=1 ;; esac
JOBS=${JOBS:-$NPROC}
case "$JOBS" in ''|*[!0-9]*|0) JOBS=1 ;; esac
INNER=$((NPROC / JOBS)); [ "$INNER" -ge 1 ] || INNER=1      # BUILD_JOBS of each build: the processors left per candidate

# Every candidate is built in a private copy of src/ and build/ under $TMP, JOBS of them at a time; the results are then put into
# candidates/ in the order of FLAGS.txt.
grep -E '^[A-Z][A-Za-z0-9_]*:' candidates/FLAGS.txt > "$TMP/list"
i=0
while IFS= read -r line; do
  i=$((i + 1))
  printf '%s\n' "$line" > "$TMP/c$i.line"
  echo "$i"
done < "$TMP/list" > "$TMP/idx"
[ -s "$TMP/idx" ] || { echo "build_candidates.sh: FLAGS.txt lists no candidate" >&2; exit 1; }
echo "building $(wc -l < "$TMP/idx") candidates, $JOBS at a time"
export ROOT TMP INNER
xargs -P "$JOBS" -n 1 sh -c '
  i=$1; line=$(cat "$TMP/c$i.line"); name=${line%%:*}; flags=${line#*:}
  W="$TMP/w$i"
  mkdir -p "$W" && cp -R "$ROOT/src" "$ROOT/build" "$W/" || exit 1
  NUNITS=32 BUILD_JOBS=$INNER NASMFLAGS="$flags" sh "$W/build/build.sh" > "$TMP/c$i.log" 2>&1 && [ -s "$W/dist/zeval.exe" ] && cp "$W/dist/zeval.exe" "$TMP/c$i.exe"
  rc=$?
  rm -rf "$W"
  echo "  built zeval_$name.exe (rc $rc)"
  exit 0
' sh < "$TMP/idx"
built=0; same=0; differ=0
while read -r i; do
  line=$(cat "$TMP/c$i.line"); name=${line%%:*}
  if [ ! -s "$TMP/c$i.exe" ]; then
    echo "build failed: $name   (last lines of the build log:)" >&2
    tail -n 15 "$TMP/c$i.log" >&2
    exit 1
  fi
  cp "$TMP/c$i.exe" "candidates/.zeval_$name.exe.new" && mv -f "candidates/.zeval_$name.exe.new" "candidates/zeval_$name.exe" || { echo "cannot write candidates/zeval_$name.exe" >&2; exit 1; }
  built=$((built + 1))
  if command -v sha256sum >/dev/null 2>&1; then
    sum=$(sha256sum "candidates/zeval_$name.exe" | cut -d' ' -f1)
    want=$(awk -v f="candidates/zeval_$name.exe" '$2 == f { print $1 }' SHA256SUMS.txt 2>/dev/null)
    if [ -z "$want" ]; then echo "  candidates/zeval_$name.exe  sha256 $(printf %.8s "$sum")...  (not listed in SHA256SUMS.txt)"
    elif [ "$sum" = "$want" ]; then echo "  candidates/zeval_$name.exe  matches SHA256SUMS.txt"; same=$((same + 1))
    else echo "  candidates/zeval_$name.exe  DIFFERS from SHA256SUMS.txt (another toolchain version or other flags)"; differ=$((differ + 1)); fi
  else
    echo "  candidates/zeval_$name.exe"
  fi
done < "$TMP/idx"
echo "done: $built candidate(s) built, $same identical to SHA256SUMS.txt, $differ different"
[ "$built" -gt 0 ] || { echo "build_candidates.sh: FLAGS.txt lists no candidate" >&2; exit 1; }
exit 0
