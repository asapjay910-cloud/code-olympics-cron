"""CLI tests: expression + start time -> next N runs, clean errors."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout

from croncalc import main


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestCli(unittest.TestCase):
    def test_next_runs(self):
        code, out, _ = run_cli(
            ["0 0 29 2 *", "--from", "2027-01-01T00:00", "-n", "2"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            out.splitlines(), ["2028-02-29 00:00", "2032-02-29 00:00"]
        )

    def test_default_count(self):
        code, out, _ = run_cli(["0 12 * * *", "--from", "2026-12-18T00:00"])
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 5)
        self.assertEqual(out.splitlines()[0], "2026-12-18 12:00")

    def test_invalid_expression_exits_2_without_traceback(self):
        code, out, err = run_cli(["99 * * * *"])
        self.assertEqual(code, 2)
        self.assertIn("minute", err)
        self.assertNotIn("Traceback", err)

    def test_impossible_expression_exits_1(self):
        code, out, err = run_cli(["0 0 31 2 *", "--from", "2026-01-01T00:00"])
        self.assertEqual(code, 1)
        self.assertIn("no fire time", err)

    def test_bad_start_time_exits_2(self):
        code, out, err = run_cli(["* * * * *", "--from", "not-a-date"])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_bad_count_exits_2(self):
        for count in ("0", "-3", "99999", "abc"):
            code, out, err = run_cli(["* * * * *", "-n", count])
            self.assertEqual(code, 2, count)


if __name__ == "__main__":
    unittest.main()
