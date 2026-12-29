#!/usr/bin/env bash
# mutants.sh: prove that reprocheck (and so the CI reprocheck job) catches the three failure modes it guards.
# Usage: bash reprocheck/mutants.sh REV [--base]
#   REV     commit to test; it is cloned from this checkout into a throwaway dir under ~/.cache
#   --base  only the relative-python case, expecting the pre-fix BUILD_FAIL (exit 127) at a base commit
# Cases (each on a fresh copy of REV's tree; rebuilds limited with --only to keep the run short):
#   control        no mutation                                   -> txmix PASS, exit 0
#   M1 deleted-row  txsig/REPORT.md row removed from manifest.tsv -> txsig UNKNOWN, open=1, exit 1
#   M2 flipped-byte one byte of txmix/report/REPORT.md changed    -> txmix DRIFT, exit 1
#   M3 relative-python  --python <relative venv path>            -> txmix PASS, exit 0 (base: BUILD_FAIL 127)
#   M3b missing-python  --python <relative path that is absent>  -> exit 2 with a clear message
# Environment: PY = interpreter for the analyzers (default: .venv/bin/python of this checkout).
# Printed paths: the clone as <tmp>, $PY as $PY, $HOME as ~. Ends RESULT fails=N; exit 1 when N > 0.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 2
rev="${1:?usage: bash reprocheck/mutants.sh REV [--base]}"
base=0
[ "${2:-}" = "--base" ] && base=1
PY="${PY:-$PWD/.venv/bin/python}"
export TZ=UTC LC_ALL=C.UTF-8
src="$PWD"
T="$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/reprocheck-mutants-XXXXXX")"
trap 'rm -rf "$T"' EXIT
red() { sed "s#$T#<tmp>#g; s#$PY#\$PY#g; s#$src#.#g; s#$HOME#~#g"; }
fails=0
sha="$(git rev-parse "$rev^{commit}")" || exit 2

fresh() { # fresh copy of REV's tree in $T/w (git clone of this checkout, so ls-files works)
  rm -rf "$T/w"
  git clone -q --no-local --no-checkout "$src" "$T/w" && git -C "$T/w" -c advice.detachedHead=false checkout -q "$sha"
}
check() { # NAME WANT_RC WANT_REGEX ARGS... : run the checker in $T/w, compare exit code and one output line
  local name=$1 want_rc=$2 want_re=$3; shift 3
  echo; echo "== $name"
  echo "\$ python3 -I reprocheck/check_repro.py --work-parent <tmp> $*" | red
  out="$(cd "$T/w" && python3 -I reprocheck/check_repro.py --work-parent "$T" "$@" 2>&1)"
  local rc=$?
  printf '%s\n' "$out" | red | sed 's/^/  /'
  echo "  (exit $rc)"
  if [ "$rc" = "$want_rc" ] && printf '%s\n' "$out" | grep -E "$want_re" >/dev/null; then  # no -q: an early exit would SIGPIPE printf (pipefail)
    echo "CHECK ok   $name: exit $rc and /$want_re/"
  else
    echo "CHECK FAIL $name: want exit $want_rc and /$want_re/, got exit $rc"; fails=$((fails + 1))
  fi
}

echo "reprocheck mutants - $(date -u +%FT%TZ)"
echo "REV $sha$([ "$base" = 1 ] && echo ' (--base)')"
echo "mutants.sh sha256 $(sha256sum reprocheck/mutants.sh | cut -d' ' -f1) (from HEAD $(git rev-parse HEAD))"
echo "PY: python $("$PY" -c 'import platform; print(platform.python_version())')"
fresh || exit 2
echo "check_repro.py at REV sha256 $(sha256sum "$T/w/reprocheck/check_repro.py" | cut -d' ' -f1)"
ln -s "$(dirname "$(dirname "$PY")")" "$T/w/venv-rel"
echo "relative interpreter: venv-rel/bin/python (venv-rel = untracked symlink to the venv of \$PY inside the copy)"

if [ "$base" = 1 ]; then
  check "M3 relative-python at base" 1 'BUILD_FAIL +A +txmix/report/REPORT.md .*exit 127' \
    --python venv-rel/bin/python --only txmix/report/REPORT.md
else
  check "control" 0 '^PASS +A +txmix/report/REPORT.md ' --python "$PY" --only txmix/report/REPORT.md
  # M1: drop the txsig row; UNKNOWN rows are reported even with --only
  grep -v -P '^txsig/REPORT\.md\t' "$T/w/reprocheck/manifest.tsv" > "$T/m" && mv "$T/m" "$T/w/reprocheck/manifest.tsv"
  echo; echo "M1 mutation: manifest rows $(($(grep -c . "$T/w/reprocheck/manifest.tsv") - 1)) (txsig/REPORT.md row removed)"
  check "M1 deleted-row" 1 '^UNKNOWN +\? +txsig/REPORT\.md .*no manifest row' --python "$PY" --only txmix/report/REPORT.md
  check "M1 deleted-row summary" 1 'SUMMARY reports=[0-9]+ A_pass=1 B_ok=0 open=1 \(UNKNOWN=1\)' \
    --python "$PY" --only txmix/report/REPORT.md
  fresh || exit 2
  ln -s "$(dirname "$(dirname "$PY")")" "$T/w/venv-rel"
  # M2: change exactly one byte of a class-A report (first digit after "- " on the first such line)
  f="$T/w/txmix/report/REPORT.md"
  "$PY" - "$f" <<'EOF'
import re, sys
p = sys.argv[1]
b = bytearray(open(p, "rb").read())
i = re.search(rb"\d", b).start()
old = chr(b[i]); b[i] = ord("7") if b[i] != ord("7") else ord("8")
open(p, "wb").write(bytes(b))
print(f"M2 mutation: byte offset {i}: {old!r} -> {chr(b[i])!r}")
EOF
  echo "  git diff --stat: $(git -C "$T/w" diff --stat | tail -1)"
  check "M2 flipped-byte" 1 '^DRIFT +A +txmix/report/REPORT\.md .*first differing line' \
    --python "$PY" --only txmix/report/REPORT.md
  git -C "$T/w" checkout -q -- txmix/report/REPORT.md
  check "M3 relative-python" 0 '^PASS +A +txmix/report/REPORT\.md ' --python venv-rel/bin/python --only txmix/report/REPORT.md
  check "M3b missing-python" 2 'check_repro: --python venv-gone/bin/python: no such file' \
    --python venv-gone/bin/python --only txmix/report/REPORT.md
fi
echo; echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
