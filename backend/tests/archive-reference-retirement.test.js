import { beforeEach, afterEach, expect, it } from 'vitest';
import { createRequire } from 'node:module';
import express from 'express';
import request from 'supertest';
const require = createRequire(import.meta.url);
const { createTestDatabaseHarness } = require('../src/database/test_harness');
const { createArchiveScanService } = require('../src/normative/archiveScanService');
const { createCombinedArchiveService, SOURCE_JOB_IDS, COMBINED_JOB_ID } = require('../src/normative/combinedArchiveService');
const repairs = require('../src/normative/repairSuggestionService');
const harness = createTestDatabaseHarness({ label: 'archive-reference-retirement' });
const active = 'sjtu_rule_31';
const { attachCoreStructure } = require('../src/normative/paperStructureChecks');
const { documentRejectionResult } = require('../src/normative/paperDocumentAdmission');
let db;
beforeEach(async () => {
  db = await harness.setup();
  await db.run("INSERT INTO auth_users(id,username,password_hash,role,scope) VALUES('admin','archive-admin','hash','SCHOOL_ADMIN','SCHOOL')");
});
afterEach(async () => { await harness.cleanup(); });
function run(rule_id, count = 1) {
  return { rule_id, severity: 'warning', execution_status: 'completed', outcome: count ? 'issues_found' : 'passed',
    findings: Array.from({ length: count }, (_, index) => ({ finding_id: rule_id + index, message: 'issue', location: { page_number: 1 } })) };
}
async function save(job, document, runs) {
  const raw = JSON.stringify({ rule_runs: runs, summary: { finding_count: 9, rule_count: runs.length },
    finding_reviews: runs.map(r => ({ rule_id: r.rule_id, reason: r.rule_id })) });
  await db.run("INSERT INTO archive_scan_jobs(id,created_by,selected_rule_ids_json,status,total_count,completed_count,finding_count,inconclusive_count) VALUES(?,'admin',?,'completed',1,1,9,1)", [job, JSON.stringify(runs.map(r => r.rule_id))]);
  await db.run("INSERT INTO archive_scan_documents(id,job_id,relative_path,filename,size_bytes,status,finding_count,rule_outcomes_json,result_json) VALUES(?,?, 'paper.pdf','paper.pdf',1,'completed',9,?,?)", [document, job, JSON.stringify(Object.fromEntries(runs.map(r => [r.rule_id, r.outcome]))), raw]);
  return raw;
}
async function automaticResult(job, document, kind) {
  await save(job, document, [run('sjtu_rule_32', 2)]);
  const result = kind === 'core' ? attachCoreStructure({ rule_runs: [run('sjtu_rule_32', 2)] }, {
    status: 'accepted', stage: 'partial', structure: { profile: 'chinese-thesis', missing_sections: ['目录'], incomplete_sections: [] },
  }, ['sjtu_rule_32']) : documentRejectionResult({ status: 'rejected', reason_code: 'validation_unavailable', reason: '论文编译校验失败' }, ['sjtu_rule_32']);
  await db.run('UPDATE archive_scan_documents SET result_json=?,finding_count=?,rule_outcomes_json=? WHERE id=?',
    [JSON.stringify(result), result.summary.finding_count, JSON.stringify(Object.fromEntries(result.rule_runs.map(r => [r.rule_id, r.outcome]))), document]);
  return result;
}
it.each([['core', 'required_section_completeness_check'], ['admission', 'document_type_check']])('retains an automatic %s diagnostic after the only selected rule retires', async (kind, ruleId) => {
  await automaticResult('job', 'doc', kind);
  const before = await db.get("SELECT * FROM archive_scan_documents WHERE id='doc'");
  const service = createArchiveScanService();
  expect(await service.getJob('job')).toMatchObject({ selected_rule_ids: [], has_visible_results: true, completed_count: 1, failed_count: 0, finding_count: 1, violating_paper_count: 1 });
  const detail = await service.getDocument('job', 'doc');
  expect(detail.status).toBe('completed');
  expect(detail.result.rule_runs.map(r => r.rule_id)).toEqual([ruleId]);
  expect(detail).toMatchObject({ finding_count: 1, rule_outcomes: { [ruleId]: 'issues_found' } });
  expect(detail.result.summary).toMatchObject({ finding_count: 1, error_finding_count: 1, ...(kind === 'admission' ? { rule_count: 0, completed_rule_count: 0 } : {}) });
  expect(await service.listDocuments('job')).toMatchObject({ total: 1, finding_count: 1, items: [expect.objectContaining({ status: 'completed', finding_count: 1 })] });
  expect(await db.get("SELECT * FROM archive_scan_documents WHERE id='doc'")).toEqual(before);
});
it.each([['core', 'required_section_completeness_check'], ['admission', 'document_type_check']])('keeps the automatic %s diagnostic in a combined report with no active selections', async (kind, ruleId) => {
  await automaticResult(SOURCE_JOB_IDS[0], 'one', kind);
  await save(SOURCE_JOB_IDS[1], 'two', [run('reference_verification_check')]);
  await save(SOURCE_JOB_IDS[2], 'three', [run('sjtu_rule_32')]);
  const view = createCombinedArchiveService(createArchiveScanService());
  expect(await view.getJob(COMBINED_JOB_ID)).toMatchObject({ selected_rule_ids: [], has_visible_results: true, completed_count: 1, failed_count: 0, finding_count: 1 });
  const detail = await view.getDocument(COMBINED_JOB_ID, 'one');
  expect(detail.status).toBe('completed');
  expect(detail.result.rule_runs.map(r => r.rule_id)).toEqual([ruleId]);
  if (kind === 'admission') expect(detail.result.summary).toMatchObject({ rule_count: 0, completed_rule_count: 0 });
});
it('does not expose retired failures from another document in a job with automatic diagnostics', async () => {
  await automaticResult(SOURCE_JOB_IDS[0], 'one', 'core');
  await save(SOURCE_JOB_IDS[1], 'two', [run('reference_verification_check')]);
  await save(SOURCE_JOB_IDS[2], 'three', [run('sjtu_rule_32')]);
  for (const [index, job] of SOURCE_JOB_IDS.entries()) {
    await db.run("UPDATE archive_scan_jobs SET total_count=2 WHERE id=?", [job]);
    await db.run("INSERT INTO archive_scan_documents(id,job_id,relative_path,filename,size_bytes,status,error_message) VALUES(?,?, 'failed.pdf','failed.pdf',1,'failed','hidden provider failure')", ['failed-' + index, job]);
  }
  const view = createCombinedArchiveService(createArchiveScanService());
  expect(await view.getDocument(COMBINED_JOB_ID, 'failed-0')).toMatchObject({ status: 'hidden', error_message: null, finding_count: 0, result: null });
  expect(await view.getJob(COMBINED_JOB_ID)).toMatchObject({ completed_count: 1, failed_count: 0, has_visible_results: true });
});
it.each(['sjtu_rule_32', 'reference_verification_check'])('projects %s out of archive detail, totals and outcomes without rewriting evidence', async retired => {
  const raw = await save('job', 'doc', [run(retired, 2), run(active)]);
  const service = createArchiveScanService();
  await expect(service.startJob({ userId: 'admin', ruleIds: [retired, active] })).rejects.toMatchObject({ status: 410 });
  expect(await service.getJob('job')).toMatchObject({ selected_rule_ids: [active], selected_rule_ids_json: JSON.stringify([active]), finding_count: 1, inconclusive_count: 0 });
  expect((await service.listJobs())[0].finding_count).toBe(1);
  const detail = await service.getDocument('job', 'doc');
  expect(detail.finding_count).toBe(1);
  expect(detail.result.rule_runs.map(r => r.rule_id)).toEqual([active]);
  expect(detail.result.finding_reviews.map(r => r.rule_id)).toEqual([active]);
  expect(detail.rule_outcomes).toEqual({ [active]: 'issues_found' });
  const all = await service.listDocuments('job');
  expect(all).toMatchObject({ finding_count: 1, violating_paper_count: 1, total: 1 });
  expect(all.items[0].finding_count).toBe(1);
  expect(all.items[0]).not.toHaveProperty('result');
  expect(all.items[0]).not.toHaveProperty('result_json');
  expect(await service.listDocuments('job', { ruleId: retired })).toMatchObject({ items: [], total: 0, finding_count: 0 });
  expect((await db.get('SELECT result_json FROM archive_scan_documents WHERE id=?', ['doc'])).result_json).toBe(raw);
  expect((await db.get('SELECT finding_count FROM archive_scan_jobs WHERE id=?', ['job'])).finding_count).toBe(9);
});
it('removes retired outcomes before filtering and sums visible counts before pagination', async () => {
  const retired = { ...run('reference_verification_check', 2), execution_status: 'unsupported', outcome: 'inconclusive' };
  await save('job', 'paper-00', [retired, run(active)]);
  for (let index = 1; index < 26; index++) {
    const id = 'paper-' + String(index).padStart(2, '0');
    await db.run("INSERT INTO archive_scan_documents(id,job_id,relative_path,filename,size_bytes,status,finding_count,rule_outcomes_json,result_json) SELECT ?,job_id,?, ?,size_bytes,status,finding_count,rule_outcomes_json,result_json FROM archive_scan_documents WHERE id='paper-00'", [id, id + '.pdf', id + '.pdf']);
  }
  const service = createArchiveScanService();
  expect(await service.listDocuments('job', { page: 2 })).toMatchObject({ total: 26, finding_count: 26, violating_paper_count: 26, items: [expect.objectContaining({ finding_count: 1 })] });
  expect(await service.listDocuments('job', { outcome: 'inconclusive' })).toMatchObject({ total: 0, finding_count: 0, items: [] });
});
it.each(['sjtu_rule_32', 'reference_verification_check'])('hides a failed %s-only scan without rewriting its stored failure', async retired => {
  await save('job', 'doc', [run(retired)]);
  await db.run("UPDATE archive_scan_jobs SET completed_count=0,failed_count=1 WHERE id='job'");
  await db.run("UPDATE archive_scan_documents SET status='failed',result_json=NULL,rule_outcomes_json=NULL,error_message='hidden provider quota failure' WHERE id='doc'");
  const beforeJob = await db.get("SELECT * FROM archive_scan_jobs WHERE id='job'");
  const beforeDoc = await db.get("SELECT * FROM archive_scan_documents WHERE id='doc'");
  const service = createArchiveScanService();
  const job = await service.getJob('job'), detail = await service.getDocument('job', 'doc');
  expect(job).toMatchObject({ status: 'completed', selected_rule_ids: [], completed_count: 0, failed_count: 0, finding_count: 0, inconclusive_count: 0, violating_paper_count: 0 });
  expect(detail).toMatchObject({ status: 'hidden', error_message: null, finding_count: 0, rule_outcomes: {}, result: null });
  const listing = await service.listDocuments('job');
  expect(listing).toMatchObject({ total: 1, finding_count: 0, items: [expect.objectContaining({ status: 'hidden', error_message: null, finding_count: 0 })] });
  expect(await service.listDocuments('job', { outcome: 'failed' })).toMatchObject({ total: 0, items: [] });
  expect(JSON.stringify([job, detail, listing, await service.listJobs()])).not.toContain('hidden provider');
  expect(await db.get("SELECT * FROM archive_scan_jobs WHERE id='job'")).toEqual(beforeJob);
  expect(await db.get("SELECT * FROM archive_scan_documents WHERE id='doc'")).toEqual(beforeDoc);
});
it('preserves failures on mixed archive jobs whose failing rule cannot be attributed', async () => {
  await save('job', 'doc', [run('reference_verification_check'), run(active)]);
  await db.run("UPDATE archive_scan_jobs SET completed_count=0,failed_count=1 WHERE id='job'");
  await db.run("UPDATE archive_scan_documents SET status='failed',result_json=NULL,error_message='active processing failure' WHERE id='doc'");
  const service = createArchiveScanService();
  expect(await service.getJob('job')).toMatchObject({ selected_rule_ids: [active], failed_count: 1 });
  expect(await service.getDocument('job', 'doc')).toMatchObject({ status: 'failed', error_message: 'active processing failure' });
});
it.each(['completed', 'failed'])('ignores a retired-only failed source in a combined archive whose source job is %s', async status => {
  await save(SOURCE_JOB_IDS[0], 'one', [run('sjtu_rule_18')]);
  await save(SOURCE_JOB_IDS[1], 'two', [run('sjtu_rule_15')]);
  await save(SOURCE_JOB_IDS[2], 'three', [run('sjtu_rule_32')]);
  await db.run("UPDATE archive_scan_jobs SET status=?,completed_count=0,failed_count=1 WHERE id=?", [status, SOURCE_JOB_IDS[2]]);
  await db.run("UPDATE archive_scan_documents SET status='failed',result_json=NULL,error_message='hidden provider failure' WHERE id='three'");
  const before = await db.get("SELECT * FROM archive_scan_documents WHERE id='three'");
  const view = createCombinedArchiveService(createArchiveScanService());
  const job = await view.getJob(COMBINED_JOB_ID), detail = await view.getDocument(COMBINED_JOB_ID, 'one');
  expect(job).toMatchObject({ completed_count: 1, failed_count: 0, finding_count: 2 });
  expect(detail).toMatchObject({ status: 'completed', error_message: null, finding_count: 2 });
  expect(detail.result.rule_runs.map(r => r.rule_id)).toEqual(['sjtu_rule_15', 'sjtu_rule_18']);
  expect(JSON.stringify([job, detail, await view.listDocuments(COMBINED_JOB_ID)])).not.toContain('hidden provider');
  expect(await db.get("SELECT * FROM archive_scan_documents WHERE id='three'")).toEqual(before);
});
it('keeps an entirely retired combined scan neutral instead of completed or failed', async () => {
  for (const [index, job] of SOURCE_JOB_IDS.entries()) await save(job, String(index), [run('reference_verification_check')]);
  await db.run("UPDATE archive_scan_documents SET status='failed',result_json=NULL,error_message='hidden provider failure'");
  const view = createCombinedArchiveService(createArchiveScanService());
  expect(await view.getJob(COMBINED_JOB_ID)).toMatchObject({ completed_count: 0, failed_count: 0, finding_count: 0, selected_rule_ids: [] });
  expect(await view.getDocument(COMBINED_JOB_ID, '0')).toMatchObject({ status: 'hidden', error_message: null, result: null, finding_count: 0 });
});
it('keeps only-retired archive reports with zero visible checks and preserves source IDs in a combined view', async () => {
  await save(SOURCE_JOB_IDS[0], 'one', [run('sjtu_rule_18')]);
  await save(SOURCE_JOB_IDS[1], 'two', [run('sjtu_rule_15')]);
  await save(SOURCE_JOB_IDS[2], 'three', [run('sjtu_rule_32', 2)]);
  const base = createArchiveScanService(), view = createCombinedArchiveService(base);
  const only = await base.getDocument(SOURCE_JOB_IDS[2], 'three');
  expect(only).toMatchObject({ status: 'hidden', result: null, finding_count: 0 });
  const job = await view.getJob(COMBINED_JOB_ID);
  expect(job).toMatchObject({ finding_count: 2, selected_rule_ids: ['sjtu_rule_15', 'sjtu_rule_18'] });
  expect(job.rule_statistics.map(r => r.rule_id)).toEqual(['sjtu_rule_15', 'sjtu_rule_18']);
  const docs = await view.listDocuments(COMBINED_JOB_ID);
  expect(docs).toMatchObject({ finding_count: 2, violating_paper_count: 1, total: 1 });
  const detail = await view.getDocument(COMBINED_JOB_ID, 'one');
  expect(detail.result.rule_runs.map(r => r.rule_id)).toEqual(['sjtu_rule_15', 'sjtu_rule_18']);
  expect(detail.repair_sources).toEqual({ sjtu_rule_15: { job_id: SOURCE_JOB_IDS[1], document_id: 'two' }, sjtu_rule_18: { job_id: SOURCE_JOB_IDS[0], document_id: 'one' } });
  expect((await view.listDocuments(COMBINED_JOB_ID, { ruleId: 'sjtu_rule_32' })).total).toBe(0);
});
it.each(['sjtu_rule_32', 'reference_verification_check'])('rejects stale %s archive repair requests and hides saved advice while keeping rows', async retired => {
  await save('job', 'doc', [run(retired)]);
  const input = { jobId: 'job', documentId: 'doc', ruleId: retired, findingId: retired + '0' };
  await expect(repairs.getArchiveFinding('job', 'doc', retired, input.findingId)).rejects.toMatchObject({ status: 410 });
  const app = express();
  app.use('/repair', require('../src/normative/repairSuggestionRoutes').createRepairSuggestionRouter());
  const cookie = 'arc_session=' + (await require('../src/auth/sessionService').createUserSession({ id: 'admin' })).sessionId;
  await request(app).post('/repair/archive-findings/evaluate').set('Cookie', cookie)
    .send({ job_id: 'job', document_id: 'doc', rule_id: retired, finding_id: input.findingId }).expect(410);
  await db.run("INSERT INTO repair_suggestions(id,source_kind,job_id,document_id,document_sha256,detector_version,rule_id,finding_id,context_sha256,generation,status,provider,model,model_version,prompt_version,response_json) VALUES('saved','legacy_archive','job','doc','hash','v1',?,?,'context',1,'suggested','test','test','v1','v1','{}')", [retired, input.findingId]);
  expect(await repairs.listArchiveRepairSuggestions(input)).toEqual([]);
  expect(await repairs.listArchiveRepairSuggestions({ jobId: 'job', documentId: 'doc' })).toEqual([]);
  expect((await db.get('SELECT count(*) AS n FROM repair_suggestions')).n).toBe(1);
});
