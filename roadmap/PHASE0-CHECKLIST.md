Model: Neon
Date: 2026-12-27

# `shaglama/npkbus` Phase-0 Bootstrap Checklist

- **Upstream Repository**: `https://github.com/shaglama/npkbus` (skeleton commit `b0e6b5c83e2b25486e84cbc32333d05f9b0a09bd`)
- **Ecosystem Build Tier**: `Tier 1` (Linux-only)
- **Scope**: `28` Work Packages | `12` Frozen Interface Ports | `22` Acceptance Gates

## Included Blueprints
- `research/NPKBUS-MASTER-BLUEPRINT.md`

## Phase-0 Seeds

Each seed compiles with `npkc --extra-picky=no-wildx`, links and exits `0` at `-O0` and `-O2`. A NIKOS pass covers the calls the seed's harness makes with its fixed arguments; it does not cover every input or Nitpick's own traps (`IntOverflow`, `ShiftRange`, ...). See the header of `scripts/verify_seed.sh`.

- `src/seed/npkbus_seed.npk`: NIKOS `0` errors, `0` warnings (`186` checks: `70` `Ok`, `116` `Unreachable`)

## Quick Verification Command
```bash
./scripts/verify_seed.sh                  # skips NIKOS, out loud, when it is not installed
./scripts/verify_seed.sh --require-nikos  # CI and before landing
```
