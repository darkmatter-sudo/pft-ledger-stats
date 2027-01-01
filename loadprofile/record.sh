#!/usr/bin/env bash
# record.sh: recorded evidence runs for loadprofile/ (offline, no RPC; stdlib python3 + pytest + ruff).
# Usage (from any directory of the repo):
#   bash loadprofile/record.sh analysis      rebuild report/ in place, require a clean git tree, sha256 every
#                                            output, tampered-manifest control must exit 1 and write nothing
#   bash loadprofile/record.sh tests         loadprofile tests, full pytest suite, ruff, shellcheck
#   bash loadprofile/record.sh reprocheck    class-A reprocheck of loadprofile/report/REPORT.md
#   bash loadprofile/record.sh fresh-clone PIN
#                                            anonymous HTTPS clone of the public repo at PIN, rebuild into a
#                                            temp dir, cmp REPORT.md + every CSV with the committed copies,
#                                            tests and reprocheck inside the clone
# Prints one CHECK line per check and ends with "RESULT fails=N"; exit 0 only if N=0, 2 on usage/missing tool.
# Home directory, user and host names are replaced in all output (<home>, <user>, <host>).
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
stage="${1:-}"
case "$stage" in analysis | tests | reprocheck | fresh-clone) ;; *)
  sed -n '2,12p' "$0" >&2
  exit 2
  ;;
esac
for t in git python3 sha256sum cmp ruff shellcheck; do
  command -v "$t" >/dev/null || { echo "missing tool: $t" >&2; exit 2; }
done
python3 -c 'import pytest' 2>/dev/null || { echo "missing tool: pytest" >&2; exit 2; }

H_HOME="$HOME"
H_USER="$(id -un)"
H_HOST="$(hostname)"
red() { sed -e "s#$H_HOME#<home>#g" -e "s#\\b$H_USER\\b#<user>#g" -e "s#\\b$H_HOST\\b#<host>#g"; }
fails=0
check() { # <rc> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
x() { # run a command line, echo it and its output redacted, return its rc
  echo "\$ $*" | red
  eval "$*" 2>&1 | red
  local rc="${PIPESTATUS[0]}"
  echo "(exit $rc)"
  return "$rc"
}
scratch() { # new temp dir under ~/.cache (/tmp is noexec on hardened hosts)
  local parent="${XDG_CACHE_HOME:-$HOME/.cache}"
  mkdir -p "$parent" && mktemp -d "$parent/loadprofile-rec-XXXXXX"
}
CSVS="conflicts hourly_by_window hourly_pooled intervals overlaps quiet_windows spearman weekday_coverage windows"

if [ "$stage" = fresh-clone ]; then
  pin="${2:?usage: bash loadprofile/record.sh fresh-clone PIN}"
  T="$(scratch)" || exit 2
  trap 'rm -rf "$T"' EXIT
  cd "$T" || exit 2
else
  cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)" || exit 2
fi

echo "# loadprofile record: $stage"
echo "OS: $(grep -m1 "^PRETTY_NAME=" /etc/os-release | cut -d\" -f2) | python $(python3 -c 'import platform; print(platform.python_version())') | start $(date -u +%FT%TZ)"

case "$stage" in
analysis)
  echo "HEAD $(git rev-parse HEAD)"
  st="$(git status --porcelain --untracked-files=all -- loadprofile tests/test_loadprofile.py)"
  [ -z "$st" ]
  check $? "loadprofile/ and its tests have no uncommitted or untracked files"
  x python3 -I loadprofile/analyze_loadprofile.py analyze --manifest loadprofile/inputs.tsv --out loadprofile/report
  check $? "analyze exit 0"
  x git status --short --untracked-files=all loadprofile/report
  st="$(git status --porcelain --untracked-files=all loadprofile/report)"
  [ -z "$st" ]
  check $? "in-place rebuild leaves loadprofile/report byte-identical to HEAD (git status empty)"
  x "cd loadprofile && sha256sum inputs.tsv report/REPORT.md report/*.csv"
  x "wc -l loadprofile/report/*.csv"
  x "cat loadprofile/inputs.tsv"
  T="$(scratch)" || exit 2
  trap 'rm -rf "$T"' EXIT
  # control: flip one hex digit of the first input's sha256 in a manifest copy -> exit 1, nothing written
  awk -F'\t' 'BEGIN{OFS="\t"} NR==2{c=substr($3,1,1); $3=(c=="0"?"1":"0") substr($3,2)} {print}' \
    loadprofile/inputs.tsv >"$T/inputs-bad.tsv"
  cmp -s loadprofile/inputs.tsv "$T/inputs-bad.tsv"
  [ $? -eq 1 ]
  check $? "control manifest differs from inputs.tsv"
  x python3 -I loadprofile/analyze_loadprofile.py analyze --manifest "$T/inputs-bad.tsv" --out "$T/out"
  [ $? -eq 1 ]
  check $? "control: tampered manifest sha256 -> exit 1"
  msg="$(python3 -I loadprofile/analyze_loadprofile.py analyze --manifest "$T/inputs-bad.tsv" --out "$T/out" 2>&1)"
  printf '%s\n' "$msg" | grep -E 'sha256' >/dev/null
  check $? "control: failure reason names the sha256 mismatch"
  [ ! -e "$T/out" ]
  check $? "control: nothing written on failed verification"
  ;;
tests)
  echo "HEAD $(git rev-parse HEAD)"
  x python3 -m pytest -q -p no:cacheprovider tests/test_loadprofile.py
  check $? "loadprofile tests pass"
  out="$(python3 -m pytest -q -p no:cacheprovider 2>&1)"
  rc=$?
  echo "\$ python3 -m pytest -q -p no:cacheprovider   (full suite; last 3 lines)"
  printf '%s\n' "$out" | tail -n 3 | red
  echo "(exit $rc)"
  check "$rc" "full pytest suite passes"
  x ruff check --config loadprofile/ruff.toml loadprofile tests/test_loadprofile.py
  check $? "ruff check (loadprofile config)"
  x ruff format --check --config loadprofile/ruff.toml loadprofile tests/test_loadprofile.py
  check $? "ruff format --check"
  x shellcheck loadprofile/record.sh
  check $? "shellcheck record.sh"
  ;;
reprocheck)
  echo "HEAD $(git rev-parse HEAD)"
  x python3 -I reprocheck/check_repro.py --python python3 --only loadprofile/report/REPORT.md
  check $? "reprocheck class A loadprofile/report/REPORT.md PASS"
  ;;
fresh-clone)
  url="https://github.com/darkmatter-sudo/pft-ledger-stats.git"
  x GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$url" repo
  check $? "anonymous clone"
  cd repo || exit 2
  x git checkout -q "$pin"
  check $? "checkout PIN"
  [ "$(git rev-parse HEAD)" = "$(git rev-parse "$pin^{commit}" 2>/dev/null)" ] && [ ${#pin} -eq 40 ]
  check $? "HEAD == PIN ($pin)"
  x "git log -1 --format='%H %ad %an' --date=iso-strict"
  x "sha256sum loadprofile/analyze_loadprofile.py loadprofile/inputs.tsv loadprofile/record.sh tests/test_loadprofile.py"
  O="$(dirname "$PWD")/out"
  x python3 -I loadprofile/analyze_loadprofile.py analyze --manifest loadprofile/inputs.tsv --out "$O"
  check $? "analyze into a temp dir exit 0"
  for f in REPORT.md $(for c in $CSVS; do echo "$c.csv"; done); do
    echo "  sha256 committed loadprofile/report/$f $(sha256sum <"loadprofile/report/$f" | cut -d' ' -f1)"
    echo "  sha256 rebuilt   <tmp>/out/$f $(sha256sum <"$O/$f" | cut -d' ' -f1)"
    cmp "loadprofile/report/$f" "$O/$f" 2>&1 | red
    check "${PIPESTATUS[0]}" "$f byte-identical"
  done
  n="$(find "$O" -type f | wc -l)"
  [ "$n" -eq 10 ]
  check $? "rebuild wrote exactly REPORT.md + 9 CSVs (found $n files)"
  x python3 -m pytest -q -p no:cacheprovider tests/test_loadprofile.py
  check $? "loadprofile tests pass in the clone"
  x python3 -I reprocheck/check_repro.py --python python3 --only loadprofile/report/REPORT.md
  check $? "reprocheck class A PASS in the clone"
  ;;
esac

echo
echo "end $(date -u +%FT%TZ)"
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
