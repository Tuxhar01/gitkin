# Phase 9 quota accounting: why Groq reported "Requested 6144" (task 64, Requirement 58.8 and 58.9)

Offline only. Sources: `phase9_sustained_session_nofallback.json` (task 63), `phase9_sustained_session*.json`,
`phase9_token_profile*.json`, `phase9_before_after.json`, `phase8_real_repo.json/.md`, `phase9_sustained_compare.md`.
No live call was made.

## Question

The task 63 q20 429 said: limit 8000, used 3481, requested 6144. The engine's preflight estimate for the same
call was about 3.4K prompt tokens plus 1,200 expected completion tokens, about 4.6K. Groq's figure is about 1.5K higher.

## What the recorded data shows

1. **The post-call window counts real usage, not a reservation.** In the task 63 session the first call (q01,
   empty window) reported `x-ratelimit-remaining-tokens` 5173, so 2,827 tokens used, against 3,064 actually
   reported in `usage`. The 237-token difference is the refill during the 2.0 s call (8000 / 60 = 133 tokens/s).
   Calls q05 (diff 319) and q06 (diff 165) behave the same way. `x-ratelimit-reset-tokens` equals
   used / 133.3 s on all 15 metered calls (for example q01: 2,827 / 133.3 = 21.2 s, reported 21.19 s). So any
   reservation is settled to actual usage after the call. It is visible only at admission, in the 429 "Requested".
2. **A fixed default reservation of the model maximum is ruled out.** gpt-oss-120b allows tens of thousands of
   completion tokens. If Groq reserved that, "Requested" would be far above 8000 on every call and no call would
   be admitted. Both recorded "Requested" values are small (6144 and 5125).
3. **A single constant reserved completion is not supported either, but the data cannot settle it.** The two
   failed calls never returned `usage`, so their prompt sizes were not recorded.
   - q20 (6144): same-session prompts ran 1,861 to 3,683 tokens (mean 2,724, 15 calls). If q20's prompt was
     about 3.4K to 3.7K (the engine's estimate), the implied reserved completion is about 2.4K to 2.7K. If it
     was about 4.9K (q20's old prompt was 5,043 in `phase3_live.json`, before the Phase 9 prompt cuts), the implied
     value is about 1.1K to 1.3K.
   - real repo Q5 (5125): the re-run of the same question used 4,491 tokens in total, so the prompt was at most 4,491.
     The implied reserved completion is at least 634 and about 1.1K to 1.4K for a prompt near 3.7K to 4.0K.
   - Only the q20 high-prompt case and Q5 agree (about 1.1K to 1.4K). The low-prompt q20 case does not. The two
     readings cannot be told apart without q20's prompt size.
4. **Observed completions.** 84 recorded provider completions in `phase9_*.json`: maximum **2,087** tokens (q06,
   task 63 session; reasoning included), not 1,880. The 1,880 maximum is from the earlier token profile (q04, before
   the prompt cut) and is what `DEFAULT_EXPECTED_COMPLETION_TOKENS` (1,200) was based on. The task 63 session mean
   was 790 and the profile mean 654.
5. External note (not from this repo): a secondary source states that Groq's free tier charges the declared
   `max_tokens`, not the generated count ([dev.to](https://dev.to/build996/a-rate-limit-that-counts-the-tokens-you-asked-for-not-the-ones-you-got-1oda)).
   That fits the finding that a reservation exists at admission, but it does not give the value used when the field is unset.
   Content was rephrased for compliance with licensing restrictions.

## Finding

Evidence supports that Groq admits a call against **prompt + a completion reservation larger than the engine's 1,200**,
and settles to actual usage afterwards. It does **not** support the hypothesis "Groq reserves the model's default
maximum when `max_completion_tokens` is unset", and it cannot give the reserved value (about 1.1K to 2.7K, depending on
q20's unrecorded prompt size).

## Recommendation

- **Change no default.** The evidence does not meet Requirement 58.9's condition.
- Do not set `LLM_MAX_OUTPUT_TOKENS` yet. The engine also uses that value as the expected completion in the
  preflight estimate, so 3072 would raise the estimate for a 3.4K prompt to about 6.5K of an 8,000 window and make
  the preflight skip or wait far more often. A cap below the observed 2,087 maximum risks cutting off reasoning plus
  the JSON answer, which the verifier would turn into a refusal.
- If a cap is tried later, start at 2560 to 3072 (23% to 47% above the 2,087 maximum) and measure it with one live
  run. Record the 429 "Requested" next to the engine's `approx_tokens` estimate for the same call; that is the missing
  data point.
- Cheaper data to collect first: log `approx_tokens(messages)` with each 429, so the next real TPM 429 gives prompt
  and reservation directly.
