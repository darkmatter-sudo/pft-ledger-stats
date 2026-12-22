#!/usr/bin/env bash
# Runs inside the throwaway rust:1.95.0-bookworm container started by review-run.sh, as the calling user.
# Usage: inner.sh SCRATCH PHASE   PHASE = lean | rust | model
#   lean   steps 2-3: regenerate.sh, lake exe cache get, lake build --wfail (wall + peak RSS), altered_copies.py
#   rust   step 4: build the Rust differential example in the scratch head clone (never pushed)
#   model  step 4: build the Lean model evaluator (bundle leanmodel/, model sources read in place)
set -uo pipefail
SCR=$1 PHASE=$2 B=/b
ELAN_COMMIT=36ddaff586712bd1b667caf5ee2a55137eb5a89a   # leanprover/elan tag v4.5.0
ELAN_SHA=a620ff1641616222c8d37c54845492004bb84d6877cdbc944dd65c1aa685bf53
export HOME=$SCR/home CARGO_HOME=$SCR/cargo RUSTUP_HOME=$SCR/rustup CARGO_TARGET_DIR=$SCR/target
export AENEAS_TOOLS=$SCR/aeneas-tools PATH=$SCR/home/.elan/bin:$SCR/cargo/bin:$PATH
mkdir -p "$HOME"
[ -d "$CARGO_HOME/bin" ] || cp -a /usr/local/cargo/. "$CARGO_HOME/"
[ -d "$RUSTUP_HOME/toolchains" ] || cp -a /usr/local/rustup/. "$RUSTUP_HOME/"
if ! command -v elan >/dev/null; then
  curl -fsSL --retry 3 -o "$SCR/elan-init.sh" "https://raw.githubusercontent.com/leanprover/elan/$ELAN_COMMIT/elan-init.sh"
  echo "$ELAN_SHA  $SCR/elan-init.sh" | sha256sum -c - || exit 3
  sh "$SCR/elan-init.sh" -y --no-modify-path --default-toolchain none >/dev/null 2>&1 || exit 3
fi
echo "inner $PHASE: $(rustc --version 2>/dev/null), elan $(elan --version 2>/dev/null | awk '{print $2}')"
P=$SCR/head/formal/lean-extraction/fee-schedule-v1
case $PHASE in
  lean)
    cd "$P" || exit 3
    echo "== regenerate.sh"
    ./regenerate.sh 2>&1 | grep -vE '^\s*(Compiling|Checking|Downloaded|Downloading|Updating|Locking|Adding|Fresh) '
    echo "STEP regenerate rc=${PIPESTATUS[0]}"
    echo "== lake exe cache get"
    lake exe cache get 2>&1 | grep -vE '^[✔⣿]|^\s*$' | tail -5
    echo "STEP cache rc=${PIPESTATUS[0]}"
    echo "== lake build --wfail"
    python3 -I "$B/peakmem_run.py" lake build --wfail > "$SCR/lake-build.out" 2>&1
    rc=$?
    grep -vE '^[✔⣿]|^⚠ \[[0-9]+/[0-9]+\] (Built|Replayed) (Mathlib|Aesop|Batteries|Qq|Plausible|ProofWidgets|LeanSearchClient|ImportGraph|Aeneas)' "$SCR/lake-build.out" | tail -25
    echo "STEP build rc=$rc"
    echo "== altered_copies.py"
    python3 -I "$B/peakmem_run.py" python3 altered_copies.py
    echo "STEP altered rc=$?"
    ;;
  rust)
    cd "$SCR/head" || exit 3
    mkdir -p crates/execution/examples && cp "$B/fee_diff.rs" crates/execution/examples/fee_diff.rs
    cargo build --locked --release -p postfiat-execution --example fee_diff 2>&1 | grep -vE '^\s*(Compiling|Downloaded|Downloading) '
    echo "STEP rustbuild rc=${PIPESTATUS[0]}"
    ;;
  model)
    rm -rf "$SCR/leanmodel" && cp -r "$B/leanmodel" "$SCR/leanmodel" && cd "$SCR/leanmodel" || exit 3
    lake build 2>&1 | tail -4
    echo "STEP modelbuild rc=${PIPESTATUS[0]}"
    ;;
  *) echo "unknown phase $PHASE"; exit 2 ;;
esac
