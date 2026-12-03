---
name: billing-api
description: Monetary calculation, discount validation, and currency rounding rules for cymbal-billing-service.
---
# Billing API Skill (Progressive Disclosure)

Load this skill ONLY when modifying `billing_service/pricing.py` or `billing_service/tax.py`.

## Mandatory Rules
1. Convert numeric inputs cleanly via `Decimal(str(value))` — never `Decimal(float_val)` directly, which preserves binary float noise (`0.10000000000000000555...`).
2. Reject invalid inputs immediately with descriptive `ValueError`:
   - `unit_price < 0`
   - `quantity <= 0`
   - `discount_percent < 0` or `discount_percent > 100`
3. Quantize currency totals with `ROUND_HALF_UP`:
   - Standard currencies (`USD`, `EUR`, `GBP`): `Decimal("0.01")`
   - Zero-decimal currencies (`JPY`, `KRW`): `Decimal("1")`
4. Never return a negative invoice total; clamp final payable amount at `Decimal("0.00")` after promotional credits.
5. Always verify with `python3 -m unittest discover -s tests -v`.
