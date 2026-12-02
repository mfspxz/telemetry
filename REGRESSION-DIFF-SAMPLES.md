# Lane Q — regression-diff wiring: before / after samples

`checkpoint.py` now computes the dashboard's Regressions line
deterministically (`compute_regressions`) over a named, closed metric
list: every section item's num decrease, any denominator change,
`ledger_lines` decrease, `registry_total` decrease, `cli_build`
ok→not-ok. `disk_free` is deliberately excluded (resource level,
already reported as Storage change). Items whose num counts a bad
thing are named explicitly in `INVERTED_ITEMS` (closed list, added
by name, never inferred from label text).

Unit suite: `test_checkpoint_regressions.py`, 7/7 — includes planted
regressions (num drop, denominator change, ledger shrink, cli_build
flip, inverted-item increase) all named with before/after values.

## Before (dashboard-20261201T230819Z.md)

```
- Regressions: UNKNOWN (no automated regression diff wired)
```

## First production run (dashboard-20261201T232135Z.md) — defect caught

```
- Regressions: 1 — OPERATION SUN EATER / Requirements UNKNOWN: 193->159 (of 225)
```

The direction-blind first cut flagged a fall in UNKNOWN requirements
(an improvement, tranche-2 reconciliation) as a regression. Repaired
at the producer (explicit `INVERTED_ITEMS`), never by editing the
dashboard — per the contract-drift rule: fix the producer, not the
verifier/output.

## After (dashboard-20261202T010520Z.md, production)

```
- Regressions: none (53 metrics compared vs 20261201T235839Z)
```

Verification grade: self-verified (unit suite + production output).
A14 independent gate has not yet run on this lane.
