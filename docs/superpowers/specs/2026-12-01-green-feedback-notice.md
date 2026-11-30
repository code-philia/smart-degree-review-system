# Green feedback notice rollout

The user approved the rendered local preview at `http://127.0.0.1:5184/green` and explicitly authorized pushing and deploying it to both existing services.

- Promote the green comparison snapshot, including its original 520px dialog sizing, full-width pale-green link, 15px bilingual text on one baseline, 12px language gaps, and right-aligned close button.
- Preserve the retired reference rule and disabled introduction-replay entry.
- Publish announcement ID `feedback-wechat-green-2026-12-01` so every existing account, including accounts with either older notice receipt, can receive this notice once. New local, trial, supervisor and jAccount users receive it once under the same account-scoped policy.
- Reuse durable, concurrent-safe server receipts and idempotent retry; retain all previous receipts. Subsequent logins, refreshes and other browsers must not grant another presentation.
- Reuse the existing authenticated-shell claim on login/session restoration; do not invalidate sessions or change accounts, credits, reports, model settings or user data.
- Retain the current blue/green comparison previews separately from production source.
- Deploy the reviewed commit through the existing immutable-release publishers, with no active jobs/uploads at switch, native checks, backup/rollback and data-integrity verification on both hosts.

The blue alternative and later compact 480px experiment were considered during the local preview discussion; the user selected the green 12px-gap snapshot above.
