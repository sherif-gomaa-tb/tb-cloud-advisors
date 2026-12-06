# Config changes intended with the guard

One sentence each. Nothing here is applied; the repo is untouched.

1. **Halt levels per book, in code.** guard.py carries EGX 85,000.0, global 5,090.44 and crypto 3,415.99, which is -15% from the 6 Dec baselines of 100,000.00 / 5,988.75 / 4,018.81; the halt latches and is not cleared by the cycle, only by an explicit `guard.resume(state, book)`.

2. **The existing 8% halt stays exactly as it is.** `config.DISCIPLINE["halt_drawdown_pct"] = 0.08` and the code in advisors.py that reads it are not touched, so the runner keeps its own automatic stop and the guard adds a second, latched one below it.

3. **`max_position_pct`: 0.10 to 0.12.** One value in config.py, applied by the existing sizing path (`controller_used` is False on recent cycles, so the deterministic panel path is what reads it), and enforced again by `guard.clamp()` after any controller-priced notional so nothing above 12% can slip through.

4. **Size floor 5% and no name cap.** guard.py keeps 5% as the floor when room and cash allow it, and deliberately sets no cap on the number of names; the 85% exposure cap per book is what limits concentration, and `guard.EXPOSURE_CAP = 0.85` is enforced in code, not only in a report.

5. **Direction-aware upsize.** `guard.upsize_for()` returns 0 unless the panel's action agrees with the position's side (BUY on a long, SELL on a short), so a short is never enlarged by a BUY that is actually an exit signal.

6. **Shorts stay crypto-only.** `guard.SHORT_MARKETS = ("crypto",)`, which matches what the runner already does through `allow_short: True`; nothing widens it to EGX or global.

7. **Stop booking at the market price, not the stop level.** In broker's exit path, `close_position` must take the detecting bar's market price as the fill; today it is called with the stop level, which is why no breach can ever appear in the ledger even when price traded 13-17% past the stop.

8. **Intrabar stop check.** The stop is evaluated against the bar's own high/low rather than only against the snapshot mark, so a breach between snapshots is caught on the bar it happened rather than at the next run.

Not changed, on purpose: the 7-day time exit, the 2x-stop target, the ATR stop clamp of 1.5-8% with 3% default, the 40% EGX and 100% crypto/global exposure ceilings in config (the guard's 85% is stricter and applies per book), and every workflow file.

## 2026-12-06: crypto exposure reached 99.3% (stale-room bug)
The 85% exposure cap was checked for every entry in a cycle against the same pre-cycle exposure. In the 11:24Z midday cycle 12 crypto entries (1,573 USD) passed together on 2,324 USD of existing exposure, so the book reached 99.3% of equity against an 85% cap. 5 of the 12 should have been blocked or cut. Fixed in PR #4 (main 579fc3f): apply_guard now adds approved entries to the exposure within the cycle. No position was closed or trimmed, and no size, stop or strategy value changed.

9. **One-direction concentration cap (applied 6 December 2026, with Sherif's approval).** `guard.ONE_SIDE_CAP = {"crypto": 0.60}` is a single named setting: on the crypto book, a NEW entry that would push one direction above 60% of the book's deployed notional is blocked. It is measured on the sum of open position `notional` (the same measure as exposure, never equity minus cash), it counts entries already accepted in the same cycle, and it blocks entries only: no open position is closed, trimmed, or re-stopped. Every block is written to `block_log` with `reason: "one_side_cap"` plus `side`, `side_pct`, `other_pct`, `side_notional`, `other_notional` and `cap_pct`, and the cycle's `guard_blocked` entry carries the same fields. EGX and global are deliberately excluded: both are long-only books (`guard.SHORT_MARKETS = ("crypto",)`), so a 60% one-side cap would forbid every entry there.
