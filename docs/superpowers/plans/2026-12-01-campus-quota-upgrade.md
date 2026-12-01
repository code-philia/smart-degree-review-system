# Campus quota upgrade Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Enable RPM 200 / TPM 900,000 in both deployments and start a fresh detached campus-model benchmark with a new report.

**Architecture:** Extend the existing coordinator's permitted configuration bounds, preserving defaults and queue semantics. Apply explicit runtime configuration to both services, then reuse the existing isolated benchmark and report format with the new quotas and current release.

**Tech Stack:** Python, pytest, SQLite, systemd, nohup, existing immutable release tooling.

**Spec:** docs/superpowers/specs/2026-12-01-campus-quota-upgrade.md

## Global Constraints

- Explicit RPM 200 / TPM 900,000; default 100 / 300,000 retained.
- No changes to queue order, budget lifetime, retries, account credits, model endpoint or historical reports.
- External-only benchmark; five tables, tiers 1,2,4,8,16,32; fresh output and at least 61 seconds between groups.
- No fabricated or copied result rows or conclusions; secrets stay on server.

## Review Focus

- Valid overrides must not silently fall back to the old caps.
- The 201st physical request must wait while the first 200 can proceed.
- Token reservation must use the new 900,000 budget and still queue when full.
- Out-of-range settings must retain bounded fallback behavior.
- New benchmark must never modify old results or restart parked SiliconFlow work.

### Task 1: Accept upgraded quota configuration

**Files:** backend/paper_compiler/campus_requests.py; backend/tests_py/test_campus_request_coordination.py; backend/tests_py/test_campus_upgraded_quota.py.

**Interfaces:** consumes existing campus_request/coordinator API; produces unchanged API accepting explicit RPM up to 200 and TPM up to 900,000.

- [ ] Write boundary and real dispatch tests; run and observe expected failures.
- [ ] Extend only the hard configuration bounds and explanatory comment.
- [ ] Run the coordinator, token, rolling quota, queue deadline and timeout recovery regression tests; review diff and commit.

### Task 2: Deploy config and launch fresh benchmark

**Files:** output/campus-quota-upgrade-20261201/; output/campus-deepseek-rpm200-tpm900k-20261201/.

**Interfaces:** consumes Task 1 source and immutable release process; produces verified production receipts, fresh detached benchmark PID/log and new HTML report.

- [ ] Inspect both running services/config sources and active jobs without exposing credentials.
- [ ] Review and push scoped change; deploy through existing backup/health/rollback process and set explicit new quotas.
- [ ] Verify both running coordinators resolve 200 / 900,000 and original data/configs remain preserved.
- [ ] Adapt existing benchmark/report with parameterized quotas, current rule code and independent samples/caches; dry-check limits and report with no model calls.
- [ ] Start with nohup, verify actual new model requests and initial report, open new report; record status without claiming unfinished tiers complete.
