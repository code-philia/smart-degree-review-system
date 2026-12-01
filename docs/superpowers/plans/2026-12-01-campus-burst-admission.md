# Campus burst admission Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Remove unsolicited spacing and repeat all30 campus-model benchmark groups with fresh results.

**Architecture:** Keep the existing transactional two-queue coordinator; remove only the next_at/interval pacing condition. Deploy through existing immutable publishers and reuse the audited native instrumentation in a fresh nohup run.

**Tech Stack:** Python, pytest, SQLite, systemd, nohup, existing HTML report.

**Spec:** docs/superpowers/specs/2026-12-01-campus-burst-admission.md

## Global Constraints

- Explicit RPM200/TPM900000 and actual API concurrency stay unchanged.
- Quota/capacity/FIFO/cooldown/deadline/lease protection remain effective.
- No schema or model/key/credit/history changes.
-30 fresh groups, five tables, max32;61s quiet between groups, external host only.

## Review Focus

- Available quota admits a burst without any 0.3s spacing, including existing next_at rows.
- Request201 still waits, and unsettled requests count toward capacity and RPM.
- TPM waiting occupies no RPM grant and preserves age on queue transfer.
-429 cooldown and cancellation still release appropriate state.
- A stop request cannot leave detached benchmark workers alive or mix old results.

### Task 1: Correct the native coordinator

**Files:** backend/paper_compiler/campus_requests.py; backend/tests_py/test_campus_burst_admission.py; existing campus coordination/queue/token/joint tests.

**Interfaces:** unchanged coordinator API; ready requests may start together.

- [ ] Add burst, stale pacing state and safety regression cases; observe RED.
- [ ] Remove fixed-spacing reads/writes while keeping schema and transactional safety.
- [ ] Update deliberate policy assertions to the new observable behavior, retaining meaningful coverage for budget windows and queue transfer.
- [ ] Run all tracked campus/timeout tests, compare platform failures to baseline, review and commit.

### Task 2: Deploy and repeat measurement

**Files:** output/campus-burst-admission-20261201/; output/campus-deepseek-rpm200-tpm900k-20261201-r2/.

**Interfaces:** consumes Task1 release and unchanged200/900000 runtime config; produces new run receipts and live report.

- [ ] Push scoped change and deploy to both sites with backup/health/data preservation gates.
- [ ] Prove both actual runtime coordinators allow bursts and still enforce thresholds without model calls.
- [ ] Clone only audited harness source into empty new output, fix stop marker idempotence, run zero-network dry checks and review.
- [ ] Start fresh nohup test, keep61s clean windows, show only new report at live URL.
- [ ] Verify initial one-paper outcomes and then follow the run through completion or actual stop/failure; never claim unfinished tiers complete.
