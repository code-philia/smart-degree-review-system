# Abstract recovery evidence repair

**Goal:** Prevent a malformed abstract alignment followed by PDF line-wrap quote differences from leaving a recoverable technical incompleteness.

**Design:** Preserve existing alignment recovery and strict source/target quotation validation. For an owned recovery candidate with valid source evidence but untraceable covered/conflicting target evidence, issue one bounded batch request selecting immutable keys of actual opposite-language sentences. The program materializes the selected original sentence as evidence and validates it normally. Keep valid facts and unrelated candidates. Missing, unknown or malformed responses retain explicit uncertainty; they never become a pass.

**Scope:** `backend/scripts/run_bilingual_semantic_lint.py`, semantic regression tests, and this plan. No provider, queue, detector selection, font, schema, credit or existing-report rewrites.

- [x] Reproduce old index-38 failure against the supplied original PDF, confirm deployed version and preserve artifacts.
- [x] Add red regressions for PDF wrap evidence, invalid keys, missing repair rows, unchanged valid facts, usage and Latin word boundaries.
- [x] Implement one bounded repair request for untraceable recovered target facts; preserve all existing evidence checks.
- [ ] Run semantic tests, replay the recorded evidence response, and run two independent cold detections using the current campus model.
- [ ] Obtain code review, commit/push, deploy both sites with backups, and verify versions, source hashes, health and data preservation.

**Acceptance:** Recorded invalid mappings remain rejected. Recovery uses fresh source-bound evidence. No error or incompleteness in the three specified validation cases. Genuine uncertainty and transport failures remain truthful, without inventing successful findings.
