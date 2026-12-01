# SiliconFlow External Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace the website external DeepSeek API with SiliconFlow and deploy the verified main release to both sites.

**Architecture:** Keep the public campus/external choice and campus default. Resolve new external jobs and recognized previous1017external profiles to SiliconFlow `deepseek-ai/DeepSeek-V4.1-Flash`, declared version20261017 (provider announcement confirms the1017upgrade). Route semantic detection and repair through this profile using server-only SILICONFLOW_* credentials, enable_thinking=false, existing credit rates and no campus admission. Preserve historical result rows, reject unknown pinned models/versions, and never fall back to campus/Huawei.

**Tech Stack:** Existing Node profile/repair services, Python semantic/MaaS adapters, Vitest, pytest, systemd and immutable release publishers.

**Spec:** User explicitly requested replacing the website external API, supplied a new key, and authorized push/deployment to both sites. Preserve previous non-thinking, billing, bilingual labels and external queue policy. Do not restart benchmarks or change campus model/translation.

## Review Focus

- Old1017external report selections must route explicitly to the equivalent SiliconFlow1017model, while unknown versions remain rejected.
- Missing/misconfigured SiliconFlow credentials must fail closed even when Huawei/campus credentials exist.
- Detection and repair payloads must both set enable_thinking=false and avoid provider-specific Huawei fields.
- External calls remain billed without entering the campus coordinator or fixed pacing.
- Deployment must preserve accounts, credit balances, reports, runtime storage and campus queue settings.

## Task 1: Switch and verify the existing provider adapter

- [x] Check existing isolated worktree and baseline routing tests (7Python,3Node passed).
- [ ] Add and run failing profile/detection/repair/billing/legacy-mapping tests.
- [ ] Implement SILICONFLOW_* settings, explicit1017compatibility normalization, payload flags and credit model allowlist.
- [ ] Pass targeted regressions, run project test commands and document pre-existing failures; verify actual API and no reasoning output.
- [ ] Obtain fresh code review, commit and push the reviewed release to main.

## Task 2: Deploy and verify both websites

- [ ] Store supplied key outside Git; install root-only server env files with systemd overrides.
- [ ] Verify source manifests, preserve data/config, stage immutable releases and run migration/adapter smoke checks.
- [ ] Activate when no website jobs/uploads are active, check health and report/detection/repair routing with each service UID.
- [ ] Recheck remote main and both live release IDs, inspect the exact changed files and preserve redacted receipts.
