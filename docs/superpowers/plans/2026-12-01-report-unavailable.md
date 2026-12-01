# Report unavailable recovery implementation plan

> **For agentic workers:** Use superpowers:executing-plans to implement inline; request one fresh whole-change review before main.

**Goal:** Ship the approved report-not-found preview to internal and external deployments.
**Architecture:** A focused display component selected only for the report API's HTTP 404. Existing generic errors remain intact.
**Tech Stack:** React, TypeScript, Axios, existing UI components, Vitest, guarded immutable releases.
**Spec:** docs/superpowers/specs/2026-12-01-report-unavailable.md

## Constraints and review focus

- Preserve approved copy, styling and actual navigation destinations.
- Do not classify by text or mask auth/network/server errors.
- Reset classification when changing report IDs; ignore obsolete requests.
- Translate the new copy with the existing registry.
- No backend/shared, auth, detection, storage, data or dependency changes.

## Task 1: Implement and validate

- [ ] Add failing report-page tests for 404 navigation, other statuses, valid reports, route changes and English.
- [ ] Run and observe the expected missing-feature failure.
- [ ] Add frontend/src/components/paperLint/ReportUnavailableState.tsx from the approved visual design.
- [ ] Update frontend/src/pages/PaperLintReportPage.tsx to retain HTTP-404 classification and select the component.
- [ ] Add the new copy to frontend/src/i18n/review-copy.js.
- [ ] Run focused tests and existing report/layout/auth regressions; build.
- [ ] Request fresh whole-change review, address findings, and commit only the six scoped source/test/spec/plan files.

## Task 2: Publish and deploy

- [ ] Confirm origin main and both live releases match the starting baseline.
- [ ] Fast-forward main, prepare guarded immutable release, verify unchanged backend/shared code.
- [ ] Build once externally, reuse identical assets internally, check idle jobs/uploads immediately before activation.
- [ ] Activate both with backup, health and rollback guards.
- [ ] Verify services, public assets, new UI strings, preserved configs and existing database rows.
