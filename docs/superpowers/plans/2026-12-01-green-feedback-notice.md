# Green Feedback Notice Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Publish the approved green notice to both services and show this revision once to each old or new account.

**Architecture:** Promote the approved component/CSS snapshot and advance the server announcement identifier. Retain account-scoped transactional receipts, retry tokens, authentication and all existing data. Use the established guarded release tooling for both deployments.

**Tech Stack:** React, CSS, Radix Dialog, Express, SQLite, Vitest, immutable Linux releases.

**Spec:** `docs/superpowers/specs/2026-12-01-green-feedback-notice.md`

## Global Constraints

- Exact green preview; no revived reference/API step or settings replay.
- Announcement ID `feedback-wechat-green-2026-12-01`; old receipts remain unchanged.
- Deployment and push already authorized. No account/credit/model/report changes.

## Review Focus

- A user with both older receipts still receives the newly selected green notice once.
- Separate sessions/concurrent tabs grant only one presentation, and a lost response can reuse its original token.
- New and jAccount users follow the same account-level rule, regardless of browser storage.
- Closing or acknowledging the bilingual notice restores focus and preserves report deep links.
- Both deployed services preserve existing rows and load the same reviewed source and frontend assets.

### Task 1: Promote and version the approved notice

**Files:** `frontend/src/components/FeedbackAnnouncement.tsx`, `frontend/src/components/feedback-announcement.css`, `backend/src/auth/announcementService.js`, `backend/tests/announcement-once.integration.test.js`.

- [x] Extend the old-receipt integration case to include both prior IDs and assert the new ID, preserved old rows, and no repeat after another login; run it and observe failure.
- [x] Promote the approved green snapshot and update only the announcement ID in the service.
- [x] Run backend announcement/auth tests, frontend announcement/retirement/shell tests, production build, and inspect the actual production component locally against the approved snapshot.
- [x] Request independent review, fix material findings, then commit explicit task files.

### Task 2: Push and deploy both services

- [ ] Fetch main, verify the base and reviewed diff, push the reviewed commit to main.
- [ ] Adapt the established release scripts to the new commit and known backend announcement delta; add a native disposable-database test for the new receipt revision without modifying production receipts.
- [ ] Prepare/build the immutable external release, export identical frontend assets, and stage/verify the campus release.
- [ ] Verify both hosts have no active jobs/uploads; activate with backups and rollback guards.
- [ ] Verify commit/assets, service health, old-row preservation and announcement revision on each host, then record final receipts.
