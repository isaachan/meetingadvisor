"""CLI settings: supervisor poll interval validation and default compatibility."""
import unittest

from advisor.__main__ import build_parser, build_settings


class PollIntervalCliTests(unittest.TestCase):
    def parse(self, *arguments):
        return build_parser().parse_args(['serve', *arguments])

    def test_default_is_unchanged(self):
        self.assertEqual(build_settings(self.parse()).poll_interval, 0.5)

    def test_explicit_value_reaches_settings(self):
        self.assertEqual(
            build_settings(self.parse('--poll-interval', '0.05')).poll_interval, 0.05)

    def test_value_must_be_positive_and_finite(self):
        for raw in ('0', '-1', 'nan', 'inf'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                build_settings(self.parse('--poll-interval', raw))

    def test_existing_budget_validation_stays(self):
        with self.assertRaises(ValueError):
            build_settings(self.parse('--drain-deadline-s', '0'))


if __name__ == '__main__':
    unittest.main()
