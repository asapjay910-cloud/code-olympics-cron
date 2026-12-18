"""croncalc — a precision cron-expression parser and next-run evaluator.

Five-field cron expressions: ``minute hour day-of-month month day-of-week``.

Locked semantics (stated plainly, tested in tests/test_croncalc.py):

* **Boundary:** the next run is *strictly after* the start time. Starting
  exactly on a fire minute returns the following fire time.
* **DOM/DOW:** when both day-of-month and day-of-week are restricted, the
  expression fires on *either* match (standard Vixie-cron OR semantics).
  When one is ``*``, the other alone governs.
* **Sunday** is both 0 and 7; ranges like ``5-7`` (Fri-Sun) work.
* **Steps:** ``*/n``, ``a-b/n`` and ``a/n`` (``a/n`` means ``a-max/n``).
  Step 0 and negative steps are errors, never clamped.
* **Ranges:** inverted ranges (``5-1``) are errors; no silent wrap.
  Month/weekday names (JAN-DEC, SUN-SAT) are case-insensitive and may be
  used in ranges and lists; unknown names are errors.
* **Impossible expressions** (``0 0 31 2 *``) are searched up to a horizon
  of 8 years + 1 day past the start (covers the longest Feb-29 gap,
  2096 -> 2104 across a non-leap century year), then reported with
  :class:`NoFireTimeError`. The search never loops forever.
* **Errors:** every invalid expression raises :class:`CronError` naming
  the field, the offending token and the reason. No partial parses, no
  silent wrong answers.
* **Performance:** field-wise candidate jumping (month -> day -> hour ->
  minute), never minute-by-minute crawling across years.

Hostile-input limits (documented, enforced): expressions longer than
1000 characters, fields with more than 100 list items, and numeric
tokens longer than 10 digits are rejected with a clear error instead of
being parsed. ``next_n`` accepts counts from 1 to 10000.

Times are naive local wall-clock datetimes. A timezone-aware start is
accepted and evaluated on its wall-clock fields, with the same tzinfo
reattached to results; DST transition arithmetic is out of scope.
"""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta

__all__ = ["CronError", "NoFireTimeError", "CronExpression", "parse"]

MAX_EXPRESSION_LENGTH = 1000
MAX_LIST_ITEMS = 100
MAX_NUMBER_DIGITS = 10
MAX_NEXT_N = 10000
HORIZON_YEARS = 8

_MONTH_NAMES = {
    name: i + 1
    for i, name in enumerate(
        ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
         "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    )
}
_WEEKDAY_NAMES = {
    name: i
    for i, name in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"])
}


class CronError(ValueError):
    """An invalid cron expression. Carries field, token and reason."""

    def __init__(self, field: str, token: str, reason: str):
        self.field = field
        self.token = token
        self.reason = reason
        super().__init__(f"{field} field: token {token!r}: {reason}")


class NoFireTimeError(CronError):
    """The expression has no fire time within the search horizon."""

    def __init__(self, expression: str):
        self.expression = expression
        ValueError.__init__(
            self,
            f"expression {expression!r}: no fire time within "
            f"{HORIZON_YEARS} years + 1 day of the start time "
            f"(impossible or too-sparse schedule)",
        )
        self.field = "expression"
        self.token = expression
        self.reason = "no fire time within horizon"


class _FieldSpec:
    def __init__(self, name, minimum, maximum, names=None):
        self.name = name
        self.minimum = minimum
        self.maximum = maximum
        self.names = names or {}


_FIELD_SPECS = [
    _FieldSpec("minute", 0, 59),
    _FieldSpec("hour", 0, 23),
    _FieldSpec("day-of-month", 1, 31),
    _FieldSpec("month", 1, 12, _MONTH_NAMES),
    # Day-of-week maximum is 7 so Sunday can be written 0 or 7 and
    # ranges like 5-7 work; 7 is normalised to 0 after expansion.
    _FieldSpec("day-of-week", 0, 7, _WEEKDAY_NAMES),
]


def _parse_value(text: str, spec: _FieldSpec, token: str) -> int:
    """Parse one endpoint: a number or (where allowed) a name."""
    if not text:
        raise CronError(spec.name, token, "missing value")
    if text.isalpha():
        value = spec.names.get(text.upper())
        if value is None:
            if spec.names:
                raise CronError(
                    spec.name, token,
                    f"unknown name {text!r} (expected one of "
                    f"{', '.join(spec.names)})",
                )
            raise CronError(
                spec.name, token, f"names are not allowed here: {text!r}"
            )
        return value
    if not text.isdigit():
        raise CronError(spec.name, token, f"invalid value {text!r}")
    if len(text) > MAX_NUMBER_DIGITS:
        raise CronError(
            spec.name, token,
            f"number {text[:12]!r}... is too large "
            f"(limit {MAX_NUMBER_DIGITS} digits)",
        )
    value = int(text)
    if not spec.minimum <= value <= spec.maximum:
        raise CronError(
            spec.name, token,
            f"value {value} out of range {spec.minimum}-{spec.maximum}",
        )
    return value


def _parse_item(item: str, spec: _FieldSpec) -> set[int]:
    """Parse one list item: *, a, a-b, each optionally with /step."""
    if not item:
        raise CronError(spec.name, item, "empty list item")
    base, slash, step_text = item.partition("/")
    if slash:
        if "/" in step_text:
            raise CronError(spec.name, item, "more than one '/' in item")
        if not step_text.isdigit():
            raise CronError(
                spec.name, item,
                f"invalid step {step_text!r} (step must be a positive integer)",
            )
        if len(step_text) > MAX_NUMBER_DIGITS:
            raise CronError(spec.name, item, "step is too large")
        step = int(step_text)
        if step == 0:
            raise CronError(spec.name, item, "step must not be 0")
    else:
        step = 1

    if base == "*":
        low, high = spec.minimum, spec.maximum
    elif "-" in base:
        low_text, _, high_text = base.partition("-")
        if "-" in high_text:
            raise CronError(spec.name, item, "more than one '-' in range")
        low = _parse_value(low_text, spec, item)
        high = _parse_value(high_text, spec, item)
        if low > high:
            raise CronError(
                spec.name, item,
                f"inverted range {base!r} ({low} > {high}); "
                f"ranges do not wrap",
            )
    else:
        low = _parse_value(base, spec, item)
        # a/n means a-max/n; a bare a means just a.
        high = spec.maximum if slash else low

    return set(range(low, high + 1, step))


def _parse_field(text: str, spec: _FieldSpec) -> frozenset[int]:
    items = text.split(",")
    if len(items) > MAX_LIST_ITEMS:
        raise CronError(
            spec.name, text[:40] + "...",
            f"too many list items ({len(items)} > {MAX_LIST_ITEMS})",
        )
    values: set[int] = set()
    for item in items:
        values |= _parse_item(item, spec)
    if spec.name == "day-of-week":
        values = {0 if v == 7 else v for v in values}
    return frozenset(values)


class CronExpression:
    """A parsed, validated cron expression."""

    def __init__(self, expression: str):
        if not isinstance(expression, str):
            raise CronError(
                "expression", repr(expression),
                f"expression must be a string, got {type(expression).__name__}",
            )
        if len(expression) > MAX_EXPRESSION_LENGTH:
            raise CronError(
                "expression", expression[:40] + "...",
                f"expression too long ({len(expression)} > "
                f"{MAX_EXPRESSION_LENGTH} characters)",
            )
        fields = expression.split()
        if len(fields) != 5:
            raise CronError(
                "expression", expression,
                f"expected 5 fields (minute hour day-of-month month "
                f"day-of-week), got {len(fields)}",
            )
        self.expression = " ".join(fields)
        parsed = [
            _parse_field(text, spec)
            for text, spec in zip(fields, _FIELD_SPECS)
        ]
        (self.minutes, self.hours, self.days_of_month,
         self.months, self.days_of_week) = parsed
        self.dom_restricted = fields[2] != "*"
        self.dow_restricted = fields[4] != "*"

    def __repr__(self) -> str:
        return f"CronExpression({self.expression!r})"

    def _day_matches(self, candidate: datetime) -> bool:
        dom_match = candidate.day in self.days_of_month
        # Python: Monday=0..Sunday=6. Cron: Sunday=0..Saturday=6.
        cron_dow = (candidate.weekday() + 1) % 7
        dow_match = cron_dow in self.days_of_week
        if self.dom_restricted and self.dow_restricted:
            return dom_match or dow_match
        if self.dom_restricted:
            return dom_match
        if self.dow_restricted:
            return dow_match
        return True

    def next_after(self, start: datetime) -> datetime:
        """First fire time strictly after ``start``.

        Raises :class:`NoFireTimeError` if none exists within
        8 years + 1 day of ``start``.
        """
        if not isinstance(start, datetime):
            raise ValueError(
                f"start must be a datetime, got {type(start).__name__}"
            )
        tzinfo = start.tzinfo
        naive = start.replace(tzinfo=None)
        # Strictly after: earliest candidate is the next whole minute.
        candidate = naive.replace(second=0, microsecond=0) + timedelta(minutes=1)
        try:
            limit = naive.replace(year=naive.year + HORIZON_YEARS)
        except ValueError:  # Feb 29 -> Feb 28 in the horizon year
            limit = naive.replace(year=naive.year + HORIZON_YEARS, day=28)
        limit += timedelta(days=1)

        # Field-wise jumping; the iteration cap is a belt-and-braces
        # guard on top of the horizon (worst real case is ~3k day-steps
        # for an impossible February expression, far below this).
        for _ in range(200_000):
            if candidate > limit:
                raise NoFireTimeError(self.expression)
            if candidate.month not in self.months:
                candidate = _first_of_next_month(candidate)
                continue
            if not self._day_matches(candidate):
                candidate = (candidate + timedelta(days=1)).replace(
                    hour=0, minute=0
                )
                continue
            if candidate.hour not in self.hours:
                later = [h for h in self.hours if h > candidate.hour]
                if later:
                    candidate = candidate.replace(hour=min(later), minute=0)
                else:
                    candidate = (candidate + timedelta(days=1)).replace(
                        hour=0, minute=0
                    )
                continue
            if candidate.minute not in self.minutes:
                later = [m for m in self.minutes if m > candidate.minute]
                if later:
                    candidate = candidate.replace(minute=min(later))
                else:
                    candidate = (candidate + timedelta(hours=1)).replace(minute=0)
                continue
            return candidate.replace(tzinfo=tzinfo)
        raise NoFireTimeError(self.expression)

    def next_n(self, start: datetime, count: int) -> list[datetime]:
        """The next ``count`` fire times strictly after ``start``."""
        if isinstance(count, bool) or not isinstance(count, int):
            raise ValueError(f"count must be an integer, got {count!r}")
        if not 1 <= count <= MAX_NEXT_N:
            raise ValueError(
                f"count must be between 1 and {MAX_NEXT_N}, got {count}"
            )
        runs = []
        cursor = start
        for _ in range(count):
            cursor = self.next_after(cursor)
            runs.append(cursor)
        return runs


def _first_of_next_month(candidate: datetime) -> datetime:
    year, month = candidate.year, candidate.month
    if month == 12:
        year, month = year + 1, 1
    else:
        month += 1
    # calendar.monthrange is referenced to keep month-length knowledge
    # in one obvious place; the 1st exists in every month by definition.
    assert calendar.monthrange(year, month)[1] >= 28
    return candidate.replace(year=year, month=month, day=1, hour=0, minute=0)


def parse(expression: str) -> CronExpression:
    """Parse and validate a 5-field cron expression."""
    return CronExpression(expression)


def main(argv=None) -> int:
    """CLI: croncalc '<expression>' [--from ISO-TIME] [-n COUNT].

    Exit codes: 0 success, 1 no fire time within horizon,
    2 invalid expression / arguments. Errors go to stderr, never a
    traceback.
    """
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        prog="croncalc",
        description="Next fire times for a 5-field cron expression "
                    "(minute hour day-of-month month day-of-week). "
                    "Next run is strictly after the start time.",
    )
    parser.add_argument("expression", help="e.g. '0 0 29 2 *'")
    parser.add_argument(
        "--from", dest="start", default=None, metavar="ISO-TIME",
        help="start time, e.g. 2027-01-01T00:00 (default: now)",
    )
    parser.add_argument(
        "-n", "--count", type=int, default=5,
        help=f"number of runs to print, 1-{MAX_NEXT_N} (default: 5)",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse already printed usage/help
        return int(exc.code or 0)

    if args.start is None:
        start = datetime.now()
    else:
        text = args.start.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            start = datetime.fromisoformat(text)
        except ValueError:
            print(
                f"error: --from {args.start!r} is not an ISO date/time "
                f"(try 2027-01-01T00:00)",
                file=sys.stderr,
            )
            return 2

    try:
        expression = parse(args.expression)
        runs = expression.next_n(start, args.count)
    except NoFireTimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (CronError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    for run in runs:
        print(run.strftime("%Y-%m-%d %H:%M"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
