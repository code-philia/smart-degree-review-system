# Paper Lint Model Selection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Let users select 校内 / 校外 on thesis upload and retain the selected model through reports, reruns and repairs.

**Architecture:** Resolve server-owned model profiles from a strict two-ID allowlist, persist non-secret snapshots per job/report, and pass configuration to each Python child. External transport uses mainland MaaS without application RPM/TPM admission or thinking; campus transport and limits remain intact.

**Tech Stack:** Existing React/Tailwind, Express/SQLite, Python urllib transports and Vitest/pytest.

**Spec:** ../specs/2026-12-01-paper-lint-model-selection-design.md

## Global Constraints

- Public labels only 校内 / 校外 (On-campus / Off-campus in English); default campus.
- External model deepseek-v4.1-flash-1017, version 20261017, mainland https://api.modelarts-maas.com/openai/v1.
- External requests have no application RPM/TPM queue or fixed interval; chat_template_kwargs.thinking=false in detection and repairs.
- Preserve campus behavior, website credit rates, retired rules, unlimited-account policy and active production benchmark.
- No keys, prompt text or user documents in logs, docs, source control or public endpoints.
- Local development/preview only; service enablement and new credentials require action-time confirmation.

## Review Focus

- A repeated request ID with a different model must recover the first accepted job, including active-account recovery.
- External config must not be overridden by inherited SJTU or a legacy compiler config file.
- Old reports, canceled/rejected jobs and restarts preserve their provider without silently falling back.
- External payloads use no unsupported response_format, retain output validation and explicit no-thinking in each transport.
- Credit admission accepts the new model while retaining ordinary-account enforcement and unlimited accounts.

### Task 1: Server profiles and durable per-report identity

**Files:** Create backend/src/normative/paperLintModelProfiles.js; modify init_db.js, reviewPilotPaperLintRoutes.js, paperLintJobRepository.js, paperLintJobService.js, paperLintAccountActivity.js and report repair routes.

**Interfaces:** resolveModelSelection(input?, {requireAvailable?}) returns a safe snapshot {provider,model,model_version}; modelEnvironment(snapshot) returns per-child env overrides with no global mutation; listModelOptions() returns labels and availability. Job model_selection_json persists snapshots; report result.model_selection mirrors it.

- [x] Add tests for invalid provider/address, public secret redaction, job identity persistence and rerun inheritance; run them RED.
- [x] Implement whitelist config, availability endpoint, nullable idempotent migration, job storage/public recovery and report propagation. Old rows default campus. Incremental jobs inherit source identity.
- [x] Add profile context to report repair identity, generation and cache-flight key, preserving saved-suggestion reads without active config.
- [x] Run profile/job/account/rerun/repair suites; commit scoped changes after verification.

### Task 2: Python model routing and metering

**Files:** Modify run_bilingual_semantic_lint.py, paper_compiler/llm.py, scripts/repair_model_proposal.py, shared/paper-lint-credit-policy.json and Node child launch sites; add backend/tests_py/test_external_model_selection.py.

**Interfaces:** Children receive PAPER_LINT_MODEL_PROVIDER, PAPER_LINT_MODEL_ID, PAPER_LINT_MODEL_VERSION plus server credentials; no browser values select endpoints. Python load_config and api_config explicitly honor external before campus fallback.

- [x] Add tests that inherited campus config cannot override explicit external selection, actual external transport sends no-thinking and does not enter campus coordinator or sleep, and billing allows the new model; run RED.
- [x] Implement provider-specific payloads, no unsupported JSON-format parameter for external, cache isolation and external config validation. Preserve retry, JSON validation and campus paths.
- [x] Pass profile env through semantic and repair children; keep all key handling server-side.
- [x] Run targeted Python transport/cache/repair/credit tests and Node job tests; commit scoped verified changes.

### Task 3: Upload selector and local preview

**Files:** Create frontend/src/components/paperLint/ModelSelector.tsx; modify api/paperLint.ts, NormativeCheckPage.tsx, ThesisUploadPanel.tsx, PaperLintReportPage.tsx and i18n copy; add behavioral UI tests.

**Interfaces:** model selection type campus | external, model_selection returned by jobs/reports, model_options returned by server. API upload carries X-Paper-Lint-Model-Provider. Restored tasks use server identity; legacy API callers default campus.

- [x] Add UI tests for default, external selection sent to request, unavailable mode and locked/recovered job; run RED.
- [x] Implement compact equal-height radio choices between upload and rules, existing palette and focus states, 150–200ms reduced-motion-aware transitions; no vendor names. Preserve account/preflight/idempotency behavior.
- [x] Add concise model label in report; ensure English/dark/narrow presentation.
- [x] Run npm test in frontend/backend and appropriate Python regression; build frontend and run type checks, record pre-existing failures accurately.
- [x] Open a localhost preview without production credentials; verify UI through CUA and show user. External remains unavailable in real local API until configured, while an explicitly labeled UI-only demo may show selection.
- [x] Fresh whole-branch review; fix important findings with regression checks. Do not deploy or claim provider live before real service activation and smoke verification.
