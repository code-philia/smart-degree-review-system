import { createRequire } from 'node:module';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import request from 'supertest';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const require = createRequire(import.meta.url);
const app = require('../src/app');
const db = require('../src/database');
const reports = require('../src/normative/paperLintReportRepository');
const feedback = require('../src/normative/findingDispositions');
const harness = db.createTestDatabaseHarness({ label: 'dispositions', seedDefault: true });
const base = '/api/normative/paper-lint';
const admin = '/api/supervision/dispositions';
const rule_id = 'sjtu_rule_15';
const target = { rule_id, finding_id: 'a', choice: 'planned', revision: 0 };
const api = (m, url, session = 'student') =>
  request(app)
    [m](url)
    .set('Cookie', 'arc_session=' + session);
const endpoint = (id) => base + '/reports/' + id + '/dispositions';
const finding = (id) => ({ finding_id: id, message: 'synthetic issue ' + id, location: { page_number: 2 } });
function report(ids, extra = {}, run = {}) {
  return reports.createPaperLintReport({
    userId: 'student01',
    sourceFilename: 'fixture.pdf',
    pdfBuffer: Buffer.from('%PDF-test'),
    selectedRuleIds: [rule_id],
    result: {
      type: 'paper_lint',
      ruleset: { id: 'test', version_label: 'test' },
      rule_runs: [
        {
          rule_id,
          severity: 'warning',
          execution_status: 'completed',
          outcome: ids.length ? 'issues_found' : 'passed',
          findings: ids.map(finding),
          ...run,
        },
      ],
      ...extra,
    },
  });
}
let directory;
beforeAll(async () => {
  await harness.setup();
  directory = await fs.mkdtemp(path.join(os.tmpdir(), 'dispositions-'));
  vi.stubEnv('PAPER_LINT_REPORTS_DIR', directory);
  vi.stubEnv('PAPER_LINT_DISPOSITIONS_ENABLED', '1');
  await db.run(
    "INSERT INTO auth_users(id,username,display_name,password_hash,role,scope) VALUES ('admin','admin','Admin','fixture','SCHOOL_ADMIN','SCHOOL')",
  );
  for (const [id, user] of [
    ['student', 'student01'],
    ['other', 'supervisor01'],
    ['supervision:fixture', 'admin'],
  ]) {
    await db.run("INSERT INTO auth_sessions(id,user_id,expires_at) VALUES (?,?,'2099-01-01T00:00:00.000Z')", [
      id,
      user,
    ]);
  }
});
beforeEach(async () => {
  process.env.PAPER_LINT_DISPOSITIONS_ENABLED = '1';
  await db.run('DELETE FROM paper_lint_reports');
});
afterAll(async () => {
  vi.unstubAllEnvs();
  await harness.cleanup();
  await fs.rm(directory, { recursive: true, force: true });
});
describe('per-finding feedback before another upload', () => {
  it('does not block a first upload, a pre-rollout report or a clean latest report', async () => {
    expect(await feedback.pending('student01')).toBeNull();
    process.env.PAPER_LINT_DISPOSITIONS_ENABLED = '0';
    const old = await report(['old']);
    process.env.PAPER_LINT_DISPOSITIONS_ENABLED = '1';
    expect(await feedback.pending('student01')).toBeNull();
    await api('get', endpoint(old.id)).expect(404);
    const prior = await report(['a']);
    await report(['b'], { document_validation: { status: 'rejected' } });
    await report(['c'], {}, { execution_status: 'error' });
    expect(await feedback.pending('student01')).toBe(prior.id);
    await report([]);
    expect(await feedback.pending('student01')).toBeNull();
  });
  it('blocks a second PDF before admission, preserves viewing and clears after each issue has a choice', async () => {
    const { id } = await report(['a', 'b']);
    const url = endpoint(id);
    expect((await api('get', base + '/activity')).body.pending_report_id).toBe(id);
    const blocked = await api('post', base + '/run?filename=another.pdf')
      .type('application/pdf')
      .send(Buffer.from('%PDF-test'))
      .expect(409);
    expect(blocked.body).toMatchObject({ error_code: 'DISPOSITIONS_REQUIRED', pending_report_id: id });
    expect((await db.get('SELECT count(*) AS n FROM paper_lint_jobs')).n).toBe(0);
    await api('get', base + '/reports/' + id).expect(200);
    await api('put', url).send(target).expect(200);
    expect((await api('get', base + '/reports')).body.records[0].disposition_progress).toMatchObject({
      total: 2,
      answered: 1,
    });
    expect(await feedback.pending('student01')).toBe(id);
    await api('put', url)
      .send({ ...target, finding_id: 'b', choice: 'undecided' })
      .expect(200);
    expect(await feedback.pending('student01')).toBeNull();
    expect((await api('get', url)).body.items.map((v) => v.choice)).toEqual(['planned', 'undecided']);
  });
  it('rejects unknown findings, invalid values, other users and non-supervisors', async () => {
    const { id } = await report(['a']);
    const url = endpoint(id);
    await api('get', url, 'other').expect(404);
    await api('put', url, 'other').send(target).expect(404);
    await api('put', url)
      .send({ ...target, finding_id: 'x' })
      .expect(404);
    await api('put', url)
      .send({ ...target, choice: 'all' })
      .expect(400);
    await api('put', url)
      .send({ ...target, reason: 'x'.repeat(301) })
      .expect(400);
    await api('get', admin).expect(403);
    expect(await feedback.pending('supervisor01')).toBeNull();
  });
  it('keeps retries idempotent and only counts the latest revision in supervision', async () => {
    const { id } = await report(['a']);
    const url = endpoint(id);
    for (let n = 0; n < 2; n++) expect((await api('put', url).send(target)).body.revision).toBe(1);
    const results = await Promise.all(
      ['retained', 'disputed'].map((choice) =>
        api('put', url).send({ ...target, revision: 1, choice, reason: 'test note' }),
      ),
    );
    expect(results.map((v) => v.status).sort()).toEqual([200, 409]);
    const response = await api('get', admin + '?severity=warning&reason=note', 'supervision:fixture').expect(
      200,
    );
    expect(response.body.summary).toEqual([
      { rule_id, status: results.find((v) => v.status === 200).body.choice, count: 1 },
    ]);
    expect(response.body.items[0]).toMatchObject({ revision: 2, reason: 'test note' });
    expect(JSON.stringify(response.body)).not.toContain('student01');
    expect(
      (await db.get('SELECT count(*) AS n FROM paper_lint_disposition_events WHERE report_id=?', [id])).n,
    ).toBe(2);
  });
  it('inherits identical problems in a supplemental report without counting twice, new or changed items require an answer', async () => {
    const { id } = await report(['a', 'b']);
    await feedback.save('student01', id, target);
    await feedback.save('student01', id, { ...target, finding_id: 'b', choice: 'modified' });
    const next = await report(
      ['a', 'b', 'c'],
      { incremental: { source_report_id: id } },
      { findings: [finding('a'), { ...finding('b'), message: 'changed' }, finding('c')] },
    );
    expect((await feedback.read('student01', next.id)).items.map((i) => i.choice)).toEqual([
      'planned',
      null,
      null,
    ]);
    expect((await feedback.overview({ rule: rule_id })).items).toHaveLength(4);
    expect(await feedback.pending('student01')).toBe(next.id);
    await feedback.save('student01', next.id, { ...target, choice: 'disputed', revision: 1 });
    expect((await feedback.overview({ rule: rule_id })).items).toHaveLength(4);
    const history = admin + '/' + next.id + '/history?rule=' + rule_id + '&finding=a';
    await api('get', history).expect(403);
    const res = await api('get', history, 'supervision:fixture').expect(200);
    expect(res.body.events.map((e) => e.choice)).toEqual(['disputed', 'planned']);
    await reports.deletePaperLintReportForUser(next.id, 'student01');
    expect(
      (await db.get('SELECT count(*) AS n FROM paper_lint_disposition_events WHERE report_id=?', [next.id]))
        .n,
    ).toBe(0);
  });
  it('excludes prerequisite, execution and evidence notices and deduplicates IDs', async () => {
    const run = (rule_id, extra = {}) => ({
      rule_id,
      execution_status: 'completed',
      outcome: 'issues_found',
      findings: [finding('a')],
      ...extra,
    });
    const { id } = await report([], {
      rule_runs: [
        run('document_type_check'),
        run('reference_verification_check', {
          findings: [{ ...finding('c'), reference_check: { category: 'unverified' } }],
        }),
        run('sjtu_rule_18', { outcome: 'not_applicable' }),
        run('sjtu_rule_32', { findings: [{ ...finding('b'), reference_review: 'insufficient_evidence' }] }),
        run('abstract_numeric_consistency_check', { params: { preconditions: [{ passed: false }] } }),
        run('sjtu_rule_31', { execution_status: 'error' }),
        run(rule_id, { findings: [finding('a'), finding('a'), finding('execution-warning:123')] }),
      ],
    });
    expect((await feedback.read('student01', id)).items).toMatchObject([{ rule_id, finding_id: 'a' }]);
  });
});
