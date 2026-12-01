import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRequire } from 'node:module';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

const require = createRequire(import.meta.url);
const database = require('../src/database');
const repository = require('../src/normative/paperLintJobRepository');
const reports = require('../src/normative/paperLintReportRepository');
const { getDb } = require('../src/database/init_db');
let harness, directory;
const originalJobsDirectory = process.env.PAPER_LINT_JOBS_DIR;
const originalReportsDirectory = process.env.PAPER_LINT_REPORTS_DIR;
const input = () => ({
  userId: 'school_admin01', sourceFilename: 'cancel.pdf', pdfBuffer: Buffer.from('%PDF-1.7\nfixture'),
  selectedRuleIds: ['keyword_count_check'], externalProcessingConsent: true,
});
const deferred = () => {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
};

beforeEach(async () => {
  directory = await fs.mkdtemp(path.join(os.tmpdir(), 'cancel-transaction-'));
  process.env.PAPER_LINT_JOBS_DIR = path.join(directory, 'jobs');
  process.env.PAPER_LINT_REPORTS_DIR = path.join(directory, 'reports');
  harness = database.createTestDatabaseHarness({ label: 'cancel-transaction', seedDefault: true });
  await harness.setup();
  // Keep the probe query behind cancellation's UPDATE when it uses the shared
  // connection directly, so the unrelated rollback is deterministic.
  getDb().serialize();
});

afterEach(async () => {
  await harness.cleanup();
  await fs.rm(directory, { recursive: true, force: true });
  if (originalJobsDirectory === undefined) delete process.env.PAPER_LINT_JOBS_DIR;
  else process.env.PAPER_LINT_JOBS_DIR = originalJobsDirectory;
  if (originalReportsDirectory === undefined) delete process.env.PAPER_LINT_REPORTS_DIR;
  else process.env.PAPER_LINT_REPORTS_DIR = originalReportsDirectory;
});

async function duringUnrelatedRollback(mutate, ready) {
  const entered = deferred(), release = deferred();
  const foreign = database.withTransaction(async tx => {
    await tx.run("UPDATE auth_users SET display_name='uncommitted' WHERE id='student01'");
    entered.resolve();
    await release.promise;
    throw new Error('controlled unrelated rollback');
  }).catch(error => {
    expect(error.message).toBe('controlled unrelated rollback');
  });
  await entered.promise;
  const mutation = mutate();
  let response;
  try {
    // This real query is a scheduling barrier, without releasing the unrelated
    // transaction or waiting for a serialized cancellation to finish.
    if (ready) await ready;
    await database.get("SELECT display_name FROM auth_users WHERE id='student01'");
  } finally {
    release.resolve();
    await foreign;
    response = await mutation;
  }
  expect((await database.get("SELECT display_name FROM auth_users WHERE id='student01'")).display_name)
    .not.toBe('uncommitted');
  return response;
}

it('keeps cancellation durable when another transaction on the connection rolls back', async () => {
  const id = await repository.createJob(input());
  await repository.claimJob(id);
  const response = await duringUnrelatedRollback(() => repository.cancelJobForUser(id, 'school_admin01'));
  const saved = await repository.getJob(id);
  expect(saved.status).toBe('failed');
  expect(saved.cancelled_at).toEqual(expect.any(String));
  expect(response.cancelled_at).toBe(saved.cancelled_at);
  expect((await repository.getJobForUser(id, 'school_admin01')).status).toBe('cancelled');
});

it.each(['claim', 'progress', 'failure', 'trusted start', 'recovery'])
('keeps %s durable when another transaction rolls back', async operation => {
  const id = await repository.createJob({ ...input(),
    ...(operation === 'trusted start' ? { trustedBatchMaxPdfBytes: 50 * 1024 * 1024 } : {}),
  });
  if (!['claim', 'trusted start'].includes(operation)) await repository.claimJob(id);
  const progress = { completed_rule_ids: ['keyword_count_check'], total_rule_ids: ['keyword_count_check'] };
  const envelope = operation === 'trusted start' ? JSON.parse((await repository.getJob(id)).reuse_json) : null;
  const actions = {
    claim: () => repository.claimJob(id),
    progress: () => repository.updateProgress(id, progress),
    failure: () => repository.failJob(id, 'controlled detector failure'),
    'trusted start': () => repository.markTrustedBatchStarted(id, 'school_admin01', envelope),
    recovery: () => repository.recoverJobs(),
  };
  const response = await duringUnrelatedRollback(actions[operation]);
  const saved = await repository.getJob(id);
  if (operation === 'claim') {
    expect(response).toBe(true);
    expect(saved).toMatchObject({ status: 'running', attempts: 1 });
    expect(await repository.claimJob(id)).toBe(false);
    expect((await repository.getJob(id)).attempts).toBe(1);
  } else if (operation === 'progress') {
    expect(saved.status).toBe('running');
    expect(JSON.parse(saved.progress_json)).toEqual(progress);
  } else if (operation === 'failure') {
    expect(saved).toMatchObject({ status: 'failed', error_message: 'controlled detector failure' });
  } else if (operation === 'trusted start') {
    expect(response).toBe(true);
    expect(JSON.parse(saved.reuse_json).operator_options.start_requested).toBe(true);
    expect(await repository.markTrustedBatchStarted(id, 'school_admin01', envelope)).toBe(false);
  } else {
    expect(response).toEqual([{ id }]);
    expect(saved).toMatchObject({ status: 'pending', attempts: 1 });
  }
});

it('keeps a saved report and its PDF durable when another transaction rolls back', async () => {
  const written = deferred();
  const realWriteFile = fs.writeFile;
  const write = vi.spyOn(fs, 'writeFile').mockImplementation(async (...args) => {
    await realWriteFile(...args);
    written.resolve();
  });
  const reportInput = { ...input(), reportId: 'durable-report',
    result: { type: 'paper_lint', rule_runs: [], summary: { finding_count: 0 } } };
  let report;
  try {
    // Synchronize after the real PDF write so the INSERT competes with the
    // unrelated transaction, rather than letting that transaction end first.
    report = await duringUnrelatedRollback(() => reports.createPaperLintReport(reportInput), written.promise);
  } finally {
    write.mockRestore();
  }
  expect(report?.id).toBe('durable-report');
  expect((await reports.findPaperLintReportByIdForUser('durable-report', 'school_admin01'))?.id)
    .toBe('durable-report');
  const pdf = await reports.getPaperLintReportPdfFile('durable-report', 'school_admin01');
  expect(await fs.readFile(pdf.path)).toEqual(reportInput.pdfBuffer);
  expect((await reports.createPaperLintReport(reportInput)).id).toBe('durable-report');
  expect(await database.all("SELECT id FROM paper_lint_reports WHERE id='durable-report'"))
    .toEqual([{ id: 'durable-report' }]);
});
