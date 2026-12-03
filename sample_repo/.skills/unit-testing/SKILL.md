---
name: unit-testing
description: Brownfield unit test backfill and deprecated cryptographic API migration guide.
---
# Unit Testing & Brownfield Modernization Skill

Load this skill ONLY for unit test coverage backfill, deprecated API upgrades, or webhook security tickets.

## Mandatory Rules
1. Use Python's built-in `unittest.TestCase` framework under `tests/test_<module>.py`.
2. Cover four classes of test cases for every changed function:
   - Happy path with typical enterprise values
   - Boundary values (`0`, `100`, empty payload, zero-decimal currency)
   - Security / negative paths (invalid HMAC signature, tampered body, negative price, wrong prefix)
   - Regression test proving the specific Jira bug cannot reoccur
3. When upgrading webhook verification:
   - Replace legacy `hashlib.md5` with `hmac.new(secret, payload, hashlib.sha256).hexdigest()`
   - Strip optional `sha256=` header prefix cleanly
   - Always use `hmac.compare_digest` (constant-time) to prevent timing side-channels
   - Reject empty secret or empty signature immediately with `False` (never raise unhandled `AttributeError`).
