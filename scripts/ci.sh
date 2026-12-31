#!/usr/bin/env bash
# scripts/ci.sh [--part K/N]
#
# Every gate of npkbus: the Phase-0 seed, the proof gate, and one suite for each work package. What a suite checks is
# written at its top. --part 2/4 runs every fourth step, beginning with the second: several machines share the work.
#
# dbus-daemon is needed (package dbus): the tests start one of their own and never touch that of the session. NIKOS is needed too: where it is not installed, as on hosted runners,
# NPKBUS_ALLOW_NO_NIKOS=1 leaves the proofs out and says so; everything else runs.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

part=1 parts=1
if (( $# > 0 )); then
    [[ $# == 2 && "$1" == --part && "$2" =~ ^([1-9])/([1-9])$ ]] && (( BASH_REMATCH[1] <= BASH_REMATCH[2] )) || {
        echo "usage: scripts/ci.sh [--part K/N]" >&2
        exit 2
    }
    part="${BASH_REMATCH[1]}" parts="${BASH_REMATCH[2]}"
fi

has_nikos=0
if command -v "${IKOS_PP:-ikos-pp}" >/dev/null 2>&1 && command -v "${IKOS_ANALYZER:-ikos-analyzer}" >/dev/null 2>&1; then
    has_nikos=1
elif [[ "${NPKBUS_ALLOW_NO_NIKOS:-0}" != "1" ]]; then
    echo "[ci] FAIL: ikos-pp / ikos-analyzer not found (set NPKBUS_ALLOW_NO_NIKOS=1 to do without the proofs)" >&2
    exit 1
fi

count=0 ran=0
step() { # label, command...
    count=$((count + 1))
    (( (count - 1) % parts == part - 1 )) || return 0
    echo "=== [$count] $1 ==="
    shift
    "$@"
    ran=$((ran + 1))
}

if (( has_nikos )); then
    step "Phase-0 seed (AT-BUS-01, 02)" bash scripts/verify_seed.sh --require-nikos
    step "the proof gate finds planted faults" python3 -B tests/nikos_gate.py
else
    step "Phase-0 seed (AT-BUS-01), without NIKOS" bash scripts/verify_seed.sh
fi
step "the blueprint and the code agree" python3 -B tests/check_npkbus_plan.py
step "WP-03 to WP-06, WP-24, WP-26 the wire format, written and read (AT-BUS-02 to 06, 22)" python3 -B tests/wp05_wire.py
step "WP-07 to WP-10, WP-17 a connection to a bus that Python plays (AT-BUS-07 to 10, 20)" python3 -B tests/wp09_connection.py
step "WP-09 a connection to a real dbus-daemon (AT-BUS-07, 09)" python3 -B tests/wp10_daemon.py
step "WP-11 roles, states, numbers and texts (AT-BUS-02, 11)" python3 -B tests/wp11_parts.py
step "WP-12, WP-13 the application as assistive technologies see it (AT-BUS-11 to 13, 22)" python3 -B tests/wp12_atspi.py
step "WP-13 the same with libatspi (AT-BUS-12)" python3 -B tests/wp13_libatspi.py
step "WP-14 to WP-20, WP-22, WP-29 everything else that a desktop has (AT-BUS-14 to 21, 23)" python3 -B tests/wp15_services.py
step "WP-18 the same with the real portal and IBus (AT-BUS-15, 23)" python3 -B tests/wp16_real.py
step "WP-25 what it costs (AT-BUS-13)" python3 -B tests/wp25_bench.py
step "WP-28 the README" python3 -B tests/wp28_readme.py

echo "[ci] $ran of $count steps passed (part $part/$parts)$( (( has_nikos )) || echo ', without the proofs')"
