# SQLite Lock Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Fix transient SQLite contention that interrupted typo detection in the three identified reports, deploy both sites and repair the affected reports with audited verification.

**Architecture:** Retry only SQLite BUSY/LOCKED at transaction acquisition and COMMIT, preserving the active transaction, call identity and successful HTTP response. Use bounded120s recovery with short native busy waits and component/stage diagnostics. Apply it to account-credit reserve/settle/release and campus initialization/cleanup, leaving normal admission deadlines, quotas, billing rates, storage mode and model routing unchanged.

**Spec:** User authorized fixing reports12655ab0-2dc5-4b5b-85d0-c47d07760261,a7f5908a-a610-4778-88fb-b3744f6b2753,fe4a8743-69ce-4bd1-9b9d-a61ae69647e9 and push/deploy both sites. Saved failure was database is locked; no original traceback identifies each lock holder. CampusDBusesDELETE journal onlocalext4. SQLite documentation permits retrying a busy COMMIT without rerunning its transaction body. Do not lower concurrency or resend a successful model request; keep all prior evidence.

## Task1: Reproduce and implement transaction recovery

- [ ] Hold real SQLite read/write locks beyond a native busy timeout; observe failure in reserve, successful-response settlement, rejection release, campus initialization and cleanup.
- [ ] Implement scoped busy recovery and diagnostic timeout; verify one HTTP send, one charge, released reservations and unchanged queue quotas/deadlines.
- [ ] Run provider/credit/queue regressions, obtain fresh review, commit and push main.

## Task2: Verify/deploy/recover reports

- [ ] Stage immutable releases with verified source and data backups; run Linux regressions and actual provider checks; deploy both sites.
- [ ] Re-run each affected paper/rule using isolated copied data/caches, without charging users again. Require full chunk completion and preserve source/model/provenance.
- [ ] Archive original result JSON and attach audited recovery before changing only the three approved reports, or clearly deliver linked replacement reports if an original cannot safely be updated.
- [ ] Verify both live commit IDs, credit conservation and all three repaired report responses.
