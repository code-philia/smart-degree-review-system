const fs = require('fs/promises');
const path = require('path');
const { randomUUID } = require('crypto');
const db = require('../database/db_runtime');
const { LOCAL_RULES, isLocalRuleId, runLocalFiveRules, summarizeRuleRuns } = require('./localFiveRulePaperLintService');
const { getSixRules, isSixRuleId, runSixRules } = require('./sixRulePaperLintService');
const { getCompilerRules, isCompilerRuleId, runCompilerRules } = require('./paperCompilerService');
const { mergePaperLintResults } = require('./reviewPilotPaperLintService');
const { assessPaperDocument, documentRejectionResult } = require('./paperDocumentAdmission');
const { attachCoreStructure, unavailableRuleRuns } = require('./paperStructureChecks');
const { isRetiredPaperLintRule } = require('../../../shared/paper-lint-rule-policy.mjs');
const { visiblePaperLintResult } = require('../../../shared/paper-lint-presentation.mjs');

const DEFAULT_ROOT = '/opt/sjtu-archive-479';
function getArchiveRules() {
  return [...LOCAL_RULES, ...getSixRules(), ...getCompilerRules()].sort((a, b) => a.number - b.number);
}
async function runArchiveRules(pdfPath, ruleIds) {
  const pdfBuffer = await fs.readFile(pdfPath);
  const admission = await assessPaperDocument(pdfPath, pdfBuffer, {
    python: process.env.PAPER_MODEL_PYTHON || process.env.FIVE_RULE_PYTHON || process.env.SIX_RULE_PYTHON || 'python3',
  });
  if (admission.status !== 'accepted') return documentRejectionResult(admission, ruleIds);
  const partialStructure = admission.stage === 'partial';
  const unavailableRuns = unavailableRuleRuns(admission, ruleIds);
  const unavailableIds = unavailableRuns.map(run => run.rule_id);
  const runnableIds = ruleIds.filter(id => !unavailableIds.includes(id));
  const localIds = runnableIds.filter(isLocalRuleId);
  const sixIds = runnableIds.filter(isSixRuleId);
  const localResult = localIds.length ? await runLocalFiveRules(pdfPath, localIds,
    { allowIncompleteStructure: partialStructure }) : null;
  const sixResult = sixIds.length ? await runSixRules(pdfPath, sixIds) : null;
  const compilerIds = runnableIds.filter(isCompilerRuleId);
  const compilerResult = compilerIds.length ? await runCompilerRules(pdfPath, compilerIds,
    { allowIncompleteStructure: partialStructure }) : null;
  const unavailableResult = unavailableRuns.length ? { type: 'paper_lint', paper_title: '归档论文',
    ruleset: { id: 'partial-paper-model', name: '部分 Paper Model', version_number: 1, version_label: '结构不完整降级执行' },
    rule_runs: unavailableRuns, summary: summarizeRuleRuns(unavailableRuns) } : null;
  const parts = [unavailableResult, localResult, sixResult, compilerResult].filter(Boolean);
  const result = parts.length > 1 ? mergePaperLintResults(parts[0], {rule_runs:parts.slice(1).flatMap(p=>p.rule_runs)}, ruleIds)
    : parts[0] || { type: 'paper_lint', paper_title: '归档论文', rule_runs: [], summary: summarizeRuleRuns([]) };
  return attachCoreStructure(result, admission, ruleIds);
}
function problem(status, message) {
  const error = new Error(message);
  error.status = status;
  return error;
}
function archiveRuleOutcome(run) {
  return run.execution_status === 'completed' && run.publication_status === 'NO_ALERT'
    ? 'no_alert'
    : run.outcome;
}
function decodeJob(row) {
  if (!row) return null;
  const selected = JSON.parse(row.selected_rule_ids_json).filter(id => !isRetiredPaperLintRule(id));
  return { ...row, selected_rule_ids: selected, selected_rule_ids_json: JSON.stringify(selected) };
}
function decodeDocument(row, full = false, ruleId, noVisibleSelections = false) {
  if (!row) return null;
  const { result_json, rule_outcomes_json, ...rest } = row;
  const original = result_json ? JSON.parse(result_json) : null;
  const result = visiblePaperLintResult(original);
  // Automatic document/structure diagnostics remain public even with no selected checks.
  if (noVisibleSelections && !result?.rule_runs?.length) return { ...rest, status: 'hidden', error_message: null, finding_count: 0,
    rule_outcomes: {}, ...(full ? { result: null } : {}) };
  const outcomes = rule_outcomes_json ? JSON.parse(rule_outcomes_json) : {};
  const visibleOutcomes = Object.fromEntries(Object.entries(outcomes).filter(([id]) => !isRetiredPaperLintRule(id)));
  const retired = result !== original || Object.keys(outcomes).length !== Object.keys(visibleOutcomes).length;
  return {
    ...rest,
    finding_count: ruleId ? (result?.rule_runs || []).filter(run => run.rule_id === ruleId).reduce((count, run) => count + (run.findings?.length || 0), 0)
      : retired || noVisibleSelections ? result?.summary?.finding_count || 0 : rest.finding_count,
    rule_outcomes: visibleOutcomes,
    ...(full ? { result } : {}),
  };
}
async function listArchivePdfs(root) {
  const found = [];
  async function walk(dir) {
    for (const entry of await fs.readdir(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) await walk(full);
      else if (entry.isFile() && entry.name.toLowerCase().endsWith('.pdf')) {
        const stat = await fs.stat(full);
        found.push({ relativePath: path.relative(root, full), filename: entry.name, sizeBytes: stat.size });
      }
    }
  }
  await walk(root);
  return found.sort((a, b) => a.relativePath.localeCompare(b.relativePath, 'zh-CN'));
}
function createArchiveScanService({
  archiveRoot = process.env.ARCHIVE_SCAN_ROOT || DEFAULT_ROOT,
  detector = runArchiveRules,
} = {}) {
  let worker = null;
  async function safePdfPath(relativePath) {
    const root = await fs.realpath(archiveRoot);
    const candidate = await fs.realpath(path.resolve(root, relativePath));
    if (!candidate.startsWith(root + path.sep) || !candidate.toLowerCase().endsWith('.pdf'))
      throw problem(404, '归档论文不存在');
    const stat = await fs.stat(candidate);
    if (!stat.isFile()) throw problem(404, '归档论文不存在');
    return candidate;
  }
  async function getJob(id) {
    const row = await db.get('SELECT * FROM archive_scan_jobs WHERE id=?', [id]);
    if (!row) throw problem(404, '扫描任务不存在');
    return projectJob(row);
  }
  async function projectJob(row) {
    const job = decodeJob(row);
    if (!JSON.parse(row.selected_rule_ids_json).some(isRetiredPaperLintRule)) return job;
    const documents = (await db.all('SELECT status,finding_count,rule_outcomes_json,result_json FROM archive_scan_documents WHERE job_id=?', [row.id]))
      .map(doc => decodeDocument(doc, true, undefined, !job.selected_rule_ids.length));
    return { ...job, has_visible_results: documents.some(doc => Boolean(doc.result?.rule_runs?.length)),
      ...(!job.selected_rule_ids.length ? { completed_count: documents.filter(doc => doc.status === 'completed').length,
        failed_count: documents.filter(doc => doc.status === 'failed').length } : {}),
      finding_count: documents.reduce((count, doc) => count + doc.finding_count, 0),
      inconclusive_count: documents.filter(doc => Object.values(doc.rule_outcomes).includes('inconclusive')).length,
      violating_paper_count: documents.filter(doc => doc.finding_count > 0).length };
  }
  async function getDocument(jobId, documentId) {
    const job = await getJob(jobId);
    const row = await db.get('SELECT * FROM archive_scan_documents WHERE job_id=? AND id=?', [jobId, documentId]);
    if (!row) throw problem(404, '归档论文结果不存在');
    return decodeDocument(row, true, undefined, !job.selected_rule_ids.length);
  }
  async function runJob(id) {
    const job = await getJob(id);
    const docs = await db.all(
      "SELECT * FROM archive_scan_documents WHERE job_id=? AND status IN ('pending','running') ORDER BY relative_path",
      [id],
    );
    for (const doc of docs) {
      try {
        await db.run("UPDATE archive_scan_documents SET status='running' WHERE id=?", [doc.id]);
        const pdf = await safePdfPath(doc.relative_path);
        const result = await detector(pdf, job.selected_rule_ids);
        const outcomes = Object.fromEntries(result.rule_runs.map((run) => [run.rule_id, archiveRuleOutcome(run)]));
        const inconclusive = Object.values(outcomes).includes('inconclusive') ? 1 : 0;
        await db.withTransaction(async (tx) => {
          await tx.run(
            "UPDATE archive_scan_documents SET status='completed', result_json=?, rule_outcomes_json=?, finding_count=?, error_message=NULL, finished_at=CURRENT_TIMESTAMP WHERE id=?",
            [JSON.stringify(result), JSON.stringify(outcomes), result.summary.finding_count, doc.id],
          );
          await tx.run(
            'UPDATE archive_scan_jobs SET completed_count=completed_count+1, finding_count=finding_count+?, inconclusive_count=inconclusive_count+? WHERE id=?',
            [result.summary.finding_count, inconclusive, id],
          );
        });
      } catch (error) {
        await db.withTransaction(async (tx) => {
          await tx.run(
            "UPDATE archive_scan_documents SET status='failed', error_message=?, finished_at=CURRENT_TIMESTAMP WHERE id=?",
            [error.message || '检测失败', doc.id],
          );
          await tx.run('UPDATE archive_scan_jobs SET failed_count=failed_count+1 WHERE id=?', [id]);
        });
      }
    }
    await db.run("UPDATE archive_scan_jobs SET status='completed', finished_at=CURRENT_TIMESTAMP WHERE id=?", [id]);
  }
  function kick(id) {
    worker = runJob(id)
      .catch(async (error) => {
        console.error('Archive scan worker failed:', error);
        await db.run("UPDATE archive_scan_jobs SET status='failed', finished_at=CURRENT_TIMESTAMP WHERE id=?", [id]);
      })
      .finally(() => {
        worker = null;
      });
  }
  async function startJob({ userId, ruleIds, externalProcessingConsent = false }) {
    if (Array.isArray(ruleIds) && ruleIds.some(isRetiredPaperLintRule)) throw problem(410, '该审查规则已下线，请刷新后重试。');
    if (
      !Array.isArray(ruleIds) ||
      !ruleIds.length ||
      new Set(ruleIds).size !== ruleIds.length ||
      !ruleIds.every((id) => isLocalRuleId(id) || isSixRuleId(id) || isCompilerRuleId(id))
    )
      throw problem(400, '请选择已开放的归档扫描规则');
    const selectedRules = getArchiveRules().filter((rule) => ruleIds.includes(rule.rule_id));
    if (selectedRules.some((rule) => !rule.available))
      throw problem(400, '所选规则暂不可用，请联系管理员配置检测服务，联系邮箱：j82279240@gmail.com');
    if (selectedRules.some(rule => rule.uses_external_model) && !externalProcessingConsent)
      throw problem(400, '运行引用语义规则前，请确认论文相关文本允许发送至外部 API');
    ruleIds = selectedRules.map((rule) => rule.rule_id);
    if (worker || (await db.get("SELECT id FROM archive_scan_jobs WHERE status='running' LIMIT 1")))
      throw problem(409, '已有归档扫描任务正在运行');
    const documents = await listArchivePdfs(archiveRoot);
    if (!documents.length) throw problem(400, '归档目录中没有 PDF 论文');
    const id = randomUUID();
    try {
      await db.withTransaction(async (tx) => {
        await tx.run(
          'INSERT INTO archive_scan_jobs (id, created_by, selected_rule_ids_json, status, total_count) VALUES (?,?,?,?,?)',
          [id, userId, JSON.stringify(ruleIds), 'running', documents.length],
        );
        for (const doc of documents)
          await tx.run(
            'INSERT INTO archive_scan_documents (id, job_id, relative_path, filename, size_bytes, status) VALUES (?,?,?,?,?,?)',
            [randomUUID(), id, doc.relativePath, doc.filename, doc.sizeBytes, 'pending'],
          );
      });
    } catch (error) {
      if (error.code?.startsWith('SQLITE_CONSTRAINT')) throw problem(409, '已有归档扫描任务正在运行');
      throw error;
    }
    kick(id);
    return getJob(id);
  }
  async function resumeJobs() {
    if (process.env.ARCHIVE_SCAN_EXTERNAL_SUPERVISOR === '1') return;
    if (worker) return;
    const active = await db.get("SELECT id FROM archive_scan_jobs WHERE status='running' LIMIT 1");
    if (active) {
      await db.run("UPDATE archive_scan_documents SET status='pending' WHERE job_id=? AND status='running'", [
        active.id,
      ]);
      kick(active.id);
    }
  }
  async function listJobs() {
    return Promise.all((await db.all('SELECT * FROM archive_scan_jobs ORDER BY created_at DESC, rowid DESC')).map(projectJob));
  }
  async function deleteJob(id) {
    await db.withTransaction(async (tx) => {
      const job = await tx.get('SELECT status FROM archive_scan_jobs WHERE id=?', [id]);
      if (!job) throw problem(404, '扫描任务不存在');
      if (job.status === 'running') throw problem(409, '正在运行的扫描任务不能删除');
      await tx.run('DELETE FROM archive_scan_jobs WHERE id=?', [id]);
    });
  }
  async function listDocuments(jobId, { ruleId, outcome, query, page = 1 } = {}) {
    const job = await getJob(jobId);
    const rows = (
      await db.all(
        `SELECT id, job_id, relative_path, filename, size_bytes, status, finding_count, rule_outcomes_json, result_json, error_message, finished_at FROM archive_scan_documents WHERE job_id=? ORDER BY relative_path`,
        [jobId],
      )
    ).map((row) => decodeDocument(row, false, ruleId, !job.selected_rule_ids.length));
    const filtered = rows.filter(
      (row) =>
        (!ruleId || row.rule_outcomes[ruleId]) &&
        (!outcome ||
          (outcome === 'failed'
            ? row.status === 'failed'
            : ruleId
              ? row.rule_outcomes[ruleId] === outcome
              : Object.values(row.rule_outcomes).includes(outcome))) &&
        (!query || row.relative_path.toLowerCase().includes(query.toLowerCase())),
    );
    const pageNumber = Math.max(1, Number(page) || 1);
    return {
      items: filtered.slice((pageNumber - 1) * 25, pageNumber * 25),
      total: filtered.length,
      finding_count: filtered.reduce((sum, row) => sum + row.finding_count, 0),
      violating_paper_count: filtered.filter(row => row.finding_count > 0).length,
      page: pageNumber,
      page_size: 25,
    };
  }
  async function archivePdfPath(jobId, documentId) {
    await getJob(jobId);
    const doc = await db.get('SELECT relative_path FROM archive_scan_documents WHERE job_id=? AND id=?', [jobId, documentId]);
    if (!doc) throw problem(404, '归档论文结果不存在');
    return safePdfPath(doc.relative_path);
  }
  return {
    get rules() {
      return getArchiveRules();
    },
    archiveRoot,
    listArchivePdfs: () => listArchivePdfs(archiveRoot),
    startJob,
    resumeJobs,
    waitForIdle: async () => {
      if (worker) await worker;
    },
    listJobs,
    deleteJob,
    getJob,
    listDocuments,
    getDocument,
    archivePdfPath,
  };
}
module.exports = { createArchiveScanService, listArchivePdfs, archiveRuleOutcome };
