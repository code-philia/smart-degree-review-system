# Uncited reference repair and feedback

**Goal:** A confirmed unused bibliography entry receives a grounded repair recommendation. Failed generation uses the same repair-feedback thumbs as a saved suggestion, with reason, comment and cancellation.

**Architecture:** Reuse the existing PDF reference detector to produce traceable usage evidence for rule 24. Include the complete target entry and scanned scope in the metered model request. Preserve contradictory and genuinely unreadable evidence. Store failed-generation feedback in a reserved rule namespace through an explicit owner-scoped API; saved suggestions keep their generation identity.

**Scope:** Existing paper reports and archive repairs. No font, queue, detector classification, database schema, credit or model-provider changes.

- [x] Add and verify failing reference-usage tests for unused/cited entries, ranges, bibliography exclusion, split entries and unreadable pages; distinguish proven empty PDF pages from image/vector pages.
- [x] Share citation scope and pass the reference audit through both repair entry points and bounded model evidence.
- [x] Add minimal rule-specific instructions; preserve an information-only response without mislabelling it as successful.
- [x] Extend the original thumbs, reason/comment and cancellation to generation failures; enforce report ownership and separate detection/success/failure identities.
- [x] Cover late reads/writes, report switching and failure-to-success transitions.
- [x] Verify 88 detector tests, 42 backend tests, 45 frontend tests, frontend build and browser thumbs flow.
- [x] Run full-suite baseline comparison; existing legacy/Windows failures remain, with no new frontend failures in the comparison. Full suites are not entirely green.
- [x] Verify the supplied original PDF plus 4 other original archived papers using the current metered campus model: 4 concrete uncited repairs and 1 citation-conflict control passed.
- [x] Complete independent code review and fix all reported issues.
- [ ] Push the reviewed commit and deploy both sites using the existing publishers, backups and rollback checks.
- [ ] Verify served assets, backend version, configuration and existing data preservation on both sites.

**Evidence:** Local private verification records are in `output/repair-feedback-diagnosis-20261130/`; they are not included in the release source.
