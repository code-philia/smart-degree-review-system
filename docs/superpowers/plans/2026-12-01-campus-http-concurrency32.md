# Campus HTTP Concurrency 32 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Apply the user's requested campus HTTP concurrency of 32 on both sites and preserve it across releases.

**Architecture:** Change the existing coordinator's default to 32, retain its 1..32 configuration bound and per-account shared slots, and install an explicit runtime override on each host. RPM 200, TPM 900000, FIFO/joint dispatch, completion windows and external-model routing remain unchanged.

**Tech Stack:** Existing Python coordinator, pytest, immutable deployment tools and systemd environment files.

**Spec:** User explicitly requested 32 concurrent campus API calls and push/deployment to both sites; no new benchmark is authorized.

## Task 1: Configure, verify and deploy the existing capacity setting

- [x] Update the existing default-capacity behavioral test to verify 32 in-flight calls and a waiting 33rd call; observe failure against the current default of 16.
- [x] Change constructor and shipping transport defaults to 32; document the independent HTTP capacity setting and retain bounded overrides.
- [ ] Run relevant capacity, joint admission, budget and model-routing regression checks; review the scoped diff and push main.
- [ ] Confirm both sites idle, stage source-verified immutable releases, preserve frontend/data and install the explicit 32 setting.
- [ ] Activate with health/rollback checks and verify actual service env plus a zero-network 32/33 capacity probe on both hosts. Keep cleared benchmark results empty.
