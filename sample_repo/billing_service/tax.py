"""Regional tax calculation helpers."""

from decimal import Decimal, ROUND_HALF_UP

TAX_RATES = {
    "US-CA": Decimal("0.0825"),
    "US-NY": Decimal("0.08875"),
    "UK": Decimal("0.20"),
    "DE": Decimal("0.19"),
    "JP": Decimal("0.10"),
}


def compute_tax(amount: Decimal, region: str) -> Decimal:
    """Compute regional tax quantized with ROUND_HALF_UP."""
    rate = TAX_RATES.get(region.upper(), Decimal("0.00"))
    return (Decimal(str(amount)) * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
