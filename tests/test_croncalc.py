"""Trap-list tests for the Code Olympics Precision cron parser.

Written before the implementation; these tests define "correct".
Locked semantics (see README):
  * next run is strictly after the start time
  * DOM/DOW: OR when both restricted, single restricted field governs
    when the other is '*'
  * Sunday is both 0 and 7
  * steps */n, a-b/n, a/n (= a-max/n); step 0 / negative are errors
  * inverted ranges are errors naming field + token
  * month/weekday names case-insensitive, incl. in ranges
  * impossible expressions report within an 8-year + 1-day horizon
  * every error names field, token and reason
"""

import time
import unittest
from datetime import datetime

from croncalc import CronError, CronExpression, NoFireTimeError, parse


def nxt(expr, start):
    return parse(expr).next_after(start)


class TestBasics(unittest.TestCase):
    def test_every_minute(self):
        self.assertEqual(
            nxt("* * * * *", datetime(2026, 12, 18, 19, 0)),
            datetime(2026, 12, 18, 19, 1),
        )

    def test_daily_time(self):
        self.assertEqual(
            nxt("30 9 * * *", datetime(2026, 12, 18, 9, 29)),
            datetime(2026, 12, 18, 9, 30),
        )
        self.assertEqual(
            nxt("30 9 * * *", datetime(2026, 12, 18, 9, 31)),
            datetime(2026, 12, 19, 9, 30),
        )

    def test_lists(self):
        self.assertEqual(
            nxt("0,30 9,17 * * *", datetime(2026, 12, 18, 9, 30)),
            datetime(2026, 12, 18, 17, 0),
        )

    def test_extra_whitespace_and_tabs(self):
        self.assertEqual(
            nxt("  0   12\t*  * *  ", datetime(2026, 12, 18, 0, 0)),
            datetime(2026, 12, 18, 12, 0),
        )

    def test_leading_zeros(self):
        self.assertEqual(
            nxt("05 09 * * *", datetime(2026, 12, 18, 0, 0)),
            datetime(2026, 12, 18, 9, 5),
        )

    def test_seconds_in_start_are_rounded_up(self):
        # Start 09:30:45 -> the 09:30 fire minute is already past.
        self.assertEqual(
            nxt("30 9 * * *", datetime(2026, 12, 18, 9, 30, 45)),
            datetime(2026, 12, 19, 9, 30),
        )
        self.assertEqual(
            nxt("* * * * *", datetime(2026, 12, 18, 9, 30, 1)),
            datetime(2026, 12, 18, 9, 31),
        )


class TestBoundary(unittest.TestCase):
    def test_start_exactly_on_fire_minute_is_strictly_after(self):
        self.assertEqual(
            nxt("0 12 * * *", datetime(2026, 12, 18, 12, 0)),
            datetime(2026, 12, 19, 12, 0),
        )

    def test_next_n_is_strictly_increasing(self):
        runs = parse("0 0 * * *").next_n(datetime(2026, 12, 18, 0, 0), 3)
        self.assertEqual(
            runs,
            [datetime(2026, 12, 19), datetime(2026, 12, 20), datetime(2026, 12, 21)],
        )

    def test_next_n_rejects_bad_counts(self):
        expr = parse("* * * * *")
        for bad in (0, -1, 10001, 2.5, "3", True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                expr.next_n(datetime(2026, 1, 1), bad)


class TestCalendarTraps(unittest.TestCase):
    def test_feb29_from_2027_lands_in_2028(self):
        self.assertEqual(
            nxt("0 0 29 2 *", datetime(2027, 1, 1)),
            datetime(2028, 2, 29, 0, 0),
        )

    def test_feb29_across_non_leap_century(self):
        # 2100 is not a leap year: 2096 -> 2104 is the longest Feb-29 gap.
        self.assertEqual(
            nxt("0 0 29 2 *", datetime(2096, 3, 1)),
            datetime(2104, 2, 29, 0, 0),
        )

    def test_day31_rolls_over_30_day_month(self):
        self.assertEqual(
            nxt("0 0 31 * *", datetime(2026, 4, 1)),
            datetime(2026, 5, 31, 0, 0),
        )

    def test_day31_in_february_rolls_to_march(self):
        self.assertEqual(
            nxt("0 0 31 * *", datetime(2026, 1, 31, 0, 0)),
            datetime(2026, 3, 31, 0, 0),
        )

    def test_year_rollover(self):
        self.assertEqual(
            nxt("0 0 1 1 *", datetime(2026, 12, 31, 23, 59)),
            datetime(2027, 1, 1, 0, 0),
        )
        self.assertEqual(
            nxt("59 23 31 12 *", datetime(2026, 12, 31, 23, 59)),
            datetime(2027, 12, 31, 23, 59),
        )

    def test_month_end_to_month_start(self):
        self.assertEqual(
            nxt("0 0 1 * *", datetime(2026, 1, 31, 12, 0)),
            datetime(2026, 2, 1, 0, 0),
        )


class TestDomDow(unittest.TestCase):
    def test_both_restricted_is_or(self):
        # 0 0 13 * FRI fires on the 13th AND on every Friday.
        # 2026-12-18 is a Friday; start just after midnight Friday.
        self.assertEqual(
            nxt("0 0 13 * FRI", datetime(2026, 12, 18, 0, 0)),
            datetime(2026, 12, 25, 0, 0),  # next Friday, before Jan 13
        )
        # From Dec 25 (Friday) the next is Jan 1 (Friday), then Jan 8,
        # then Jan 13 (Wednesday) via the day-of-month side.
        runs = parse("0 0 13 * FRI").next_n(datetime(2026, 12, 25, 0, 0), 3)
        self.assertEqual(
            runs,
            [datetime(2027, 1, 1), datetime(2027, 1, 8), datetime(2027, 1, 13)],
        )

    def test_dom_only_governs_when_dow_is_star(self):
        self.assertEqual(
            nxt("0 0 13 * *", datetime(2026, 12, 18)),
            datetime(2027, 1, 13),
        )

    def test_dow_only_governs_when_dom_is_star(self):
        # 2026-12-18 is Friday; next Monday is Dec 21.
        self.assertEqual(
            nxt("0 0 * * MON", datetime(2026, 12, 18)),
            datetime(2026, 12, 21),
        )


class TestSunday(unittest.TestCase):
    def test_sunday_0_and_7_agree(self):
        start = datetime(2026, 12, 18)  # Friday
        self.assertEqual(nxt("0 0 * * 0", start), datetime(2026, 12, 20))
        self.assertEqual(nxt("0 0 * * 7", start), datetime(2026, 12, 20))
        self.assertEqual(nxt("0 0 * * SUN", start), datetime(2026, 12, 20))

    def test_range_5_to_7_is_fri_sat_sun(self):
        runs = parse("0 0 * * 5-7").next_n(datetime(2026, 12, 17), 3)
        self.assertEqual(
            runs,
            [datetime(2026, 12, 18), datetime(2026, 12, 19), datetime(2026, 12, 20)],
        )

    def test_sunday_in_list(self):
        runs = parse("0 0 * * 1,7").next_n(datetime(2026, 12, 18), 2)
        self.assertEqual(runs, [datetime(2026, 12, 20), datetime(2026, 12, 21)])

    def test_full_week_range_0_to_7(self):
        self.assertEqual(
            nxt("0 0 * * 0-7", datetime(2026, 12, 18, 0, 0)),
            datetime(2026, 12, 19),
        )


class TestSteps(unittest.TestCase):
    def test_star_step(self):
        runs = parse("*/15 * * * *").next_n(datetime(2026, 12, 18, 9, 0), 3)
        self.assertEqual(
            runs,
            [
                datetime(2026, 12, 18, 9, 15),
                datetime(2026, 12, 18, 9, 30),
                datetime(2026, 12, 18, 9, 45),
            ],
        )

    def test_range_step(self):
        runs = parse("1-30/2 9 * * *").next_n(datetime(2026, 12, 18, 9, 0), 3)
        self.assertEqual(
            runs,
            [
                datetime(2026, 12, 18, 9, 1),
                datetime(2026, 12, 18, 9, 3),
                datetime(2026, 12, 18, 9, 5),
            ],
        )

    def test_single_value_step_means_value_to_max(self):
        # 5/20 in minutes = 5, 25, 45
        runs = parse("5/20 * * * *").next_n(datetime(2026, 12, 18, 9, 0), 3)
        self.assertEqual(
            runs,
            [
                datetime(2026, 12, 18, 9, 5),
                datetime(2026, 12, 18, 9, 25),
                datetime(2026, 12, 18, 9, 45),
            ],
        )

    def test_step_larger_than_range_yields_first_value(self):
        self.assertEqual(
            nxt("0 0 */100 * *", datetime(2026, 12, 18)),
            datetime(2027, 1, 1),
        )

    def test_step_zero_is_error(self):
        with self.assertRaises(CronError) as ctx:
            parse("*/0 * * * *")
        self.assertIn("minute", str(ctx.exception))
        self.assertIn("*/0", str(ctx.exception))

    def test_negative_step_is_error(self):
        with self.assertRaises(CronError):
            parse("*/-1 * * * *")

    def test_non_numeric_step_is_error(self):
        with self.assertRaises(CronError):
            parse("*/x * * * *")

    def test_double_step_is_error(self):
        with self.assertRaises(CronError):
            parse("*/2/3 * * * *")


class TestRangesAndNames(unittest.TestCase):
    def test_weekday_name_range(self):
        runs = parse("0 9 * * MON-FRI").next_n(datetime(2026, 12, 18, 9, 0), 2)
        # Fri Dec 18 09:00 is the start (strictly after) -> Mon Dec 21.
        self.assertEqual(runs, [datetime(2026, 12, 21, 9), datetime(2026, 12, 22, 9)])

    def test_month_name_range(self):
        self.assertEqual(
            nxt("0 0 1 JAN-MAR *", datetime(2026, 12, 18)),
            datetime(2027, 1, 1),
        )

    def test_names_case_insensitive(self):
        self.assertEqual(
            nxt("0 0 * jan mon", datetime(2026, 12, 18)),
            datetime(2027, 1, 4),  # first Monday of Jan 2027
        )
        self.assertEqual(
            nxt("0 0 * JaN MoN", datetime(2026, 12, 18)),
            datetime(2027, 1, 4),
        )

    def test_name_list(self):
        self.assertEqual(
            nxt("0 0 * JAN,JUL *", datetime(2026, 12, 18)),
            datetime(2027, 1, 1),
        )

    def test_inverted_range_is_error_with_field_and_token(self):
        with self.assertRaises(CronError) as ctx:
            parse("5-1 * * * *")
        msg = str(ctx.exception)
        self.assertIn("minute", msg)
        self.assertIn("5-1", msg)

    def test_inverted_name_range_is_error(self):
        with self.assertRaises(CronError) as ctx:
            parse("0 0 * * FRI-MON")
        self.assertIn("day-of-week", str(ctx.exception))

    def test_unknown_name_is_error(self):
        with self.assertRaises(CronError) as ctx:
            parse("0 0 * FOO *")
        self.assertIn("month", str(ctx.exception))
        self.assertIn("FOO", str(ctx.exception))
        with self.assertRaises(CronError):
            parse("0 0 * * XYZ")

    def test_name_in_wrong_field_is_error(self):
        with self.assertRaises(CronError):
            parse("JAN * * * *")
        with self.assertRaises(CronError):
            parse("0 0 * MON *")


class TestValidation(unittest.TestCase):
    def test_out_of_range_values(self):
        for expr, field in [
            ("60 * * * *", "minute"),
            ("0 24 * * *", "hour"),
            ("0 0 0 * *", "day-of-month"),
            ("0 0 32 * *", "day-of-month"),
            ("0 0 * 13 *", "month"),
            ("0 0 * 0 *", "month"),
            ("0 0 * * 8", "day-of-week"),
        ]:
            with self.assertRaises(CronError, msg=expr) as ctx:
                parse(expr)
            self.assertIn(field, str(ctx.exception), expr)

    def test_wrong_field_count(self):
        for expr in ("", "   ", "* * * *", "* * * * * *", "0 0 1 1"):
            with self.assertRaises(CronError, msg=repr(expr)):
                parse(expr)

    def test_garbage_tokens(self):
        for expr in (
            "a b c d e",
            "0 0 ? * *",
            "0 0 L * *",
            "0 0 15W * *",
            "0 0 * * 5#3",
            "@daily",
            "0 0 * * MON#2",
            "1.5 * * * *",
            "+5 * * * *",
            "-5 * * * *",
            "5- * * * *",
            "-5-10 * * * *",
            "1,,2 * * * *",
            ",1 * * * *",
            "1, * * * *",
            "1-2-3 * * * *",
            "/5 * * * *",
            "5/ * * * *",
            "*/* * * * *",
            "0 0 * * SUN-SAT/0",
        ):
            with self.assertRaises(CronError, msg=expr):
                parse(expr)

    def test_non_string_input(self):
        for bad in (None, 42, ["* * * * *"], b"* * * * *"):
            with self.assertRaises(CronError, msg=repr(bad)):
                parse(bad)

    def test_huge_input_is_rejected_not_hung(self):
        with self.assertRaises(CronError):
            parse("* " * 5000)
        with self.assertRaises(CronError):
            parse(",".join(str(i % 60) for i in range(500)) + " * * * *")
        with self.assertRaises(CronError):
            parse("9" * 5000 + " * * * *")

    def test_error_carries_field_token_reason(self):
        try:
            parse("99 * * * *")
            self.fail("expected CronError")
        except CronError as exc:
            self.assertEqual(exc.field, "minute")
            self.assertEqual(exc.token, "99")
            self.assertTrue(exc.reason)


class TestImpossible(unittest.TestCase):
    def test_feb31_never_fires(self):
        with self.assertRaises(NoFireTimeError):
            nxt("0 0 31 2 *", datetime(2026, 1, 1))

    def test_apr31_never_fires(self):
        with self.assertRaises(NoFireTimeError):
            nxt("0 0 31 4 *", datetime(2026, 1, 1))

    def test_feb30_never_fires(self):
        with self.assertRaises(NoFireTimeError):
            nxt("0 0 30 2 *", datetime(2026, 1, 1))

    def test_impossible_with_dom_dow_or_still_fires_via_dow(self):
        # Feb 31 never happens, but OR semantics: Mondays in February fire.
        self.assertEqual(
            nxt("0 0 31 2 MON", datetime(2027, 1, 1)),
            datetime(2027, 2, 1),  # Monday Feb 1, 2027
        )

    def test_no_fire_error_is_a_cron_error(self):
        self.assertTrue(issubclass(NoFireTimeError, CronError))


class TestPerformance(unittest.TestCase):
    def test_sparse_feb29_resolves_fast(self):
        start = time.perf_counter()
        result = nxt("0 0 29 2 *", datetime(2027, 1, 1))
        elapsed = time.perf_counter() - start
        self.assertEqual(result, datetime(2028, 2, 29))
        self.assertLess(elapsed, 0.5)

    def test_impossible_resolves_fast(self):
        start = time.perf_counter()
        with self.assertRaises(NoFireTimeError):
            nxt("0 0 31 2 *", datetime(2026, 1, 1))
        self.assertLess(time.perf_counter() - start, 0.5)

    def test_next_n_many_runs_fast(self):
        start = time.perf_counter()
        runs = parse("* * * * *").next_n(datetime(2026, 1, 1), 1000)
        self.assertEqual(len(runs), 1000)
        self.assertLess(time.perf_counter() - start, 0.5)


class TestExpressionObject(unittest.TestCase):
    def test_parsed_fields_exposed(self):
        expr = parse("*/15 9-17 * JAN-MAR MON-FRI")
        self.assertIsInstance(expr, CronExpression)
        self.assertEqual(expr.minutes, frozenset({0, 15, 30, 45}))
        self.assertEqual(expr.hours, frozenset(range(9, 18)))
        self.assertEqual(expr.months, frozenset({1, 2, 3}))
        self.assertEqual(expr.days_of_week, frozenset({1, 2, 3, 4, 5}))
        self.assertFalse(expr.dom_restricted)
        self.assertTrue(expr.dow_restricted)

    def test_repr_round_trips_expression(self):
        self.assertIn("0 0 29 2 *", repr(parse("0 0 29 2 *")))


if __name__ == "__main__":
    unittest.main()
