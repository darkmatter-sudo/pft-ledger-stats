#!/usr/bin/env bash
# record.sh: one recorded reprocheck run for the published logs. Run from anywhere inside the checkout.
# Usage: bash reprocheck/record.sh LABEL [--full]
#   LABEL   name printed in the header and the last line (e.g. 01-baseline)
#   --full  also run pytest (the whole suite: testpaths in pyproject.toml), the vlatency analyzer-part rebuild (class B row), ruff check, the
#           shell linter on reprocheck/*.sh and pft-pubscan on HEAD
# Environment:
#   PY       interpreter with matplotlib for the analyzers (default: .venv/bin/python of this checkout)
#   PUBSCAN  pft-pubscan executable (default: pft-pubscan on PATH), from darkmatter-sudo/postfiat-validator-installer
# Offline: every rebuild runs under `unshare -rn` (--no-net require). Writes the status TSV/Markdown to
# logs/reprocheck/LABEL-status.{tsv,md}. Printed paths are repo-relative, the interpreter is shown as $PY and
# $HOME as ~.
# Exit: the checker's exit code, or 1 when any --full step fails.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 2
label="${1:?usage: bash reprocheck/record.sh LABEL [--full]}"; shift
full=0
while [ $# -gt 0 ]; do
  case "$1" in
    --full) full=1; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
PY="${PY:-$PWD/.venv/bin/python}"
PUBSCAN="${PUBSCAN:-pft-pubscan}"
export TZ=UTC LC_ALL=C.UTF-8
mkdir -p logs/reprocheck
# the echoed command shows the checkout as "." and $HOME as "~" (no local path or user name in published logs)
step() {
  local shown="$*"; shown="${shown//$PY/\$PY}"; shown="${shown//$PWD/.}"; shown="${shown//$HOME/\~}"
  echo; echo "\$ $shown"; "$@"; local rc=$?; echo "(exit $rc)"; return "$rc"
}

echo "reprocheck run $label - $(date -u +%FT%TZ)"
echo "HEAD $(git rev-parse HEAD)"
echo "  working tree: $(git status --porcelain | wc -l) changed/untracked path(s)"; git status --porcelain | sed 's/^/    /'
echo "PY: python $("$PY" -c 'import platform; print(platform.python_version())') | matplotlib $("$PY" -c 'import matplotlib; print(matplotlib.__version__)') | $(ruff --version) | $(shellcheck --version | sed -n 's/^version: /shellcheck /p')"
echo "tracked REPORT.md files: $(git ls-files | grep -c -E '(^|/)REPORT\.md$') | manifest rows: $(($(grep -c . reprocheck/manifest.tsv) - 1))"
sha256sum reprocheck/check_repro.py reprocheck/manifest.tsv reprocheck/record.sh | sed 's/^/  /'

step python3 -I reprocheck/check_repro.py --python "$PY" --no-net require \
  --tsv "logs/reprocheck/$label-status.tsv" --md "logs/reprocheck/$label-status.md"
rc=$?

if [ "$full" = 1 ]; then
  bt="$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/reprocheck-pytest-XXXXXX")"
  echo; echo "\$ \$PY -m pytest -q -p no:cacheprovider -rs --basetemp <tmp>"
  # the checkout path is replaced before $HOME, or a checkout under $HOME would print as ~/<path>
  "$PY" -m pytest -q -p no:cacheprovider -rs --basetemp "$bt/t" 2>&1 | sed "s#$bt#<tmp>#g; s#$PWD#.#g; s#$HOME#~#g"
  prc=${PIPESTATUS[0]}; echo "(exit $prc)"; [ "$prc" = 0 ] || rc=1
  rm -rf "$bt"
  # vlatency (class B): lines 1-32 of its REPORT.md were prepended by hand; the analyzer part must still rebuild
  vt="$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/reprocheck-vlatency-XXXXXX")"
  echo; echo "\$ zcat vlatency/data/vl.jsonl.gz > <tmp>/vl.jsonl; unshare -rn \$PY vlatency/analyze_vlatency.py <tmp>/vl.jsonl --report <tmp>/out --charts --title \"vlatency report: 7h window on <redacted-host>\"; tail -n +33 vlatency/report/REPORT.md | cmp - <tmp>/out/REPORT.md"
  zcat vlatency/data/vl.jsonl.gz > "$vt/vl.jsonl"
  echo "unpacked vl.jsonl sha256 $(sha256sum < "$vt/vl.jsonl" | cut -d' ' -f1) lines $(wc -l < "$vt/vl.jsonl")"
  MPLCONFIGDIR="$vt/mpl" unshare -rn "$PY" vlatency/analyze_vlatency.py "$vt/vl.jsonl" --report "$vt/out" --charts \
    --title "vlatency report: 7h window on <redacted-host>" > /dev/null 2>&1
  prc=$?
  if [ "$prc" = 0 ] && tail -n +33 vlatency/report/REPORT.md | cmp - "$vt/out/REPORT.md"; then
    echo "vlatency/report/REPORT.md lines 33-$(wc -l < vlatency/report/REPORT.md) byte-identical to the analyzer output"
    echo "(exit 0)"
  else
    echo "vlatency analyzer part DIFFERS or analyzer failed (analyzer exit $prc)"; echo "(exit 1)"; rc=1
  fi
  rm -rf "$vt"
  step ruff check --no-cache reprocheck || rc=1
  step shellcheck reprocheck/record.sh reprocheck/fresh-clone.sh reprocheck/rewardflow-local.sh || rc=1
  echo; echo "pft-pubscan sha256 $(sha256sum "$(command -v "$PUBSCAN")" | cut -d' ' -f1)"
  echo "\$ pft-pubscan --summary tree --repo . --rev HEAD"
  "$PUBSCAN" --summary tree --repo . --rev HEAD; prc=$?; echo "(exit $prc)"; [ "$prc" = 0 ] || rc=1
fi
echo; echo "RECORD $label exit $rc"
exit "$rc"
