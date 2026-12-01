# Restore campus-only uploads on the external site

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task by task.

**Goal:** Withdraw the temporary model selector from new uploads, push main, deploy only the external website, and leave the intranet release and configuration unchanged for the teacher's test.

**Architecture:** Remove the upload selector and its remembered provider state. Publish only campus as an upload option and reject external selections at the public upload admission boundary. Keep historical report identities and their existing rerun/repair runtime support so withdrawing the selector does not break reports or erase data.

**Tech Stack:** React/TypeScript, Express, Vitest, immutable Linux releases and the existing audited external publisher.

## Global constraints

- New uploads always use campus DeepSeek; campus quotas, account credits and detection rules stay unchanged.
- Historical reports and original provider metadata remain readable and intact.
- Do not deploy, restart, change configuration, or mutate data on the intranet.
- Do not stop or change the independently running model benchmark.
- Retain all unrelated fixes since model selection was introduced; do not revert the repository to an old commit.

## Review focus

- A stale upload tab must not create a new external detection job.
- A remembered external selection in browser storage must not affect new uploads.
- Accepted legacy jobs and historical external reports must remain recoverable without being silently reclassified as campus.
- Upload step numbers must return to 01/02, with existing progress, credit and rule controls preserved.
- Activation must wait for website jobs/uploads to be idle and verify preservation of reports and balances.

## Task 1: Restore campus-only upload admission and UI

**Files:** backend/src/normative/paperLintModelProfiles.js, backend/src/normative/reviewPilotPaperLintRoutes.js, frontend/src/components/paperLint/ThesisUploadPanel.tsx, frontend/src/pages/NormativeCheckPage.tsx; matching backend model/jobs tests and frontend thesis-upload-flow tests.

- [x] Update tests to require campus-only options, reject external uploads even with configured credentials, preserve historical external identity, hide both selector radios, restore step 02 and ignore browser-stored external choices.
- [x] Run the tests and confirm the intended failures before implementation.
- [x] Implement the smallest withdrawal at upload admission and UI; preserve runtime provider support for existing reports.
- [x] Run targeted frontend/backend regression and frontend production build.

## Task 2: Review, push and prepare an external-only release

- [x] Obtain a fresh whole-change review; resolve material findings and rerun affected checks.
- [ ] Commit only this change; verify main ancestry and push to main without force.
- [ ] Verify GitHub main, produce a hash-verified bundle, and use the existing external publisher to prepare an immutable release.
- [ ] Verify the prepared source and public files and campus-only behavior under the service environment.

## Task 3: Deploy only external and verify

- [ ] Record both current release identities and the intranet process/configuration fingerprint read-only.
- [ ] Require external jobs/uploads to be idle, back up data, and activate with the publisher's health rollback.
- [ ] Verify external actual backend/frontend version, HTTP health, authenticated model options/admission behavior, report/balance preservation and served UI.
- [ ] Recheck intranet process/release/configuration unchanged; report the deliberate version split.
