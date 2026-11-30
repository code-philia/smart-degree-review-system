# Local unlimited review credit

**Goal:** The exact persisted identities student01/STUDENT, supervisor01/SUPERVISOR, college_admin01/COLLEGE_ADMIN and school_admin01/SCHOOL_ADMIN have unlimited review credit on both deployments. Continue their existing cumulative actual spend. All other identities retain finite credit.

**Architecture:** Keep integer nanoyuan accounting and per-call reservations/settlement. Relax only the account table's ceiling constraint for the four fixed IDs through an atomic, idempotent table migration that copies every original value. Node admission and Python reservation additionally validate stored ID, username and expected role. API returns `unlimited: true`, null available credit/percentage; the UI displays unlimited allowance and cumulative spend. No artificial top-ups, ledger resets, model/quota changes or historical-report edits.

**Implementation:** Native execution in this existing worktree; tests, review, then main publication and guarded inner/outer deployment.

- [x] Add failing Node/Python/UI cases for all four identities, exhausted ordinary users, spoofed/mismatched identities, actual settlement above CNY100, concurrency, stale cancellation and migration preservation/restart.
- [x] Add the shared identity policy and atomic credit constraint migration; update admission, balance summary and Python reservation without changing existing settlement/refund semantics.
- [x] Add the unlimited API type/validation, allowance display and cumulative-spend details in Chinese/English; preserve finite account UI/admission.
- [x] Run focused cross-layer regression, production build and browser preview checks. Obtain independent review and resolve findings.
- [ ] Push the scoped commit and deploy the same source/assets to both hosts. Back up data/configs; test migration against database copies before activation, verify original rows, four unlimited summaries and other finite accounts after activation. Do not make model requests.

**Review focus:** No role/name-only exemption; no finite-account overspend; restart preserves actual spend; in-flight settlement/cancellation remains idempotent; no misleading numeric balance/percentage for unlimited accounts.

Validation: 51 Node, 71 Python and 59 UI checks passed. An existing gzip-upload jsdom fixture fails with `body.stream is not a function`; the same failure was reproduced against unchanged baseline source. Four existing typecheck errors remain unchanged. Independent review found no blockers; exact-substring translated copy was replaced with explicit unlimited copy. Browser Chinese/English, desktop/narrow and dark checks passed.
