# Pre-registered experiment plan: EXP-001

Written on 2026-12-10 before the first experiment post. The git commit date of this file is the proof.
Settings fingerprint: `95434790972f6531` (random seed 42)

## Hypothesis
Style B (case-study / proof) earns a higher save-share rate than style A, with no drop in like rate or comment rate.

- **A:** My usual post style
- **B:** Case-study / proof style (real work, before and after, a measured result)
- Unit: one Instagram post. Format for both styles: carousel.

## Metrics
- Primary: `save_share_rate` = (saves + shares) / reach, averaged over posts.
- Guardrails: like_rate, comment_rate (likes / reach, comments / reach).
- Every number is typed in exactly 7 days after the post is published.

## Sample size and what it can detect
Planned: 12 posts per arm.

**Cannot be estimated: insufficient data.** It needs at least 10 earlier posts with full metrics; there are 0. The experiment can still run, but its sensitivity is unknown in advance.

## Analysis (fixed now)
1. Effect = mean(B) - mean(A).
2. 95% bootstrap confidence interval of the effect (this decides).
3. Permutation test p-value (two-sided, alpha 0.05).
4. Mann-Whitney p-value as a robustness check.
5. **No peeking:** outcomes are not calculated until both arms have 12 complete posts,
   or until 2027-02-13, whichever comes first.
6. If more posts than planned exist, only the first 12 per arm are used.

## Decision rule
- **Adopt B** only if the confidence interval is entirely above 0 AND every guardrail holds.
- A guardrail holds if B's mean is no more than 10% below A's mean.
- Otherwise **keep A**.
- If either arm has fewer than 12 complete posts, the result is **directional only**
  and B is not adopted on it.

## Rules while posting
- Post in the slot's order, date, time, style, topic and call-to-action.
- A and B in the same pair cover the same topic with different content.
- No paid promotion on any experiment post.
- In `auxen_posts.csv` set `experiment_id` = EXP-001 and `style_variant` = A or B.
- A post that goes out on another date or in the other style is reported as a deviation.

## Limitations
- Posts are not users: the same followers see both styles.
- Reach depends on Instagram's algorithm, which we do not control.
- Saves and shares show interest, not revenue.
- One account and a short period; the result may not apply elsewhere.
- The test compares the two arms as independent groups and does not use the pairing, which is usually cautious.

## Posting schedule
| Slot | Pair | Date | Time (IST) | Style | Topic | CTA |
|---|---|---|---|---|---|---|
| 1 | 1 | 2026-12-15 | 13:00 | B | web_dev | dm |
| 2 | 1 | 2026-12-17 | 13:00 | A | web_dev | dm |
| 3 | 2 | 2026-12-19 | 19:00 | A | app_dev | dm |
| 4 | 2 | 2026-12-22 | 19:00 | B | app_dev | dm |
| 5 | 3 | 2026-12-24 | 13:00 | B | ui_ux | comment |
| 6 | 3 | 2026-12-26 | 13:00 | A | ui_ux | comment |
| 7 | 4 | 2026-12-29 | 19:00 | B | graphic_design | comment |
| 8 | 4 | 2026-12-31 | 19:00 | A | graphic_design | comment |
| 9 | 5 | 2027-01-02 | 13:00 | A | ai_automation | dm |
| 10 | 5 | 2027-01-05 | 13:00 | B | ai_automation | dm |
| 11 | 6 | 2027-01-07 | 19:00 | B | data_dashboard | dm |
| 12 | 6 | 2027-01-09 | 19:00 | A | data_dashboard | dm |
| 13 | 7 | 2027-01-12 | 13:00 | B | web_dev | comment |
| 14 | 7 | 2027-01-14 | 13:00 | A | web_dev | comment |
| 15 | 8 | 2027-01-16 | 19:00 | B | app_dev | comment |
| 16 | 8 | 2027-01-19 | 19:00 | A | app_dev | comment |
| 17 | 9 | 2027-01-21 | 13:00 | A | ui_ux | dm |
| 18 | 9 | 2027-01-23 | 13:00 | B | ui_ux | dm |
| 19 | 10 | 2027-01-26 | 19:00 | A | graphic_design | dm |
| 20 | 10 | 2027-01-28 | 19:00 | B | graphic_design | dm |
| 21 | 11 | 2027-01-30 | 13:00 | A | ai_automation | comment |
| 22 | 11 | 2027-02-02 | 13:00 | B | ai_automation | comment |
| 23 | 12 | 2027-02-04 | 19:00 | B | data_dashboard | comment |
| 24 | 12 | 2027-02-06 | 19:00 | A | data_dashboard | comment |
