# croncalc — cron-expression parser + next-run evaluator

**Code Olympics Winter Championship 2026 — Precision lane.**

A five-field cron-expression parser and next-run evaluator in pure
Python (standard library only, no dependencies). The product is
correctness: every expression either fires at exactly the right minute
or is rejected with a precise error. It does not run jobs — it answers
one question exactly: *when does this schedule fire next?*

## Run it

```sh
python3 -m croncalc '0 0 29 2 *' --from 2027-01-01T00:00 -n 3
# 2028-02-29 00:00
# 2032-02-29 00:00
# 2036-02-29 00:00

python3 -m croncalc '*/15 9-17 * * MON-FRI' --from 2026-12-18T16:50 -n 3
python3 -m croncalc '0 0 13 * FRI' --from 2026-12-18T00:00
```

`--from` defaults to now; `-n` defaults to 5. Exit codes: `0` success,
`1` no fire time within the search horizon, `2` invalid expression or
arguments (message on stderr, never a traceback).

As a library:

```python
from datetime import datetime
from croncalc import parse

expr = parse("0 0 29 2 *")
expr.next_after(datetime(2027, 1, 1))        # 2028-02-29 00:00
expr.next_n(datetime(2027, 1, 1), 3)         # next three fire times
```

## Test it (one command)

```sh
python3 -m unittest
```

60 tests, standard library only, runs from a clean checkout with no
install step. The suite was written before the implementation and
defines the semantics below; it covers leap years (including the
2096 → 2104 non-leap-century gap), month lengths, the DOM/DOW rule,
Sunday as 0 and 7, steps, inverted ranges, names, boundary start
times, impossible expressions, year rollover, hostile inputs
(empty/malformed/huge), and sparse-expression timing.

## Semantics (stated plainly)

Fields: `minute hour day-of-month month day-of-week`, with wildcards
(`*`), lists (`1,15`), ranges (`9-17`), steps (`*/15`, `1-30/2`,
`5/20`), and month/weekday names (`JAN`-`DEC`, `SUN`-`SAT`).

1. **Boundary:** the next run is *strictly after* the start time.
   Starting exactly on a fire minute returns the following fire time.
   Seconds in the start time round up to the next whole minute.
2. **Day-of-month / day-of-week:** when both are restricted, the
   schedule fires on *either* match (standard Vixie-cron OR semantics —
   `0 0 13 * FRI` fires on the 13th *and* on every Friday). When one
   is `*`, the other alone governs.
3. **Sunday** is both `0` and `7`; ranges like `5-7` (Fri–Sun) work.
4. **Steps:** `*/n`, `a-b/n`, and `a/n` where `a/n` means `a-max/n`.
   Step `0` and negative steps are errors, never clamped.
5. **Ranges:** inverted ranges (`5-1`, `FRI-MON`) are errors; ranges
   never wrap silently. Names are case-insensitive and work in ranges
   and lists (`MON-FRI`, `jan,jul`); unknown names are errors.
6. **Impossible expressions** (`0 0 31 2 *`) are searched up to a
   horizon of 8 years + 1 day past the start — enough to cover the
   longest possible Feb-29 gap — then reported as "no fire time within
   horizon". The search never loops forever.
7. **Errors:** every invalid expression fails with the field name, the
   offending token and the reason, e.g.
   `minute field: token '99': value 99 out of range 0-59`.
   No partial parses, no silent wrong answers.
8. **Performance:** field-wise candidate jumping (month → day → hour →
   minute), never minute-by-minute crawling. `0 0 29 2 *` from 2027
   resolves in well under a millisecond of search.

Deliberate limits (documented, enforced with clear errors):
expressions over 1000 characters, fields with over 100 list items, and
numbers over 10 digits are rejected rather than parsed; `-n` accepts
1–10000. Quartz-style extensions (`?`, `L`, `W`, `#`), `@daily`
aliases and a seconds field are **not** supported and are rejected
with an error naming the field and token. Times are naive local
wall-clock; a timezone-aware start is evaluated on its wall-clock
fields with the tzinfo reattached (no DST transition arithmetic).

## How AI tools were used

Built during the Code Olympics window (Dec 18–21, 2026) with AI
assistance (Muse, by Meta): the semantics above were locked by the
author before kickoff, the trap-list test suite was written first with
AI help, then the parser/evaluator, CLI and this README. Every claim
in this README is covered by a test in `tests/`. The author reviewed
the semantics decisions (boundary, DOM/DOW OR, Sunday 0/7, horizon)
and can explain each one.
