"""Invoice pricing and discount calculations.

Brownfield legacy module: currently uses binary float arithmetic and lacks
input validation on negative discounts or zero-decimal currencies (e.g., JPY).
"""

from decimal import Decimal


def calculate_line_total(
    unit_price: float | str | Decimal,
    quantity: int,
    discount_percent: float | str | Decimal = 0,
    currency: str = "USD",
) -> Decimal:
    """Calculate the discounted total for a single invoice line item."""
    # Legacy bug: binary float arithmetic causes rounding drift (e.g. 19.99 * 3)
    # and allows negative discounts / discounts > 100% / wrong JPY rounding.
    subtotal = float(unit_price) * quantity
    discount_amount = subtotal * (float(discount_percent) / 100.0)
    total = subtotal - discount_amount
    return Decimal(str(round(total, 2)))
