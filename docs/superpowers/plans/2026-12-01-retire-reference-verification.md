# Retire public reference verification

**Goal:** Take `reference_verification_check` (引用文献是否不存在) offline, hide its records in all report presentation, and remove its API-key and onboarding entry points. Preserve implementation, encrypted credentials and canonical historical data.

**Architecture:** Extend the existing shared retired-rule policy. Use response-only projections for historical findings, counters, scope, progress, translations, repairs and exports. Guard stale selections at server admission. Gate API-key settings and the onboarding second step with the same policy; keep their source available for reactivation. Preserve other citation checks, normal feedback, credits and provider RPM/TPM behavior.

- [x] Add failing retirement cases for both old `sjtu_rule_32` and current `reference_verification_check`, owner/admin reports, stale selections, export/translation and response immutability.
- [x] Add failing shell/guide and stale-catalog UI cases; verify no API-key fetch, no second guide step and continued ordinary feedback/settings access.
- [x] Extend shared policy and enabled catalogs; guard retired submissions/settings. Add defensive UI filtering for stale catalogs, persisted selections and incremental reruns.
- [x] Run focused Node/UI regression, production build and local browser checks; obtain independent review and resolve findings.
- [ ] Push and deploy the same commit to both hosts through the existing publishers. Verify active source/public assets, retired-record projections against saved reports, credentials and all original database rows preserved. No model/provider requests or report rewrites.

**Review focus:** History/rerun metadata cannot reveal or re-execute the retired rule; obsolete browser events cannot open key settings; only-reference reports remain readable without claiming a completed active check; active citation rules remain visible; canonical report JSON and encrypted keys are untouched.

**Validation:** 148 backend and 151 frontend focused cases pass; 53 backend and 5 frontend inactive-feature/OS cases skip. Production build passes. Browser QA confirms 14 visible upload rules, a single-step welcome guide, no key entry, and zero key-status requests. Independent review covered archive failures, automatic core/document-admission diagnostics, combined archives and supervisor feedback pagination; the identified archive edge cases have regression coverage.

Four existing TypeScript diagnostics and unrelated Windows-only renderer, subprocess and file-permission failures were reproduced on isolated baseline `da98c8e907d517799b1b94bb8e8a1afefd49afb8`; no unrelated product changes were made. Release receipts and database-copy checks live under `output/reference-retirement-20261201/`.
