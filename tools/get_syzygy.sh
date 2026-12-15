#!/bin/sh
# Downloads the Syzygy tables of 3 to 5 men (290 files, 939 MB) that the tablebase tests use, and checks every file against the
# SHA-256 list tests/syzygy345.sha256.  Files that are already there with the right checksum are kept, so a cached folder costs
# nothing; a file with another checksum is downloaded again.  Used by .github/workflows/ci.yml (Linux and Windows / Git Bash).
#
# usage:  sh tools/get_syzygy.sh DIR [BASE_URL]
#   BASE_URL default: https://tablebase.lichess.ovh/tables/standard   (the WDL files are BASE_URL/3-4-5-wdl/<name>, the DTZ files
#   BASE_URL/3-4-5-dtz/<name>)
# Exit code 0 = every file present and checked, 1 = a download failed or a checksum differs, 2 = usage / a tool is missing.
[ -n "$1" ] || { echo "usage: sh tools/get_syzygy.sh DIR [BASE_URL]" >&2; exit 2; }
DIR=$1
BASE=${2:-https://tablebase.lichess.ovh/tables/standard}
ROOT=$(cd "$(dirname "$0")/.." && pwd) || exit 2
LIST="$ROOT/tests/syzygy345.sha256"
[ -f "$LIST" ] || { echo "get_syzygy.sh: $LIST not found" >&2; exit 2; }
for t in curl sha256sum; do
  command -v "$t" >/dev/null 2>&1 || { echo "get_syzygy.sh: '$t' not found" >&2; exit 2; }
done
mkdir -p "$DIR" || exit 2
cd "$DIR" || exit 2
got=0; kept=0
while read -r sum name; do
  [ -n "$name" ] || continue
  case "$name" in
    *[!A-Za-z0-9.]*) echo "get_syzygy.sh: bad name in the list: $name" >&2; exit 2 ;;
  esac
  case "$name" in
    *.rtbw) url="$BASE/3-4-5-wdl/$name" ;;
    *.rtbz) url="$BASE/3-4-5-dtz/$name" ;;
    *) echo "get_syzygy.sh: neither a WDL nor a DTZ file: $name" >&2; exit 2 ;;
  esac
  if [ -f "$name" ] && [ "$(sha256sum "$name" | cut -d' ' -f1)" = "$sum" ]; then
    kept=$((kept + 1)); continue
  fi
  curl -fsSL --retry 5 --retry-delay 5 -o "$name.part" "$url" || { echo "get_syzygy.sh: download failed: $url" >&2; rm -f "$name.part"; exit 1; }
  if [ "$(sha256sum "$name.part" | cut -d' ' -f1)" != "$sum" ]; then
    echo "get_syzygy.sh: checksum differs: $name" >&2; rm -f "$name.part"; exit 1
  fi
  mv "$name.part" "$name"
  got=$((got + 1))
done < "$LIST"
n=$(grep -c . "$LIST")
echo "get_syzygy.sh: $n files in $DIR ($kept kept, $got downloaded), every checksum matches"
