"""Existing baseline unit tests for cymbal-billing-service."""

from decimal import Decimal
import unittest

from billing_service.pricing import calculate_line_total
from billing_service.tax import compute_tax


class TestBillingBaseline(unittest.TestCase):
    def test_basic_line_total(self):
        self.assertEqual(calculate_line_total("10.00", 2), Decimal("20.00"))

    def test_basic_discount(self):
        self.assertEqual(calculate_line_total("100.00", 1, discount_percent=10), Decimal("90.00"))

    def test_tax_uk(self):
        self.assertEqual(compute_tax(Decimal("100.00"), "UK"), Decimal("20.00"))


if __name__ == "__main__":
    unittest.main()
