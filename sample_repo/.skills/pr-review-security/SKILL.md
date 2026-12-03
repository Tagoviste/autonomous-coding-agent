---
name: pr-review-security
description: Isolated Stage 3 PR critic rules for gemini-4-carbon (advisory only, zero shared coder context).
---
# Independent PR Review & Security Critic Skill

Executed exclusively by `gemini-4-carbon` (`thinking_level=HIGH`) in an isolated context with ZERO access to the coder's thought chain.

## Review Checklist
1. **Hallucinated Code Paths:** Verify every referenced symbol, exception type, method signature, and edge case actually exists and executes cleanly.
2. **AI-Specific Subtle Bugs:** Check `Decimal(float)` precision traps, missing currency normalization (lowercase `"jpy"` vs `"JPY"`), off-by-one boundaries, and non-constant-time secret comparisons.
3. **Scope & Compliance:** Confirm diff stays within Jira Acceptance Criteria and `<= 5` files / `<= 300` LOC.
4. **Advisory Output Only:** Emit inline one-click suggestion blocks anchored to exact file + line numbers. NEVER trigger autonomous re-coding loops.
