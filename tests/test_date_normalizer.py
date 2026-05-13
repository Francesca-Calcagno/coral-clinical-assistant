import unittest
from datetime import date

from app.date_normalizer import normalize_date_expression


class TestDateNormalizer(unittest.TestCase):
    def test_yesterday_resolves_relative_to_server_date(self):
        normalized = normalize_date_expression("ieri", date(2026, 5, 13))
        self.assertEqual(normalized.start, date(2026, 5, 12))
        self.assertEqual(normalized.end, date(2026, 5, 12))

    def test_last_7_days_produces_inclusive_range(self):
        normalized = normalize_date_expression("ultimi 7 giorni", date(2026, 5, 13))
        self.assertEqual(normalized.start, date(2026, 5, 7))
        self.assertEqual(normalized.end, date(2026, 5, 13))

    def test_this_week_starts_on_monday(self):
        normalized = normalize_date_expression("questa settimana", date(2026, 5, 13))
        self.assertEqual(normalized.start, date(2026, 5, 11))
        self.assertEqual(normalized.end, date(2026, 5, 17))


if __name__ == "__main__":
    unittest.main()
